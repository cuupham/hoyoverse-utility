"""Clock values shared by CLI output and provider request metadata."""

import time
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from src.config import DEFAULT_TIMEZONE

TZ = ZoneInfo(DEFAULT_TIMEZONE)


def current_hour() -> str:
    return f"{datetime.now(TZ).hour:02}"


def rpc_weekday() -> str:
    return str(datetime.now(TZ).isoweekday())


def unix_ms() -> int:
    return int(time.time() * 1000)


ISO_UTC_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def format_iso_utc(moment: datetime) -> str:
    """Second-precision UTC timestamp used in state/result files."""
    return moment.astimezone(UTC).strftime(ISO_UTC_FORMAT)


def parse_iso_utc(text: str) -> datetime:
    """Inverse of format_iso_utc; raises ValueError on bad input."""
    return datetime.strptime(text, ISO_UTC_FORMAT).replace(tzinfo=UTC)
