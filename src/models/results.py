"""Shared transport, provider and application outcomes (Python 3.11 compatible)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Generic, Literal, TypedDict, TypeVar

from src.models.game import REGIONS, Game

if TYPE_CHECKING:
    from src.models.account import Account

T = TypeVar("T")
ErrorKind = Literal[
    "network",
    "timeout",
    "http_error",
    "invalid_json",
    "invalid_response",
    "unknown",
    "provider",
]
CheckinStatus = Literal[
    "claimed", "already_claimed", "no_character", "challenge", "failed"
]
CookieStatus = Literal["valid", "invalid_credentials", "check_failed"]
RunMode = Literal["full", "redeem-only", "checkin-only"]
RUN_MODES: tuple[RunMode, ...] = ("full", "redeem-only", "checkin-only")


@dataclass(frozen=True)
class ProviderResult(Generic[T]):
    """Successful empty data differs from a failed provider operation."""

    data: T
    error: str | None = None
    retcode: int | None = None
    error_kind: ErrorKind | None = None
    # guide/material batch metadata (fetch_cdkeys only): earliest
    # offline_at epoch among the returned codes, and how many listed
    # codes were skipped as OFF/expired.  None/0 when the payload does
    # not carry the fields (older shape) or for other providers.
    offline_at: int | None = None
    skipped_inactive: int = 0

    @property
    def success(self) -> bool:
        return self.error is None

    @classmethod
    def invalid(cls, data: T, message: str) -> ProviderResult[T]:
        """Provider payload did not match the expected shape."""
        return cls(data, error=message, retcode=0, error_kind="invalid_response")


@dataclass(frozen=True)
class RedemptionData:
    """Usable redemption inputs and unrecovered fetch failures."""

    cdkeys: dict[Game, list[str]]
    account_uids: AccountUids
    errors: list[str] = field(default_factory=list)
    # Per-game batch expiry (offline_at epoch) and OFF/expired skip
    # counts from guide/material; empty when unknown.
    batch_offline_at: dict[Game, int | None] = field(default_factory=dict)
    skipped_inactive: dict[Game, int] = field(default_factory=dict)


@dataclass(frozen=True)
class AccountValidationResult:
    valid_accounts: list[Account]
    errors: list[str] = field(default_factory=list)
    # Masked email per account name, as returned by the cookie check
    # (None when the check did not return one). Used for the run result
    # file; never contains a cookie or full email address.
    email_masks: dict[str, str | None] = field(default_factory=dict)


class _HttpRequired(TypedDict):
    success: bool


class HttpCallResult(_HttpRequired, total=False):
    """HTTP/JSON transport outcome; data is the unparsed provider envelope."""

    data: Any
    error: ErrorKind
    message: str
    status: int
    retry_after: float


class CookieValidationResult(TypedDict):
    valid: bool
    status: CookieStatus
    email_mask: str | None
    error: str | None


class _CheckinInfoRequired(TypedDict):
    is_sign: bool
    total_sign_day: int
    error: str | None


class CheckinInfoResult(_CheckinInfoRequired, total=False):
    retcode: int | None
    error_kind: ErrorKind | None


class _ActionRequired(TypedDict):
    success: bool
    message: str


class _CheckinRequired(_ActionRequired):
    status: CheckinStatus


class CheckinResult(_CheckinRequired, total=False):
    day: int | None
    retcode: int
    action_required: bool
    error_kind: ErrorKind | None
    outcome_unknown: bool


class RedeemResult(_ActionRequired, total=False):
    retcode: int
    error_kind: ErrorKind | None
    outcome_unknown: bool
    retry_after: float
    # True when the attempt was skipped from the known-failure list
    # (src/utils/known_failures.py) without calling the provider.
    skipped_known_failure: bool
    # True when skipped because this account/game/region/code already
    # redeemed successfully in an earlier run (same state store).
    skipped_already_redeemed: bool


CheckinResults = dict[str, dict[Game, CheckinResult]]
RedemptionResults = dict[str, dict[Game, dict[str, dict[str, RedeemResult]]]]
# account -> game -> region_code -> uid, as fetched by fetch_all_uids.
AccountUids = dict[str, dict[Game, dict[str, str]]]


def region_codes(game: Game, uids_by_region: dict[str, str]) -> list[str]:
    """Region codes an account has a character on, in registry order.

    Check-in itself is per account/game (one sign covers every
    character), so this list is display context for a check-in cell,
    not a set of separate check-ins.
    """
    known = [code for code in REGIONS[game] if code in uids_by_region]
    unknown = sorted(set(uids_by_region) - set(REGIONS[game]))
    return known + unknown


RedeemStatus = Literal[
    "skipped_already_redeemed",
    "skipped_known_failure",
    "success",
    "unknown",
    "failed",
]


def redeem_status(result: RedeemResult) -> RedeemStatus:
    """One classification rule for every redeem renderer.

    Priority is fixed: skipped (already redeemed, then known failure)
    beats success, which beats outcome-unknown, which beats failed.
    Renderers map this status to their own label; they must not
    re-derive the priority.
    """
    if result.get("skipped_already_redeemed"):
        return "skipped_already_redeemed"
    if result.get("skipped_known_failure"):
        return "skipped_known_failure"
    if result.get("success"):
        return "success"
    if result.get("outcome_unknown"):
        return "unknown"
    return "failed"


def iter_redeem_results(
    redeem_results: RedemptionResults,
) -> list[tuple[str, Game, str, str, RedeemResult]]:
    """Flatten account -> game -> region -> code -> result, in order."""
    return [
        (account, game, region, code, result)
        for account, games in redeem_results.items()
        for game, regions in games.items()
        for region, codes in regions.items()
        for code, result in codes.items()
    ]
