"""Game-role (UID/region) lookup for an account."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.api.client import HttpSession

from src.api.client import parse_provider_envelope, request_json
from src.api.request_builder import build_page_info, build_rpc_headers
from src.config import PAGE_NAME_HOME, SYSTEM_MESSAGES, URLS
from src.models.account import Account
from src.models.game import GAME_BY_BIZ, REGION_CODE_BY_VALUE, Game
from src.models.results import ProviderResult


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
        return ProviderResult.invalid(uids, SYSTEM_MESSAGES["ERR_INVALID_RESPONSE"])
    for role in roles:
        if not isinstance(role, dict) or not isinstance(role.get("game_biz"), str):
            return ProviderResult.invalid(
                {game: {} for game in Game},
                SYSTEM_MESSAGES["ERR_INVALID_RESPONSE"],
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
            return ProviderResult.invalid(
                {game: {} for game in Game},
                SYSTEM_MESSAGES["ERR_INVALID_RESPONSE"],
            )
        region_code = REGION_CODE_BY_VALUE.get((game, region))
        if region_code and uid:
            uids[game][region_code] = uid

    return ProviderResult(uids, retcode=0)
