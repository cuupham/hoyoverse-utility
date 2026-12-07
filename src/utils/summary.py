"""GitHub job summary - bảng kết quả hiển thị đầu trang của run."""

from __future__ import annotations

import os
import re

from src.config import SYSTEM_MESSAGES
from src.models.game import Game
from src.models.results import CheckinResults, RedeemResult, RedemptionResults
from src.utils.display import checkin_label, format_result_line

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


def _redeem_status_label(result: RedeemResult) -> str:
    if result.get("skipped_known_failure"):
        label = "⏭️ " + SYSTEM_MESSAGES["REDEEM_SKIPPED_KNOWN"]
        message = result.get("message", "")
        detail = message.removeprefix(SYSTEM_MESSAGES["REDEEM_SKIPPED_KNOWN"]).strip()
        return f"{label} {detail}" if detail else label
    if result.get("success"):
        return "✅ " + SYSTEM_MESSAGES["REDEEM_SUCCESS"]
    if result.get("outcome_unknown"):
        return "❌ " + SYSTEM_MESSAGES["REDEEM_OUTCOME_UNKNOWN"]
    retcode = result.get("retcode")
    prefix = f"[{retcode}] " if retcode is not None else ""
    return f"❌ {prefix}{result.get('message', '')}"


def _redeem_section(redeem_results: RedemptionResults) -> list[str]:
    """Full redeem table: no truncation — the summary is a view of the
    run result JSON, so it must not lose data the file keeps."""
    rows: list[str] = []
    skipped = 0
    for account, games in redeem_results.items():
        for game, regions in games.items():
            for region, codes in regions.items():
                for code, result in codes.items():
                    if result.get("skipped_known_failure"):
                        skipped += 1
                    rows.append(
                        f"| {_cell(account)} | {_cell(game.value.name)} | "
                        f"{_cell(region)} | {_cell(code)} | "
                        f"{_cell(_redeem_status_label(result))} |"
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
            f"\n{skipped} lượt bỏ qua (lỗi đã biết, không gọi API) — "
            "xem file kết quả JSON để biết chi tiết."
        )
    return lines


def build_summary(
    checkin_results: CheckinResults,
    failures: list[str],
    seconds: float,
    redeem_results: RedemptionResults | None = None,
) -> str:
    lines = [f"### {format_result_line(checkin_results, failures, seconds)}", ""]
    if checkin_results:
        lines += [
            "| Account | " + " | ".join(game.value.name for game in Game) + " |",
            "|---" * (len(Game) + 1) + "|",
        ]
        lines += [
            f"| {account} | "
            + " | ".join(checkin_label(results[game], markdown=True) for game in Game)
            + " |"
            for account, results in checkin_results.items()
        ]
    if redeem_results:
        lines += _redeem_section(redeem_results)
    if failures:
        lines += ["", *(f"- {_code_span(failure)}" for failure in failures)]
    return "\n".join(lines) + "\n"


def write_job_summary(
    checkin_results: CheckinResults,
    failures: list[str],
    seconds: float,
    redeem_results: RedemptionResults | None = None,
) -> None:
    path = os.environ.get(SUMMARY_PATH_ENV)
    if not path:
        return
    # A summary that cannot be written must not change the run's exit code.
    try:
        with open(path, "a", encoding="utf-8") as summary:
            summary.write(
                build_summary(checkin_results, failures, seconds, redeem_results)
            )
    except OSError:
        pass
