"""GitHub job summary - bảng kết quả hiển thị đầu trang của run."""

from __future__ import annotations

import os
import re
from datetime import datetime

from src.config import SYSTEM_MESSAGES, VERDICT_FAILED, VERDICT_OK
from src.models.game import Game
from src.models.results import (
    AccountUids,
    CheckinResult,
    CheckinResults,
    RedeemResult,
    RedemptionResults,
    RunMode,
    iter_redeem_results,
    redeem_status,
    region_codes,
)
from src.utils.display import checkin_label, format_result_line
from src.utils.sanitize import mask_sensitive, redact_sensitive
from src.utils.timekeeping import TZ

SUMMARY_PATH_ENV = "GITHUB_STEP_SUMMARY"


def _code_span(text: str) -> str:
    """Render text literally: no links, images, HTML or autolinks in the summary.

    Failure lines embed provider-controlled messages, so they must not be parsed
    as Markdown. The fence is longer than any backtick run inside the text.
    """
    runs = [len(part) for part in re.findall(r"`+", text)]
    longest = max(runs, default=0)
    fence = "`" * (longest + 1)
    pad = " " if text.startswith("`") or text.endswith("`") else ""
    return f"{fence}{pad}{text}{pad}{fence}"


def _cell(text: str) -> str:
    """One table cell: provider text must not break the table layout."""
    return text.replace("|", "/").replace("\n", " ").replace("\r", " ")


def _checkin_cell(result: CheckinResult, regions: list[str]) -> str:
    """Check-in cell with the servers it covers on a smaller second line.

    One sign covers every character on the account, so the servers are
    context for the single result, not separate results.
    """
    label = checkin_label(result, markdown=True)
    if not regions:
        return label
    servers = " · ".join(_cell(region) for region in regions)
    return f"{label}<br><sub>{servers}</sub>"


def _redeem_status_label(result: RedeemResult, code: str) -> str:
    status = redeem_status(result)
    if status == "skipped_already_redeemed":
        return "⏭️ " + SYSTEM_MESSAGES["REDEEM_SKIPPED_REDEEMED"]
    if status == "skipped_known_failure":
        label = "⏭️ " + SYSTEM_MESSAGES["REDEEM_SKIPPED_KNOWN"]
        message = result.get("message", "")
        detail = redact_sensitive(
            message.removeprefix(SYSTEM_MESSAGES["REDEEM_SKIPPED_KNOWN"]).strip(),
            [code],
        )
        return f"{label} {detail}" if detail else label
    if status == "success":
        return "✅ " + SYSTEM_MESSAGES["REDEEM_SUCCESS"]
    if status == "unknown":
        return "❌ " + SYSTEM_MESSAGES["REDEEM_OUTCOME_UNKNOWN"]
    retcode = result.get("retcode")
    prefix = f"[{retcode}] " if retcode is not None else ""
    return f"❌ {prefix}{redact_sensitive(result.get('message', ''), [code])}"


def _redeem_section(redeem_results: RedemptionResults) -> list[str]:
    """Redeem table with masked codes: the summary is a public surface,
    so full redeem codes never appear here (nor echoed in messages)."""
    rows: list[str] = []
    skipped = 0
    for account, game, region, code, result in iter_redeem_results(redeem_results):
        if redeem_status(result).startswith("skipped_"):
            skipped += 1
        rows.append(
            f"| {_cell(account)} | {_cell(game.value.name)} | "
            f"{_cell(region)} | {_cell(mask_sensitive(code))} | "
            f"{_cell(_redeem_status_label(result, code))} |"
        )
    if not rows:
        return []
    lines = [
        "",
        "### Redeem",
        "",
        "| Account | Game | Region | Code | Kết quả |",
        "|---|---|---|---|---|",
        *rows,
    ]
    if skipped:
        lines.append(
            f"\n{skipped} lượt bỏ qua (đã redeem thành công hoặc lỗi đã biết, "
            "không gọi API) — xem file kết quả JSON để biết chi tiết."
        )
    return lines


def _batch_lines(
    batch_offline_at: dict[Game, int | None] | None,
    skipped_inactive: dict[Game, int] | None,
) -> list[str]:
    """Batch deadline lines, so a failure alert can state the time left."""
    lines = []
    for game in Game:
        offline = (batch_offline_at or {}).get(game)
        skipped = (skipped_inactive or {}).get(game, 0)
        if offline is None and not skipped:
            continue
        details = []
        if offline is not None:
            vn = datetime.fromtimestamp(offline, tz=TZ)
            details.append(f"hết hạn {vn:%H:%M %d/%m/%Y} (giờ VN)")
        if skipped:
            details.append(f"bỏ qua {skipped} code OFF/hết hạn")
        lines.append(f"- Batch code {game.value.name}: " + ", ".join(details))
    return lines


def build_summary(
    checkin_results: CheckinResults,
    failures: list[str],
    seconds: float,
    redeem_results: RedemptionResults | None = None,
    mode: RunMode = "full",
    batch_offline_at: dict[Game, int | None] | None = None,
    skipped_inactive: dict[Game, int] | None = None,
    account_uids: AccountUids | None = None,
) -> str:
    if mode == "redeem-only":
        verdict = VERDICT_FAILED if failures else VERDICT_OK
        header = (
            f"KẾT QUẢ  {verdict} · redeem-only (không điểm danh) · "
            f"{len(failures)} lỗi · {seconds:.1f}s"
        )
        lines = [f"### {header}", ""]
    elif mode == "checkin-only":
        header = (
            f"{format_result_line(checkin_results, failures, seconds)}"
            " · checkin-only (không fetch code/redeem)"
        )
        lines = [f"### {header}", ""]
    else:
        lines = [f"### {format_result_line(checkin_results, failures, seconds)}", ""]
    if checkin_results:
        lines += [
            "| Account | " + " | ".join(game.value.name for game in Game) + " |",
            "|---" * (len(Game) + 1) + "|",
        ]
        lines += [
            f"| {account} | "
            + " | ".join(
                _checkin_cell(
                    results[game],
                    region_codes(
                        game,
                        (account_uids or {}).get(account, {}).get(game, {}),
                    ),
                )
                for game in Game
            )
            + " |"
            for account, results in checkin_results.items()
        ]
    if redeem_results:
        lines += _redeem_section(redeem_results)
    batch_lines = _batch_lines(batch_offline_at, skipped_inactive)
    if batch_lines:
        lines += ["", *batch_lines]
    if failures:
        known_codes = [
            code
            for games in (redeem_results or {}).values()
            for regions in games.values()
            for codes in regions.values()
            for code in codes
        ]
        lines += [
            "",
            *(
                f"- {_code_span(redact_sensitive(failure, known_codes))}"
                for failure in failures
            ),
        ]
    return "\n".join(lines) + "\n"


def write_job_summary(
    checkin_results: CheckinResults,
    failures: list[str],
    seconds: float,
    redeem_results: RedemptionResults | None = None,
    mode: RunMode = "full",
    batch_offline_at: dict[Game, int | None] | None = None,
    skipped_inactive: dict[Game, int] | None = None,
    account_uids: AccountUids | None = None,
) -> None:
    path = os.environ.get(SUMMARY_PATH_ENV)
    if not path:
        return
    # A summary that cannot be written must not change the run's exit code.
    try:
        with open(path, "a", encoding="utf-8") as summary:
            summary.write(
                build_summary(
                    checkin_results,
                    failures,
                    seconds,
                    redeem_results,
                    mode,
                    batch_offline_at=batch_offline_at,
                    skipped_inactive=skipped_inactive,
                    account_uids=account_uids,
                )
            )
    except OSError:
        pass
