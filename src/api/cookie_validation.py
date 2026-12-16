"""Cookie validation against the HoYoLAB account endpoint."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.api.client import HttpSession

from src.api.client import parse_provider_envelope, request_json
from src.api.request_builder import (
    build_page_info,
    build_rpc_headers,
    build_source_info,
)
from src.config import (
    PAGE_NAME_HOME,
    RETCODE_INVALID_CREDENTIALS,
    SYSTEM_MESSAGES,
    URLS,
)
from src.models.account import Account
from src.models.results import CookieValidationResult
from src.sanitize import sanitize_remote_text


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
