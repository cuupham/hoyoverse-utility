"""Immutable supported-game metadata and region mappings.

Single source of truth: ``src/games.json``. Every game — its provider
identifiers, its three endpoint URLs and its region map — lives in that
file, and this module only validates it and derives the lookups.

Adding a game = add one entry to ``games.json`` plus one member line in
the ``Game`` enum below (mypy strict needs members it can see, so the
enum itself cannot be built dynamically); no other ``src/`` change is
needed unless the game uses a different sign/API shape than the Sol/Luna
variants already described by ``sign_lang_in_query``. Removing a game =
delete its entry and its member line. A bad entry fails loudly at import
time with the field and game named, never with a ``KeyError`` halfway
through a run.

``GAMES_FILE`` (env var) may point at another registry file — used by
tests to load a fake game without touching the shipped file. Note the
registry and the enum must agree exactly: a file used at import time
must contain every enum member, and every entry must have a member;
``load_game_registry()`` on its own accepts any well-formed file.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Any

# Game codes come from games.json now, so the code type is a plain str;
# the registry loader rejects duplicates and empty codes at import.
GameCode = str

DEFAULT_GAMES_FILE = Path(__file__).resolve().parent.parent / "games.json"
GAMES_FILE_ENV = "GAMES_FILE"

_REQUIRED_STR_FIELDS = (
    "key",
    "code",
    "name",
    "short_name",
    "game_id",
    "act_id",
    "game_biz",
    "sign_game",
)
_REQUIRED_URL_FIELDS = ("checkin_info", "checkin_sign", "redeem")
_REGISTRY_VERSION = 1


@dataclass(frozen=True)
class GameInfo:
    """Provider identifiers and endpoints; HTTP request construction
    belongs to the adapter."""

    code: GameCode
    name: str
    short_name: str
    game_id: str
    act_id: str
    game_biz: str
    sign_game: str
    checkin_info_url: str
    checkin_sign_url: str
    redeem_url: str
    page_type: str = ""
    # Sign flow variant: True sends `lang` in the query string (and the
    # extra app headers) and omits it from the body; False sends `lang`
    # in the body instead. Genshin uses the query variant, Star Rail and
    # ZZZ the body variant. A new game picks its variant here instead of
    # adding a `game is Game.X` branch in the request builder.
    sign_lang_in_query: bool = False


def _registry_error(path: Path, message: str) -> ValueError:
    return ValueError(f"Invalid games registry {path}: {message}")


def _require_str(entry: dict[str, Any], field: str, key: str, path: Path) -> str:
    value = entry.get(field)
    if not isinstance(value, str) or not value.strip():
        raise _registry_error(
            path,
            f"game {key!r}: field {field!r} is required and must be a non-empty string",
        )
    return value


def _require_bool(entry: dict[str, Any], field: str, key: str, path: Path) -> bool:
    value = entry.get(field, False)
    if not isinstance(value, bool):
        raise _registry_error(path, f"game {key!r}: field {field!r} must be a boolean")
    return value


def _require_urls(entry: dict[str, Any], key: str, path: Path) -> dict[str, str]:
    urls = entry.get("urls")
    if not isinstance(urls, dict):
        raise _registry_error(path, f"game {key!r}: field 'urls' is required")
    out: dict[str, str] = {}
    for field in _REQUIRED_URL_FIELDS:
        value = urls.get(field)
        if not isinstance(value, str) or not value.startswith("https://"):
            raise _registry_error(
                path,
                f"game {key!r}: urls.{field!r} is required and must be an https URL",
            )
        out[field] = value
    return out


def _require_regions(entry: dict[str, Any], key: str, path: Path) -> dict[str, str]:
    regions = entry.get("regions")
    if not isinstance(regions, dict) or not regions:
        raise _registry_error(
            path, f"game {key!r}: field 'regions' is required and must not be empty"
        )
    out: dict[str, str] = {}
    for region_code, region_value in regions.items():
        if (
            not isinstance(region_code, str)
            or not region_code.strip()
            or not isinstance(region_value, str)
            or not region_value.strip()
        ):
            raise _registry_error(
                path,
                f"game {key!r}: regions must map a non-empty region code to a "
                "non-empty region value",
            )
        out[region_code] = region_value
    return out


def load_game_registry(
    path: str | Path | None = None,
) -> list[tuple[str, GameInfo, dict[str, str]]]:
    """Load ``(member name, GameInfo, regions)`` entries from a registry file.

    Raises :class:`ValueError` naming the file, game and field when the
    registry is missing, malformed, or incomplete — so a bad entry is
    caught at import/startup instead of mid-run.
    """
    resolved = (
        Path(path)
        if path is not None
        else Path(os.environ.get(GAMES_FILE_ENV, "") or DEFAULT_GAMES_FILE)
    )
    try:
        raw = json.loads(resolved.read_text(encoding="utf-8"))
    except OSError as exc:
        raise _registry_error(resolved, f"cannot be read: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise _registry_error(resolved, f"is not valid JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise _registry_error(resolved, "top level must be a JSON object")
    if raw.get("version") != _REGISTRY_VERSION:
        raise _registry_error(
            resolved, f"version must be {_REGISTRY_VERSION}, got {raw.get('version')!r}"
        )
    games = raw.get("games")
    if not isinstance(games, list) or not games:
        raise _registry_error(resolved, "field 'games' must be a non-empty list")

    entries: list[tuple[str, GameInfo, dict[str, str]]] = []
    seen_keys: set[str] = set()
    seen_codes: set[str] = set()
    seen_biz: set[str] = set()
    for index, entry in enumerate(games):
        if not isinstance(entry, dict):
            raise _registry_error(resolved, f"games[{index}] must be an object")
        key = entry.get("key")
        if not isinstance(key, str) or not key.isidentifier():
            raise _registry_error(
                resolved,
                f"games[{index}]: field 'key' must be a valid enum member name",
            )
        if key in seen_keys:
            raise _registry_error(resolved, f"duplicate game key {key!r}")
        seen_keys.add(key)
        fields = {
            field: _require_str(entry, field, key, resolved)
            for field in _REQUIRED_STR_FIELDS
            if field != "key"
        }
        urls = _require_urls(entry, key, resolved)
        regions = _require_regions(entry, key, resolved)
        if fields["code"] in seen_codes:
            raise _registry_error(resolved, f"duplicate game code {fields['code']!r}")
        if fields["game_biz"] in seen_biz:
            raise _registry_error(
                resolved, f"duplicate game_biz {fields['game_biz']!r}"
            )
        seen_codes.add(fields["code"])
        seen_biz.add(fields["game_biz"])
        page_type = entry.get("page_type", "")
        if not isinstance(page_type, str):
            raise _registry_error(
                resolved, f"game {key!r}: field 'page_type' must be a string"
            )
        entries.append(
            (
                key,
                GameInfo(
                    code=fields["code"],
                    name=fields["name"],
                    short_name=fields["short_name"],
                    game_id=fields["game_id"],
                    act_id=fields["act_id"],
                    game_biz=fields["game_biz"],
                    sign_game=fields["sign_game"],
                    checkin_info_url=urls["checkin_info"],
                    checkin_sign_url=urls["checkin_sign"],
                    redeem_url=urls["redeem"],
                    page_type=page_type,
                    sign_lang_in_query=_require_bool(
                        entry, "sign_lang_in_query", key, resolved
                    ),
                ),
                regions,
            )
        )
    return entries


def build_game_enum(
    entries: list[tuple[str, GameInfo, dict[str, str]]],
) -> type[Enum]:
    """Build an enum from loaded registry entries.

    Used by tests to load a fake registry (e.g. a fourth game) end to end
    without touching the shipped ``games.json``. The module-level ``Game``
    below is a static enum instead: mypy strict needs enum members it can
    see, so a fully dynamic enum cannot be used as a type annotation.
    Adding a game therefore costs one member line here plus one JSON
    entry — every other piece of metadata (identifiers, URLs, regions,
    sign variant) still comes from the data file.
    """
    return Enum("Game", {key: info for key, info, _ in entries})  # type: ignore[return-value]


# The registry is loaded once at import; enum members, `REGIONS` and the
# reverse lookups below are all derived from the same loaded entries, so
# games.json stays the only place game metadata is written by hand.
_REGISTRY = load_game_registry()
_BY_KEY: dict[str, tuple[GameInfo, dict[str, str]]] = {
    key: (info, regions) for key, info, regions in _REGISTRY
}


def _game_info(key: str) -> GameInfo:
    """GameInfo for an enum member, looked up in the loaded registry.

    A member with no registry entry fails at import with the game named,
    instead of silently carrying stale hardcoded metadata.
    """
    try:
        return _BY_KEY[key][0]
    except KeyError as exc:
        raise ValueError(
            f"Invalid games registry {DEFAULT_GAMES_FILE}: "
            f"enum member {key!r} has no entry in games.json"
        ) from exc


class Game(Enum):
    """Supported games — members are named here, all metadata comes from
    src/games.json (see load_game_registry)."""

    GENSHIN = _game_info("GENSHIN")
    STAR_RAIL = _game_info("STAR_RAIL")
    ZZZ = _game_info("ZZZ")


# Registry and enum must agree exactly: an entry with no member (or vice
# versa) fails here with the key named, instead of surfacing as a
# KeyError in REGIONS or a silently ignored game.
_EXTRA_KEYS = set(_BY_KEY) - {member.name for member in Game}
if _EXTRA_KEYS:
    raise ValueError(
        f"Invalid games registry {DEFAULT_GAMES_FILE}: entries with no "
        f"Game member (add a member line for each): {sorted(_EXTRA_KEYS)}"
    )


# Region codes per game, derived from the registry (single source).
REGIONS: dict[Game, dict[str, str]] = {
    Game[key]: regions for key, _, regions in _REGISTRY
}


# ==================== REVERSE LOOKUPS ====================
# Derive from the enum + REGIONS (single source) to map response API → model.
# Used for fetch_all_uids: 1 request getUserGameRolesByLtoken returns all
# roles with (game_biz, region_value), needing a reverse map to
# (Game, region_code).

# game_biz -> Game (e.g. "hkrpg_global" -> Game.STAR_RAIL)
GAME_BY_BIZ: dict[str, Game] = {game.value.game_biz: game for game in Game}

# (Game, region_value) -> region_code (e.g. (Game.ZZZ, "prod_gf_jp") -> "asia")
REGION_CODE_BY_VALUE: dict[tuple[Game, str], str] = {
    (game, region_value): region_code
    for game, regions in REGIONS.items()
    for region_code, region_value in regions.items()
}
