"""Redeem Fetch API - Fetch CDKeys và UIDs từ HoYoLab"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.api.client import HttpSession

from src.api.client import parse_provider_envelope, request_json
from src.api.request_builder import build_page_info, build_rpc_headers
from src.config import PAGE_NAME_HOME, SYSTEM_MESSAGES, URLS
from src.models.account import Account
from src.models.game import GAME_BY_BIZ, REGION_CODE_BY_VALUE, Game
from src.models.results import ProviderResult
from src.utils.sanitize import has_unsafe_chars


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
        return ProviderResult(
            [],
            error=SYSTEM_MESSAGES["ERR_INVALID_RESPONSE"],
            retcode=0,
            error_kind="invalid_response",
        )

    def invalid() -> ProviderResult[list[str]]:
        return ProviderResult(
            [],
            error=SYSTEM_MESSAGES["ERR_INVALID_RESPONSE"],
            retcode=0,
            error_kind="invalid_response",
        )

    def epoch(value: object) -> int | None:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        return int(value) if value > 0 else None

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


async def fetch_all_uids(
    session: HttpSession, account: Account
) -> ProviderResult[dict[Game, dict[str, str]]]:
    """Fetch tất cả UIDs cho account trong 1 request.

    getUserGameRolesByLtoken (không kèm region/game_biz) trả về MỌI game role
    account đang sở hữu. Trước đây loop 3 games × N regions = nhiều request rỗng;
    giờ chỉ 1 request rồi map ngược (game_biz → Game, region_value → region_code).

    Returns:
        dict[Game, dict[region_code, uid]] — game/region account không chơi sẽ rỗng.
    """
    uids: dict[Game, dict[str, str]] = {game: {} for game in Game}

    headers = build_rpc_headers(
        account,
        "hoyolab",
        build_page_info(page_name=PAGE_NAME_HOME),
        page_name=PAGE_NAME_HOME,
    )

    result = await request_json(
        session, URLS["fetch_uid"], headers, cookie_jar=account.cookie_jar
    )

    parsed = parse_provider_envelope(result)
    if not parsed.success:
        return ProviderResult(
            uids,
            error=parsed.error,
            retcode=parsed.retcode,
            error_kind=parsed.error_kind,
        )
    roles = parsed.data.get("list")
    if not isinstance(roles, list):
        return ProviderResult(
            uids,
            error=SYSTEM_MESSAGES["ERR_INVALID_RESPONSE"],
            retcode=0,
            error_kind="invalid_response",
        )
    for role in roles:
        if not isinstance(role, dict) or not isinstance(role.get("game_biz"), str):
            return ProviderResult(
                {game: {} for game in Game},
                error=SYSTEM_MESSAGES["ERR_INVALID_RESPONSE"],
                retcode=0,
                error_kind="invalid_response",
            )
        game = GAME_BY_BIZ.get(role["game_biz"])
        if game is None:
            continue  # Game không được hỗ trợ (vd Honkai 3rd, Tears of Themis)

        region = role.get("region")
        uid = role.get("game_uid")
        if (
            not isinstance(region, str)
            or not isinstance(uid, str)
            or not (uid.isascii() and uid.isdigit())
        ):
            return ProviderResult(
                {game: {} for game in Game},
                error=SYSTEM_MESSAGES["ERR_INVALID_RESPONSE"],
                retcode=0,
                error_kind="invalid_response",
            )
        region_code = REGION_CODE_BY_VALUE.get((game, region))
        if region_code and uid:
            uids[game][region_code] = uid

    return ProviderResult(uids, retcode=0)
