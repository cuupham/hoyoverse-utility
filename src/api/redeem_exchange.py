"""Redeem Exchange API - preserve provider errors without guessing global expiry."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.api.client import HttpSession

from src.api.client import parse_provider_envelope, request_json
from src.api.request_builder import build_page_info, build_rpc_headers
from src.config import (
    PAGE_NAME_HOME_GAME,
    REDEEM_DELAY_SECONDS,
    REDEEM_LANG,
    REDEEM_MAX_COOLDOWN_SECONDS,
    SYSTEM_MESSAGES,
)
from src.models.account import Account
from src.models.game import REGIONS, Game
from src.models.results import ErrorKind, RedeemResult
from src.utils.known_failures import KnownFailuresStore
from src.utils.timekeeping import unix_ms

# Redeem errors where the code may still have been consumed, so the
# outcome is unknown rather than failed. Deliberately narrower than
# check-in's set (checkin.py): http_error only counts for 3xx/5xx,
# because a definite 4xx answer must not be reclassified as unknown.
_UNKNOWN_REDEEM_ERROR_KINDS: frozenset[ErrorKind] = frozenset(
    {"network", "timeout", "invalid_json", "invalid_response", "unknown"}
)


class RedeemCooldown:
    """Provider-advised redeem cooldown shared by one account's run.

    A 429 (or Retry-After) on one code pauses later codes in every region
    and game of the same account until the advised time has passed. The
    rejected request itself is never replayed, and the wait is capped so a
    runaway advised cooldown cannot stall the run past its workflow timeout.
    Accounts keep separate cooldowns: each account redeems with its own
    credentials, so one account's throttle must not block another's codes.
    """

    def __init__(self) -> None:
        self._resume_at: float | None = None

    def remaining(self) -> float:
        """Seconds left on the shared cooldown, or 0 when none is pending."""
        if self._resume_at is None:
            return 0.0
        return max(0.0, self._resume_at - asyncio.get_running_loop().time())

    def note(self, retry_after: float | None) -> None:
        """Record a provider-advised cooldown, keeping the longest one."""
        if retry_after is None:
            return
        capped = max(0.0, min(retry_after, REDEEM_MAX_COOLDOWN_SECONDS))
        resume_at = asyncio.get_running_loop().time() + capped
        if self._resume_at is None or resume_at > self._resume_at:
            self._resume_at = resume_at

    async def wait(self) -> None:
        """Sleep until the shared cooldown expires, if one is pending."""
        remaining = self.remaining()
        if remaining > 0:
            await asyncio.sleep(remaining)


async def exchange_cdkey(
    session: HttpSession,
    account: Account,
    game: Game,
    region_code: str,
    uid: str,
    cdkey: str,
) -> RedeemResult:
    """Nhập 1 redeem code."""
    game_info = game.value
    region_value = REGIONS[game].get(region_code)

    if not region_value:
        return RedeemResult(
            success=False,
            message=SYSTEM_MESSAGES["REDEEM_UNKNOWN_REGION"].format(
                region_code=region_code
            ),
            error_kind="invalid_response",
        )

    headers = build_rpc_headers(
        account,
        "hoyolab",
        build_page_info(game_info, PAGE_NAME_HOME_GAME),
        page_name=PAGE_NAME_HOME_GAME,
    )
    params: dict[str, str | int] = {
        "cdkey": cdkey,
        "game_biz": game_info.game_biz,
        "lang": REDEEM_LANG,
        "region": region_value,
        "t": unix_ms(),
        "uid": uid,
    }
    result = await request_json(
        session,
        game_info.redeem_url,
        headers,
        params=params,
        retry=False,
        cookie_jar=account.cookie_jar,
    )

    parsed = parse_provider_envelope(result, allow_null_data=True)
    if parsed.success:
        return RedeemResult(success=True, message=SYSTEM_MESSAGES["REDEEM_SUCCESS"])
    message = parsed.error or SYSTEM_MESSAGES["REQUEST_FAILED"]
    status = result.get("status", 0)
    failed = RedeemResult(
        success=False,
        message=message,
        error_kind=parsed.error_kind,
    )
    if parsed.error_kind in _UNKNOWN_REDEEM_ERROR_KINDS or (
        parsed.error_kind == "http_error"
        and (300 <= status < 400 or 500 <= status < 600)
    ):
        failed["outcome_unknown"] = True
        failed["message"] = f"{SYSTEM_MESSAGES['REDEEM_OUTCOME_UNKNOWN']} · {message}"
    if parsed.retcode is not None:
        failed["retcode"] = parsed.retcode
    retry_after = result.get("retry_after")
    if retry_after is not None:
        # Provider-advised cooldown (e.g. HTTP 429 Retry-After): the caller
        # honours it before later codes; this request is never replayed.
        failed["retry_after"] = retry_after
    return failed


async def redeem_codes_for_region(
    session: HttpSession,
    account: Account,
    game: Game,
    region_code: str,
    uid: str,
    codes: list[str],
    cooldown: RedeemCooldown | None = None,
    known_failures: KnownFailuresStore | None = None,
) -> dict[str, RedeemResult]:
    """Attempt every code in a region, sequentially and with the configured delay.

    The wait before an attempted code is the configured delay or the
    remaining provider-advised cooldown, whichever is longer; the
    first attempted code of a region still honours a cooldown left
    over from an earlier region. A code already redeemed successfully
    (``skipped_already_redeemed``) or in the known-failure list
    (``skipped_known_failure``) is skipped without calling the
    provider and without the delay, so callers can tell skips apart
    from a fresh success and from a fresh failure.
    """
    shared = cooldown or RedeemCooldown()
    results: dict[str, RedeemResult] = {}
    attempted = 0

    for code in codes:
        if known_failures is not None and known_failures.lookup_success(
            account.name, game, region_code, code
        ):
            results[code] = RedeemResult(
                success=False,
                message=SYSTEM_MESSAGES["REDEEM_SKIPPED_REDEEMED"],
                skipped_already_redeemed=True,
            )
            continue
        known_entry = (
            known_failures.lookup_entry(account.name, game, region_code, code)
            if known_failures is not None
            else None
        )
        # lookup_entry only returns validated entries, but read the
        # retcode defensively: a malformed entry must never crash the
        # run — it is treated as "not known" and the code is attempted
        # normally instead.
        known_retcode = known_entry.get("retcode") if known_entry else None
        if (
            known_entry is not None
            and isinstance(known_retcode, int)
            and not isinstance(known_retcode, bool)
        ):
            known_message = str(known_entry.get("message") or "")
            message = f"{SYSTEM_MESSAGES['REDEEM_SKIPPED_KNOWN']} [{known_retcode}]" + (
                f" · {known_message}" if known_message else ""
            )
            results[code] = RedeemResult(
                success=False,
                message=message,
                retcode=known_retcode,
                error_kind="provider",
                skipped_known_failure=True,
            )
            continue
        if attempted == 0:
            await shared.wait()
        else:
            await asyncio.sleep(max(REDEEM_DELAY_SECONDS, shared.remaining()))
        attempted += 1
        result = await exchange_cdkey(session, account, game, region_code, uid, code)
        results[code] = result
        shared.note(result.get("retry_after"))

    return results


async def _redeem_game_for_account(
    session: HttpSession,
    account: Account,
    game: Game,
    codes: list[str],
    game_uids: dict[str, str],
    cooldown: RedeemCooldown | None = None,
    known_failures: KnownFailuresStore | None = None,
) -> dict[str, dict[str, RedeemResult]]:
    """Redeem codes cho 1 game với tất cả regions.

    Regions run sequentially; a rejection in one region does not suppress another.
    A provider-advised cooldown carries over to the next region.
    """
    shared = cooldown or RedeemCooldown()
    game_results: dict[str, dict[str, RedeemResult]] = {}

    for region, uid in game_uids.items():
        region_result = await redeem_codes_for_region(
            session,
            account,
            game,
            region,
            uid,
            codes,
            cooldown=shared,
            known_failures=known_failures,
        )
        game_results[region] = region_result

    return game_results


async def run_redeem_for_account(
    session: HttpSession,
    account: Account,
    cdkeys: dict[Game, list[str]],
    uids: dict[Game, dict[str, str]],
    known_failures: KnownFailuresStore | None = None,
) -> dict[Game, dict[str, dict[str, RedeemResult]]]:
    """Chạy redeem cho 1 account với tất cả games/regions.

    Strategy: Games PARALLEL, Regions SEQUENTIAL. One shared cooldown per
    account, so a provider-advised pause applies across games and regions.
    """
    games_to_redeem = []

    for game in Game:
        codes = cdkeys.get(game, [])
        game_uids = uids.get(game, {})
        if codes and game_uids:
            games_to_redeem.append((game, codes, game_uids))

    if not games_to_redeem:
        return {}

    cooldown = RedeemCooldown()
    tasks = [
        _redeem_game_for_account(
            session,
            account,
            game,
            codes,
            game_uids,
            cooldown,
            known_failures=known_failures,
        )
        for game, codes, game_uids in games_to_redeem
    ]

    game_results = await asyncio.gather(*tasks)

    return {
        game: result
        for (game, _, _), result in zip(games_to_redeem, game_results, strict=True)
    }
