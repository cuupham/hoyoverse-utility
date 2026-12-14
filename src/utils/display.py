"""Display labels shared by the job summary."""

from __future__ import annotations

from src.config import CHECKIN_LABELS, SYSTEM_MESSAGES, VERDICT_FAILED, VERDICT_OK
from src.models.results import CheckinResult, CheckinResults


def checkin_label(result: CheckinResult, *, markdown: bool = False) -> str:
    """Cell của check-in; job summary thêm icon phía trước."""
    if result.get("outcome_unknown"):
        # Unconfirmed outcome: same "Chưa xác định" wording as redeem.
        text, icon = SYSTEM_MESSAGES["REDEEM_OUTCOME_UNKNOWN"], "❌"
    else:
        text, icon = CHECKIN_LABELS[result["status"]]
    label = text.format(day=result.get("day"))
    return f"{icon} {label}" if markdown else label


def format_result_line(
    checkin_results: CheckinResults, failures: list[str], seconds: float
) -> str:
    statuses = [
        result["status"]
        for games in checkin_results.values()
        for result in games.values()
    ]
    return SYSTEM_MESSAGES["RESULT_LINE"].format(
        verdict=VERDICT_FAILED if failures else VERDICT_OK,
        ok=sum(status in {"claimed", "already_claimed"} for status in statuses),
        skipped=statuses.count("no_character"),
        errors=len(failures),
        seconds=seconds,
    )
