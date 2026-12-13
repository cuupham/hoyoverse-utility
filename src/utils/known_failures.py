"""Known redeem outcomes: remember stable provider answers so a run
does not re-call the provider (and does not fail) for them every run.

Successful redemptions are remembered per
``(account, game, region, code)`` in ``success_entries`` (same state
file, TTL 30 days, pruned after the code is absent from 3 fetched
lists) so an extra evening redeem-only run skips codes the morning
run already redeemed instead of re-attempting them for a ``-2017``.

Only two rejection retcodes are remembered, because only they are stable:

- ``-2017`` (already in use): permanent for one
  ``(account, game, region, code)`` tuple. Key includes the code, so a
  new code is never skipped by mistake. TTL 30 days.
- ``-2011`` (rank requirement): the character on that server is below
  the required rank. It is keyed by ``(account, game, region)`` only —
  the code is irrelevant — and TTL is 7 days, after which the run
  re-probes once: the user may have levelled up in the meantime.

Everything else is deliberately *not* remembered: ``-2016``/``-2001``/
``-2003`` (the code leaves the fetched list on its own), ``-100``
(cookie dead — must be reported every run), transport/schema errors
and ``outcome_unknown`` (retrying may succeed; remembering would silently
lose a redemption).

Prune rule: an entry is dropped when it expires, and a ``-2017`` entry
is also dropped after its code has been absent from the fetched code
list for 3 consecutive runs (the code is gone, the entry is dead
weight). ``-2011`` entries have no code, so only expiry prunes them.
An entry without a parseable expiry is treated as expired, and
absence is only counted for games whose fetch actually returned
code data — a failed or empty fetch never counts as "absent".

Storage is a JSON file (default ``state/redeem-known-failures.json``,
gitignored; on GitHub Actions restored/saved via ``actions/cache``).
A missing or corrupt file loads as empty (fail-open): the run simply
behaves as before. The file contains only account names, game/region/
code identifiers and retcodes — never cookies or tokens.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from src.config import (
    RETCODE_REDEEM_ALREADY_USED,
    RETCODE_REDEEM_RANK_REQUIREMENT,
)
from src.models.game import Game

if TYPE_CHECKING:
    from src.models.results import RedemptionResults

DEFAULT_STATE_PATH = "state/redeem-known-failures.json"
KNOWN_FAILURES_FILE_ENV = "KNOWN_FAILURES_FILE"
STATE_VERSION = 1

# retcode -> (TTL, key includes the code?)
_REMEMBERED: dict[int, tuple[timedelta, bool]] = {
    RETCODE_REDEEM_ALREADY_USED: (timedelta(days=30), True),
    RETCODE_REDEEM_RANK_REQUIREMENT: (timedelta(days=7), False),
}
ABSENT_RUNS_TO_PRUNE = 3
SUCCESS_TTL = timedelta(days=30)


def default_state_path() -> Path:
    """State path, overridable with ``KNOWN_FAILURES_FILE`` (tests/CI)."""
    return Path(os.environ.get(KNOWN_FAILURES_FILE_ENV) or DEFAULT_STATE_PATH)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(text: str | None) -> datetime | None:
    if not isinstance(text, str):
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc
        )
    except ValueError:
        return None


def _as_int(value: Any) -> int | None:
    """An int field from a hand-edited/corrupt state file, else None.

    ``bool`` is a subclass of ``int`` but is never a valid retcode/hit
    count, so it is rejected too.
    """
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _as_count(value: Any) -> int:
    return _as_int(value) or 0


def _valid_entry_expiry(entry: Any, retcode: int) -> datetime | None:
    """Expiry of a usable known-failure entry, else None.

    An entry is usable only if it is a dict whose ``retcode`` matches
    the key it was stored under and whose ``expires_at`` parses. An
    entry without a parseable expiry is treated as *expired*, never as
    valid forever: a corrupt entry must not skip redemptions forever.
    """
    if not isinstance(entry, dict):
        return None
    if _as_int(entry.get("retcode")) != retcode:
        return None
    return _parse_iso(entry.get("expires_at"))


def _key(account: str, game: Game, region: str, code: str | None, retcode: int) -> str:
    parts = [account, game.value.code, region]
    if _REMEMBERED[retcode][1]:
        parts.append(code or "")
    parts.append(str(retcode))
    return "|".join(parts)


def _success_key(account: str, game: Game, region: str, code: str) -> str:
    return "|".join([account, game.value.code, region, code, "success"])


class KnownFailuresStore:
    """In-memory known-outcome lists backed by a JSON state file.

    ``entries`` holds remembered rejections; ``success_entries`` holds
    remembered successful redemptions. Both live in the same file so
    the existing Actions cache carries them together. State files
    written before success tracking have no ``success_entries`` key
    and load as empty (backward compatible, same version).
    """

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path is not None else default_state_path()
        self.entries: dict[str, dict[str, Any]] = {}
        self.success_entries: dict[str, dict[str, Any]] = {}

    # -- persistence (fail-open: any problem means "nothing known") --
    def load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.entries = {}
            self.success_entries = {}
            return
        if not isinstance(data, dict) or data.get("version") != STATE_VERSION:
            self.entries = {}
            self.success_entries = {}
            return
        entries = data.get("entries")
        self.entries = entries if isinstance(entries, dict) else {}
        success_entries = data.get("success_entries")
        self.success_entries = (
            success_entries if isinstance(success_entries, dict) else {}
        )

    def save(self) -> bool:
        """Write the state file; returns False instead of raising."""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps(
                    {
                        "version": STATE_VERSION,
                        "entries": self.entries,
                        "success_entries": self.success_entries,
                    },
                    indent=2,
                    ensure_ascii=False,
                )
                + "\n",
                encoding="utf-8",
            )
            tmp.replace(self.path)
        except OSError:
            return False
        return True

    # -- lookup / record --
    def lookup_entry(
        self,
        account: str,
        game: Game,
        region: str,
        code: str,
        now: datetime | None = None,
    ) -> dict[str, Any] | None:
        """The still-valid known-failure entry for this attempt, else None.

        An expired entry is treated as unknown (the caller re-probes and
        :meth:`prune` removes it afterwards). A hit bumps ``hits`` and
        ``last_seen`` in memory; the caller saves the store afterwards.
        """
        moment = now or _utcnow()
        for retcode in _REMEMBERED:
            entry = self.entries.get(_key(account, game, region, code, retcode))
            if not entry:
                continue
            expires = _valid_entry_expiry(entry, retcode)
            if expires is None or expires <= moment:
                continue
            entry["hits"] = _as_count(entry.get("hits")) + 1
            entry["last_seen"] = _iso(moment)
            return entry
        return None

    def lookup(
        self,
        account: str,
        game: Game,
        region: str,
        code: str,
        now: datetime | None = None,
    ) -> int | None:
        """Retcode of a still-valid known failure for this attempt, else None."""
        entry = self.lookup_entry(account, game, region, code, now)
        return _as_int(entry.get("retcode")) if entry else None

    def lookup_success(
        self,
        account: str,
        game: Game,
        region: str,
        code: str,
        now: datetime | None = None,
    ) -> bool:
        """True when this exact tuple already redeemed successfully.

        An expired or malformed entry is treated as unknown (the
        caller re-attempts; the provider then answers ``-2017`` and
        that rejection is remembered instead). A hit bumps ``hits``
        and ``last_seen`` in memory; the caller saves afterwards.
        """
        moment = now or _utcnow()
        entry = self.success_entries.get(_success_key(account, game, region, code))
        if not isinstance(entry, dict):
            return False
        expires = _parse_iso(entry.get("expires_at"))
        if expires is None or expires <= moment:
            return False
        entry["hits"] = _as_count(entry.get("hits")) + 1
        entry["last_seen"] = _iso(moment)
        return True

    def record_success(
        self,
        account: str,
        game: Game,
        region: str,
        code: str,
        now: datetime | None = None,
    ) -> bool:
        """Remember one fresh successful redemption."""
        moment = now or _utcnow()
        key = _success_key(account, game, region, code)
        entry = self.success_entries.get(key)
        if not isinstance(entry, dict):
            entry = {
                "account": account,
                "game": game.value.code,
                "region": region,
                "code": code,
                "first_seen": _iso(moment),
                "hits": 0,
                "absent_runs": 0,
            }
            self.success_entries[key] = entry
        entry["last_seen"] = _iso(moment)
        entry["expires_at"] = _iso(moment + SUCCESS_TTL)
        entry["hits"] = _as_count(entry.get("hits")) + 1
        entry["absent_runs"] = 0
        return True

    def record(
        self,
        account: str,
        game: Game,
        region: str,
        code: str,
        retcode: int,
        now: datetime | None = None,
        message: str | None = None,
    ) -> bool:
        """Remember one fresh rejection. Returns False for retcodes that
        must not be remembered. The provider message is kept too, so a
        later skipped attempt can still report *why* it was skipped."""
        if retcode not in _REMEMBERED:
            return False
        moment = now or _utcnow()
        ttl, _ = _REMEMBERED[retcode]
        key = _key(account, game, region, code, retcode)
        entry = self.entries.get(key)
        if not isinstance(entry, dict):
            # A corrupt entry under this key must not crash the run or
            # keep stale fields: start fresh.
            entry = {
                "account": account,
                "game": game.value.code,
                "region": region,
                "code": code if _REMEMBERED[retcode][1] else None,
                "retcode": retcode,
                "first_seen": _iso(moment),
                "hits": 0,
                "absent_runs": 0,
            }
            self.entries[key] = entry
        entry["last_seen"] = _iso(moment)
        entry["expires_at"] = _iso(moment + ttl)
        entry["hits"] = _as_count(entry.get("hits")) + 1
        entry["absent_runs"] = 0
        if message:
            entry["message"] = message
        return True

    def record_from_results(
        self, redeem_results: RedemptionResults, now: datetime | None = None
    ) -> int:
        """Remember every fresh outcome worth skipping next run.

        Fresh successes go to ``success_entries``; fresh -2017/-2011
        rejections go to ``entries``. Skipped results are not
        re-recorded (their hit was already counted by the lookup);
        other failures are ignored.
        """
        recorded = 0
        for account, games in redeem_results.items():
            for game, regions in games.items():
                for region, codes in regions.items():
                    for code, result in codes.items():
                        if result.get("skipped_known_failure") or result.get(
                            "skipped_already_redeemed"
                        ):
                            continue
                        if result.get("success"):
                            if self.record_success(account, game, region, code, now):
                                recorded += 1
                            continue
                        retcode = result.get("retcode")
                        if retcode is not None and self.record(
                            account,
                            game,
                            region,
                            code,
                            retcode,
                            now,
                            result.get("message"),
                        ):
                            recorded += 1
        return recorded

    def prune(
        self,
        fetched_codes: dict[Game, set[str]] | None = None,
        now: datetime | None = None,
    ) -> int:
        """Drop expired entries and code-keyed entries (-2017 and
        successes) whose code has been absent from the fetched list
        for ``ABSENT_RUNS_TO_PRUNE`` runs.

        Absence is only counted for games whose fetch actually returned
        code data: a game missing from ``fetched_codes`` (its fetch
        failed) or with an empty set (no codes fetched at all) says
        nothing about the code, so its entries keep their counter.
        Entries without a parseable expiry are treated as expired.
        """
        moment = now or _utcnow()
        fetched = fetched_codes or {}
        removed = 0
        for store, code_keyed in (
            (self.entries, False),
            (self.success_entries, True),
        ):
            for key in list(store):
                entry = store[key]
                if not isinstance(entry, dict):
                    del store[key]
                    removed += 1
                    continue
                expires = _parse_iso(entry.get("expires_at"))
                if expires is None or expires <= moment:
                    del store[key]
                    removed += 1
                    continue
                if code_keyed or (
                    _as_int(entry.get("retcode")) == RETCODE_REDEEM_ALREADY_USED
                ):
                    game_code = str(entry.get("game") or "")
                    game = next((g for g in Game if g.value.code == game_code), None)
                    codes = fetched.get(game) if game is not None else None
                    if not codes:
                        continue
                    if entry.get("code") not in codes:
                        entry["absent_runs"] = _as_count(entry.get("absent_runs")) + 1
                        if entry["absent_runs"] >= ABSENT_RUNS_TO_PRUNE:
                            del store[key]
                            removed += 1
                    else:
                        entry["absent_runs"] = 0
        return removed
