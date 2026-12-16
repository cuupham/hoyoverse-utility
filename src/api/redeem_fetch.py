"""Redeem Fetch API - Fetch CDKeys và UIDs từ HoYoLab"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.api.client import HttpSession

from src.api.client import parse_provider_envelope, request_json
from src.api.request_builder import build_page_info, build_rpc_headers
from src.config import SYSTEM_MESSAGES, URLS
from src.models.account import Account
from src.models.game import Game
from src.models.results import ProviderResult
from src.sanitize import has_unsafe_chars


async def fetch_cdkeys(
    session: HttpSession,
    account: Account,
    game: Game,
) -> ProviderResult[list[str]]:
    """Fetch danh sách CDKeys cho 1 game.

    Returns a typed outcome; successful empty material is not an API failure.
    Only codes still switched on (``code_status`` ON, or the field absent
    in an older payload shape) and not past their ``offline_at`` expiry
    are returned; OFF/expired codes are counted in ``skipped_inactive``
    instead of being redeemed or treated as an error.  The earliest
    ``offline_at`` among returned codes rides along on the result so the
    run summary can state the batch deadline.
    """
    game_info = game.value
    headers = build_rpc_headers(
        account,
        "hoyolab",
        build_page_info(game_info, ""),
        page_name="",
    )
    params = {"game_id": game_info.game_id}

    result = await request_json(
        session,
        URLS["fetch_cdkeys"],
        headers,
        params=params,
        cookie_jar=account.cookie_jar,
    )

    parsed = parse_provider_envelope(result)
    if not parsed.success:
        return ProviderResult(
            [], error=parsed.error, retcode=parsed.retcode, error_kind=parsed.error_kind
        )
    modules = parsed.data.get("modules")
    if not isinstance(modules, list):
        return ProviderResult.invalid([], SYSTEM_MESSAGES["ERR_INVALID_RESPONSE"])

    def invalid() -> ProviderResult[list[str]]:
        return ProviderResult.invalid([], SYSTEM_MESSAGES["ERR_INVALID_RESPONSE"])

    def epoch(value: object) -> int | None:
        # Bounded so a malformed payload (Infinity, year 99999) cannot
        # crash int()/fromtimestamp downstream; treated as absent.
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return int(value) if 0 < value < 4102444800 else None  # before 2100

    # Expiry is judged against the payload's own server clock when it
    # carries one, so a skewed local clock cannot drop a live batch.
    server_time = epoch(parsed.data.get("server_time")) or int(time.time())
    codes: list[str] = []
    skipped: set[str] = set()
    offlines: list[int] = []
    for module in modules:
        if not isinstance(module, dict):
            return invalid()
        group = module.get("exchange_group")
        if group is None:
            continue
        if not isinstance(group, dict):
            return invalid()
        bonuses = group.get("bonuses")
        if bonuses is None:
            continue
        if not isinstance(bonuses, list):
            return invalid()
        group_offline = epoch(group.get("offline_at"))
        for bonus in bonuses:
            if not isinstance(bonus, dict) or not isinstance(
                bonus.get("exchange_code", ""), str
            ):
                return invalid()
            code = bonus.get("exchange_code", "").strip()
            # A code is a single printable token; anything else would reach the logs.
            if has_unsafe_chars(code) or any(char.isspace() for char in code):
                return invalid()
            if not code:
                continue
            status = bonus.get("code_status")
            if status is not None and not isinstance(status, str):
                return invalid()
            raw_offline = bonus.get("offline_at")
            if (
                raw_offline is not None
                and epoch(raw_offline) is None
                and raw_offline != 0
            ):
                return invalid()
            offline = epoch(raw_offline) or group_offline
            inactive = (status is not None and status.upper() != "ON") or (
                offline is not None and offline <= server_time
            )
            if inactive:
                if code not in codes:
                    skipped.add(code)
                continue
            skipped.discard(code)
            if code not in codes:
                codes.append(code)
                if offline is not None:
                    offlines.append(offline)
    return ProviderResult(
        codes,
        retcode=0,
        offline_at=min(offlines) if offlines else None,
        skipped_inactive=len(skipped),
    )
