"""Check-in API - Điểm danh hàng ngày"""

from __future__ import annotations  # Enable forward references for type hints

import asyncio
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.api.client import HttpSession

from src.api.client import parse_provider_envelope, request_json
from src.api.request_builder import (
    build_page_info,
    build_rpc_headers,
    build_sign_headers,
    build_sign_params,
    build_sign_payload,
    build_source_info,
)
from src.config import (
    PAGE_NAME_HOME,
    PAGE_NAME_HOME_GAME,
    RETCODE_ALREADY_SIGNED,
    RETCODE_INVALID_CREDENTIALS,
    RETCODE_NO_CHARACTER,
    RPC_LANGUAGE,
    SYSTEM_MESSAGES,
    URLS,
)
from src.models.account import Account
from src.models.game import Game
from src.models.results import (
    CheckinInfoResult,
    CheckinResult,
    CookieValidationResult,
    ErrorKind,
)
from src.utils.sanitize import sanitize_remote_text

# Sign errors where the sign may still have applied server-side, so the
# outcome is reconciled by re-reading sign info before reporting.
# Deliberately broader than redeem's set (redeem_exchange.py): check-in
# treats every http_error as ambiguous, redeem only 3xx/5xx, because a
# redeem POST must not be reclassified on a definite 4xx answer.
_AMBIGUOUS_SIGN_ERROR_KINDS: frozenset[ErrorKind] = frozenset(
    {
        "timeout",
        "network",
        "http_error",
        "invalid_json",
        "invalid_response",
        "unknown",
    }
)


def _already_claimed_result(info: CheckinInfoResult) -> CheckinResult:
    return CheckinResult(
        success=True,
        status="already_claimed",
        day=info["total_sign_day"],
        message=SYSTEM_MESSAGES["CHECKIN_ALREADY"],
    )


def _failed_result(
    message: str,
    retcode: int | None,
    error_kind: ErrorKind | None,
    *,
    unknown: bool = False,
) -> CheckinResult:
    """Failed sign; ``unknown`` marks an unconfirmed outcome, like redeem.

    HoYoLAB reports a missing character on info or sign depending on
    the game, hence the no_character status keyed on the retcode.
    """
    result = CheckinResult(
        success=False,
        status=(
            "no_character"
            if not unknown and retcode == RETCODE_NO_CHARACTER
            else "failed"
        ),
        day=None,
        message=(
            f"{SYSTEM_MESSAGES['REDEEM_OUTCOME_UNKNOWN']} · {message}"
            if unknown
            else message
        ),
        error_kind=error_kind,
    )
    if unknown:
        result["outcome_unknown"] = True
    if retcode is not None:
        result["retcode"] = retcode
    return result


async def _reconcile_sign(
    session: HttpSession, account: Account, game: Game
) -> CheckinResult | None:
    confirmed = await get_checkin_info(session, account, game)
    if confirmed["error"] or not confirmed["is_sign"]:
        return None
    return _already_claimed_result(confirmed)


async def check_cookie(
    session: HttpSession, account: Account
) -> CookieValidationResult:
    """Kiểm tra cookie còn hợp lệ không."""
    headers = build_rpc_headers(
        account,
        "hoyolab",
        build_page_info(page_name=PAGE_NAME_HOME),
        PAGE_NAME_HOME,
        build_source_info(
            "HomeUserPage", "Post", account.cookies.get("account_id_v2", "")
        ),
    )

    result = await request_json(
        session, URLS["check_cookie"], headers, cookie_jar=account.cookie_jar
    )

    parsed = parse_provider_envelope(result)
    raw_email = parsed.data.get("email_mask")
    email = sanitize_remote_text(raw_email) if isinstance(raw_email, str) else ""
    if parsed.success and email:
        return CookieValidationResult(
            valid=True, status="valid", email_mask=email, error=None
        )
    if parsed.retcode == RETCODE_INVALID_CREDENTIALS:
        # -100 means the cookie is dead; say so plainly (with the account
        # name attached by the caller) instead of repeating the provider's
        # generic message, so rotation is obvious in the log.
        return CookieValidationResult(
            valid=False,
            status="invalid_credentials",
            email_mask=None,
            error="cookie hết hạn, cần lấy lại",
        )
    return CookieValidationResult(
        valid=False,
        status="check_failed",
        email_mask=None,
        error=parsed.error or SYSTEM_MESSAGES["ERR_INVALID_RESPONSE"],
    )


async def get_checkin_info(
    session: HttpSession, account: Account, game: Game
) -> CheckinInfoResult:
    """Kiểm tra đã điểm danh chưa."""
    game_info = game.value

    headers = build_rpc_headers(
        account,
        "act_hoyolab",
        build_page_info(game_info, PAGE_NAME_HOME_GAME),
        PAGE_NAME_HOME_GAME,
        game=game,
    )

    params = {"lang": RPC_LANGUAGE, "act_id": game_info.act_id}

    result = await request_json(
        session,
        game_info.checkin_info_url,
        headers,
        params=params,
        cookie_jar=account.cookie_jar,
    )

    parsed = parse_provider_envelope(result)
    if not parsed.success:
        return CheckinInfoResult(
            is_sign=False,
            total_sign_day=0,
            error=parsed.error,
            retcode=parsed.retcode,
            error_kind=parsed.error_kind,
        )
    info = parsed.data
    if (
        type(info.get("is_sign")) is not bool
        or type(info.get("total_sign_day")) is not int
        or info["total_sign_day"] < 0
    ):
        return CheckinInfoResult(
            is_sign=False,
            total_sign_day=0,
            error=SYSTEM_MESSAGES["ERR_INVALID_RESPONSE"],
            retcode=0,
            error_kind="invalid_response",
        )
    return CheckinInfoResult(
        is_sign=info["is_sign"],
        total_sign_day=info["total_sign_day"],
        error=None,
        retcode=0,
    )


async def do_checkin(
    session: HttpSession, account: Account, game: Game
) -> CheckinResult:
    """Thực hiện điểm danh."""
    game_info = game.value

    # Kiểm tra đã điểm danh chưa
    info = await get_checkin_info(session, account, game)

    if info["error"]:
        return _failed_result(
            info["error"], info.get("retcode"), info.get("error_kind")
        )

    if info["is_sign"]:
        return _already_claimed_result(info)

    headers = build_sign_headers(account, game, PAGE_NAME_HOME_GAME)

    sign_result = await request_json(
        session,
        game_info.checkin_sign_url,
        headers,
        json_data=build_sign_payload(game),
        params=build_sign_params(game),
        method="POST",
        retry=False,
        cookie_jar=account.cookie_jar,
    )

    parsed = parse_provider_envelope(sign_result)
    if not parsed.success:
        # A lost response or an already-claimed race can follow an applied sign.
        # Any transport failure leaves the outcome unconfirmed, so reconcile
        # by reading state; a definite provider rejection needs no read-back.
        ambiguous = (
            parsed.error_kind in _AMBIGUOUS_SIGN_ERROR_KINDS
            or parsed.retcode == RETCODE_ALREADY_SIGNED
        )
        if ambiguous:
            reconciled = await _reconcile_sign(session, account, game)
            if reconciled is not None:
                return reconciled
            return _failed_result(
                parsed.error or SYSTEM_MESSAGES["REQUEST_FAILED"],
                parsed.retcode,
                parsed.error_kind,
                unknown=True,
            )
        return _failed_result(
            parsed.error or SYSTEM_MESSAGES["REQUEST_FAILED"],
            parsed.retcode,
            parsed.error_kind,
        )

    risk = parsed.data.get("gt_result", parsed.data)
    invalid_risk = not isinstance(risk, dict) or (
        (
            "is_risk" in risk
            and (
                type(risk["is_risk"]) not in {bool, int}
                or risk["is_risk"] not in (0, 1)
            )
        )
        or ("risk_code" in risk and type(risk["risk_code"]) is not int)
        or any(
            key in risk and not isinstance(risk[key], str)
            for key in ("gt", "challenge")
        )
    )
    if invalid_risk:
        reconciled = await _reconcile_sign(session, account, game)
        if reconciled is not None:
            return reconciled
        # The sign response was unreadable, so the sign may have applied.
        return _failed_result(
            SYSTEM_MESSAGES["ERR_INVALID_RESPONSE"],
            0,
            "invalid_response",
            unknown=True,
        )
    if risk.get("is_risk") or (
        risk.get("risk_code") and risk.get("gt") and risk.get("challenge")
    ):
        return CheckinResult(
            success=False,
            status="challenge",
            day=None,
            message=SYSTEM_MESSAGES["CHECKIN_CHALLENGE"],
            action_required=True,
            retcode=0,
        )
    return CheckinResult(
        success=True,
        status="claimed",
        day=info["total_sign_day"] + 1,
        message=SYSTEM_MESSAGES["CHECKIN_SUCCESS"],
    )


async def run_checkin_for_account(
    session: HttpSession, account: Account
) -> dict[Game, CheckinResult]:
    """Chạy check-in cho 1 account với tất cả games."""
    tasks = [do_checkin(session, account, game) for game in Game]
    game_results = await asyncio.gather(*tasks)
    return dict(zip(Game, game_results, strict=True))
