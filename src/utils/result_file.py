"""Per-run result file: the single machine-readable source of truth
for a run's outcome, for any display platform to consume later.

One JSON file per run, ``results/<started-at-UTC>[-run<id>].json``
(overridable with ``RESULTS_DIR``). The ``-run<id>`` suffix (or the
run's trace id for local runs without a CI run id) keeps two runs
started in the same second from overwriting each other. Markdown
summaries and log tables are views rendered from this data, not the
data itself.

Safety: the file contains only account *names*, masked emails and
strongly masked game UIDs (``***`` plus the last three characters).
Redeem codes are never written, and any code/UID echoed inside a
failure or message string is redacted. It never contains cookies,
tokens, ``account_id_v2`` or full email addresses. Writing the file must never
change the run's exit code, so :func:`write_run_result` returns
``None`` instead of raising.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.models.game import Game
from src.models.results import CheckinResults, RedeemResult, RedemptionResults

SCHEMA_VERSION = 1
RESULTS_DIR_ENV = "RESULTS_DIR"
DEFAULT_RESULTS_DIR = "results"


def resolve_results_dir() -> Path:
    return Path(os.environ.get(RESULTS_DIR_ENV) or DEFAULT_RESULTS_DIR)


def result_filename(
    started_at: datetime,
    run_id: int | None = None,
    trace_id: str | None = None,
) -> str:
    """File name for a run. The run-id (CI) or trace-id (local) suffix
    keeps two runs started in the same second from overwriting each
    other; without either, the name is just the start time."""
    base = started_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H-%M-%SZ")
    if isinstance(run_id, int):
        return f"{base}-run{run_id}.json"
    if trace_id:
        return f"{base}-{trace_id}.json"
    return f"{base}.json"


def _redeem_status(result: RedeemResult) -> str:
    if result.get("skipped_already_redeemed"):
        return "skipped_already_redeemed"
    if result.get("skipped_known_failure"):
        return "skipped_known_failure"
    if result.get("success"):
        return "success"
    if result.get("outcome_unknown"):
        return "unknown"
    return "failed"


def _mask_uid(uid: str | None) -> str | None:
    """Strongly mask a game UID: only the last three characters stay."""
    if not uid:
        return None
    return "***" + uid[-3:]


def _redact(text: str, sensitive: list[str]) -> str:
    """Remove redeem codes / full UIDs echoed inside free-text fields."""
    for value in sensitive:
        if value:
            text = text.replace(value, "[redacted]")
    return text


def build_run_result(
    *,
    run_id: int | None,
    trigger: str,
    commit: str | None,
    trace_id: str,
    started_at: datetime,
    finished_at: datetime,
    accounts: list[dict[str, Any]],
    checkin_results: CheckinResults,
    redeem_results: RedemptionResults,
    account_uids: dict[str, dict[Game, dict[str, str]]],
    failures: list[str],
    exit_code: int,
    mode: str = "full",
    batch_offline_at: dict[Game, int | None] | None = None,
    skipped_inactive: dict[Game, int] | None = None,
) -> dict[str, Any]:
    """Assemble the run document from the in-memory typed results."""
    sensitive = [
        code
        for games in redeem_results.values()
        for regions in games.values()
        for codes in regions.values()
        for code in codes
    ] + [
        uid
        for games in account_uids.values()
        for regions in games.values()
        for uid in regions.values()
    ]
    checkin: list[dict[str, Any]] = [
        {
            "account": account,
            "game": game.value.code,
            "game_name": game.value.name,
            "status": result["status"],
            "day": result.get("day"),
            "success": bool(result.get("success")),
            "retcode": result.get("retcode"),
            "message": _redact(result.get("message", ""), sensitive),
        }
        for account, games in checkin_results.items()
        for game, result in games.items()
    ]
    redeem: list[dict[str, Any]] = [
        {
            "account": account,
            "game": game.value.code,
            "game_name": game.value.name,
            "region": region,
            "uid": _mask_uid(account_uids.get(account, {}).get(game, {}).get(region)),
            "status": _redeem_status(result),
            "success": bool(result.get("success")),
            "retcode": result.get("retcode"),
            "error_kind": result.get("error_kind"),
            "outcome_unknown": bool(result.get("outcome_unknown")),
            "skipped_known_failure": bool(result.get("skipped_known_failure")),
            "skipped_already_redeemed": bool(result.get("skipped_already_redeemed")),
            "message": _redact(result.get("message", ""), sensitive),
        }
        for account, games in redeem_results.items()
        for game, regions in games.items()
        for region, codes in regions.items()
        for code, result in codes.items()
    ]
    return {
        "schema_version": SCHEMA_VERSION,
        "run": {
            "run_id": run_id,
            "started_at": started_at.astimezone(timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            ),
            "finished_at": finished_at.astimezone(timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            ),
            "duration_seconds": round((finished_at - started_at).total_seconds(), 1),
            "trace_id": trace_id,
            "trigger": trigger,
            "mode": mode,
            "commit": commit,
            "exit_code": exit_code,
        },
        # Whitelist: only these three fields may reach the file, even
        # if a caller passes a richer account dict by mistake.
        "accounts": [
            {
                "name": account.get("name"),
                "valid": bool(account.get("valid")),
                "email_mask": account.get("email_mask"),
            }
            for account in accounts
        ],
        "checkin": checkin,
        # Batch deadline per game (guide/material offline_at); only
        # games that actually had a batch or inactive skips appear.
        "cdkey_batches": [
            {
                "game": game.value.code,
                "game_name": game.value.name,
                "offline_at": offline,
                "offline_at_utc": (
                    datetime.fromtimestamp(offline, tz=timezone.utc).strftime(
                        "%Y-%m-%dT%H:%M:%SZ"
                    )
                    if offline is not None
                    else None
                ),
                "skipped_inactive": (skipped_inactive or {}).get(game, 0),
            }
            for game in Game
            for offline in [(batch_offline_at or {}).get(game)]
            if offline is not None or (skipped_inactive or {}).get(game, 0)
        ],
        "redeem": redeem,
        "failures": [_redact(failure, sensitive) for failure in failures],
        "summary": {
            "checkin_ok": sum(
                entry["status"] in {"claimed", "already_claimed"} for entry in checkin
            ),
            "checkin_no_character": sum(
                entry["status"] == "no_character" for entry in checkin
            ),
            "redeem_ok": sum(entry["status"] == "success" for entry in redeem),
            "redeem_failed": sum(
                entry["status"] in {"failed", "unknown"} for entry in redeem
            ),
            "redeem_skipped_known": sum(
                entry["status"] == "skipped_known_failure" for entry in redeem
            ),
            "redeem_skipped_redeemed": sum(
                entry["status"] == "skipped_already_redeemed" for entry in redeem
            ),
            "redeem_skipped_inactive": sum((skipped_inactive or {}).values()),
        },
    }


def write_run_result(
    data: dict[str, Any],
    directory: Path | None = None,
) -> Path | None:
    """Write one run file; returns its path, or None on any I/O error."""
    run = data.get("run", {})
    started_at = run.get("started_at", "") if isinstance(run, dict) else ""
    run_id = run.get("run_id") if isinstance(run, dict) else None
    trace_id = run.get("trace_id") if isinstance(run, dict) else None
    try:
        started_dt = datetime.strptime(started_at, "%Y-%m-%dT%H:%M:%SZ").replace(
            tzinfo=timezone.utc
        )
        filename = result_filename(
            started_dt,
            run_id=run_id if isinstance(run_id, int) else None,
            trace_id=trace_id if isinstance(trace_id, str) else None,
        )
    except (TypeError, ValueError):
        filename = result_filename(datetime.now(timezone.utc))
    directory = directory or resolve_results_dir()
    path = directory / filename
    try:
        directory.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    except OSError:
        return None
    return path
