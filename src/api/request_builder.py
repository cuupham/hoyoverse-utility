"""Construct consistent browser/RPC headers and game-specific sign requests."""

import json
from typing import Literal

from src.config import (
    COMMON_HEADERS,
    DEFAULT_TIMEZONE,
    ORIGINS,
    PAGE_NAME_HOME_GAME,
    RPC_CLIENT_TYPE,
    RPC_LANGUAGE,
    RPC_SHOW_TRANSLATED,
    RPC_SYS_VERSION,
)
from src.constants import CHROME_VERSION, JSON_SEPARATORS, SEC_CH_UA
from src.models.account import Account
from src.models.game import Game, GameInfo
from src.utils.cookie_jar import strip_time_relative_snapshot_cookies
from src.utils.timekeeping import current_hour, rpc_weekday


def generate_browser_headers() -> dict[str, str]:
    """Fixed Windows desktop Chrome profile matching the TLS target.

    The version is locked to IMPERSONATE_TARGET (see src/constants.py):
    a random User-Agent over a chrome152 ClientHello would itself be a
    fingerprint mismatch, so this must never be randomized.
    """
    return {
        "user-agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            f"(KHTML, like Gecko) Chrome/{CHROME_VERSION}.0.0.0 Safari/537.36"
        ),
        # Exact brand list of the impersonation preset (constants.py).
        "sec-ch-ua": SEC_CH_UA,
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"Windows"',
    }


BROWSER_HEADERS = generate_browser_headers()


def build_page_info(
    game_info: GameInfo | None = None, page_name: str = PAGE_NAME_HOME_GAME
) -> str:
    """Account-wide page metadata when game_info is None."""
    return json.dumps(
        {
            "pageName": page_name,
            "pageType": game_info.page_type if game_info else "",
            "pageId": "",
            "pageArrangement": "Hot" if page_name == PAGE_NAME_HOME_GAME else "",
            "gameId": game_info.game_id if game_info else "",
        },
        separators=JSON_SEPARATORS,
    )


def build_source_info(
    name: str = "", source_type: str = "", source_id: str = ""
) -> str:
    return json.dumps(
        {
            "sourceName": name,
            "sourceType": source_type,
            "sourceId": source_id,
            "sourceArrangement": "",
            "sourceGameId": "",
        },
        separators=JSON_SEPARATORS,
    )


def build_rpc_headers(
    account: Account,
    origin_key: Literal["hoyolab", "act_hoyolab"],
    page_info: str,
    page_name: str,
    source_info: str | None = None,
    game: Game | None = None,
) -> dict[str, str]:
    headers = {
        **COMMON_HEADERS,
        **BROWSER_HEADERS,
        **ORIGINS[origin_key],
        # Copied snapshot minus timestamp-bound cookies (DEVICEFP
        # trio); server-set cookies overlay this in request_json via
        # the account's jar.
        "Cookie": strip_time_relative_snapshot_cookies(account.cookie_str),
        "x-rpc-client_type": RPC_CLIENT_TYPE,
        "x-rpc-device_id": account.mhy_uuid,
        "x-rpc-hour": current_hour(),
        "x-rpc-language": RPC_LANGUAGE,
        "x-rpc-lrsag": "",
        "x-rpc-page_info": page_info,
        "x-rpc-page_name": page_name,
        "x-rpc-show-translated": RPC_SHOW_TRANSLATED,
        "x-rpc-source_info": source_info or build_source_info(),
        "x-rpc-sys_version": RPC_SYS_VERSION,
        "x-rpc-timezone": DEFAULT_TIMEZONE,
        "x-rpc-weekday": rpc_weekday(),
    }
    if game:
        headers["x-rpc-signgame"] = game.value.sign_game
    return headers


def build_sign_payload(game: Game) -> dict[str, str]:
    payload = {"act_id": game.value.act_id}
    if not game.value.sign_lang_in_query:
        payload["lang"] = RPC_LANGUAGE
    return payload


def build_sign_params(game: Game) -> dict[str, str] | None:
    """Games with sign_lang_in_query send lang in the query string; the
    others send it in the body."""
    return {"lang": RPC_LANGUAGE} if game.value.sign_lang_in_query else None


def build_sign_headers(account: Account, game: Game, page_name: str) -> dict[str, str]:
    headers = build_rpc_headers(
        account,
        "act_hoyolab",
        build_page_info(game.value, page_name),
        page_name,
        game=game,
    )
    if game.value.sign_lang_in_query:
        headers.update(
            {
                "content-type": "application/json;charset=UTF-8",
                "x-rpc-app_version": "",
                "x-rpc-device_name": "",
            }
        )
    return headers
