"""Tests for the data-driven game registry (src/games.json)."""

import json
from pathlib import Path

import pytest

from src.models.game import (
    GAME_BY_BIZ,
    REGION_CODE_BY_VALUE,
    REGIONS,
    Game,
    build_game_enum,
    load_game_registry,
)

GAMES_FILE = Path(__file__).resolve().parents[2] / "src" / "games.json"


def _fake_registry(tmp_path, games):
    path = tmp_path / "games.json"
    path.write_text(json.dumps({"version": 1, "games": games}), encoding="utf-8")
    return path


def _game_entry(**overrides):
    entry = {
        "key": "HONKAI3",
        "code": "hi3",
        "name": "Honkai Impact 3rd",
        "short_name": "HI3",
        "game_id": "1",
        "act_id": "e202001010000001",
        "game_biz": "bh3_global",
        "sign_game": "bh3",
        "page_type": "",
        "sign_lang_in_query": False,
        "urls": {
            "checkin_info": "https://example.test/hi3/info",
            "checkin_sign": "https://example.test/hi3/sign",
            "redeem": "https://example.test/hi3/redeem",
        },
        "regions": {"asia": "prod_hi3_asia", "usa": "prod_hi3_usa"},
    }
    entry.update(overrides)
    return entry


class TestShippedRegistry:
    def test_shipped_games_match_the_old_hardcoded_metadata(self):
        assert [game.name for game in Game] == [
            "GENSHIN",
            "STAR_RAIL",
            "ZZZ",
        ]
        assert {game.value.code for game in Game} == {"gs", "sr", "zzz"}
        assert Game.GENSHIN.value.game_id == "2"
        assert Game.STAR_RAIL.value.game_biz == "hkrpg_global"
        assert Game.ZZZ.value.page_type == "46"

    def test_urls_live_on_game_info_not_in_config(self):
        from src.config import URLS

        assert "checkin_info" not in URLS
        assert "checkin_sign" not in URLS
        assert "redeem" not in URLS
        assert set(URLS) == {"check_cookie", "fetch_cdkeys", "fetch_uid"}
        assert (
            Game.GENSHIN.value.checkin_info_url
            == "https://sg-act-public-api.hoyolab.com/event/sol/info"
        )
        assert (
            Game.GENSHIN.value.checkin_sign_url
            == "https://sg-act-public-api.hoyolab.com/event/sol/sign"
        )
        assert (
            Game.GENSHIN.value.redeem_url
            == "https://public-operation-hk4e.hoyolab.com/common/apicdkey/api/webExchangeCdkeyHyl"
        )
        assert (
            Game.STAR_RAIL.value.redeem_url
            == "https://public-operation-hkrpg.hoyolab.com/common/apicdkey/api/webExchangeCdkeyHyl"
        )
        assert (
            Game.ZZZ.value.redeem_url
            == "https://public-operation-nap.hoyolab.com/common/apicdkey/api/webExchangeCdkeyHyl"
        )

    def test_reverse_lookups_are_derived_from_the_registry(self):
        assert GAME_BY_BIZ == {
            "hk4e_global": Game.GENSHIN,
            "hkrpg_global": Game.STAR_RAIL,
            "nap_global": Game.ZZZ,
        }
        assert REGIONS[Game.GENSHIN]["asia"] == "os_asia"
        assert REGIONS[Game.ZZZ]["tw"] == "prod_gf_sg"
        assert REGION_CODE_BY_VALUE[(Game.ZZZ, "prod_gf_jp")] == "asia"

    def test_shipped_file_loads_cleanly(self):
        entries = load_game_registry(GAMES_FILE)
        assert [key for key, _, _ in entries] == ["GENSHIN", "STAR_RAIL", "ZZZ"]


class TestLoadGameRegistry:
    def test_fake_game_is_accepted_without_code_changes(self, tmp_path):
        path = _fake_registry(tmp_path, [_game_entry()])
        entries = load_game_registry(path)
        assert len(entries) == 1
        key, info, regions = entries[0]
        assert key == "HONKAI3"
        assert info.code == "hi3"
        assert info.game_biz == "bh3_global"
        assert info.redeem_url == "https://example.test/hi3/redeem"
        assert regions == {"asia": "prod_hi3_asia", "usa": "prod_hi3_usa"}

        # The loaded entries build a working enum, like the module does.
        fake_game = build_game_enum(entries)
        assert fake_game.HONKAI3.value.code == "hi3"
        assert [game.name for game in fake_game] == ["HONKAI3"]

    def test_games_file_env_override_is_honoured(self, tmp_path, monkeypatch):
        path = _fake_registry(tmp_path, [_game_entry()])
        monkeypatch.setenv("GAMES_FILE", str(path))
        entries = load_game_registry()
        assert [key for key, _, _ in entries] == ["HONKAI3"]

    def test_defaults_apply_when_optional_fields_are_missing(self, tmp_path):
        entry = _game_entry()
        del entry["page_type"]
        del entry["sign_lang_in_query"]
        entries = load_game_registry(_fake_registry(tmp_path, [entry]))
        assert entries[0][1].page_type == ""
        assert entries[0][1].sign_lang_in_query is False

    @pytest.mark.parametrize(
        "mutation,expected",
        [
            (
                {
                    "urls": {
                        "checkin_info": "https://example.test/i",
                        "checkin_sign": "https://example.test/s",
                    }
                },
                "urls.'redeem'",
            ),
            ({"code": ""}, "field 'code'"),
            ({"game_biz": ""}, "field 'game_biz'"),
            ({"regions": {}}, "field 'regions'"),
            (
                {
                    "urls": {
                        "checkin_info": "http://example.test/i",
                        "checkin_sign": "https://example.test/s",
                        "redeem": "https://example.test/r",
                    }
                },
                "urls.'checkin_info'",
            ),
            ({"sign_lang_in_query": "yes"}, "field 'sign_lang_in_query'"),
        ],
    )
    def test_missing_or_bad_field_fails_loudly_with_game_and_field(
        self, tmp_path, mutation, expected
    ):
        path = _fake_registry(tmp_path, [_game_entry(**mutation)])
        with pytest.raises(ValueError, match="HONKAI3") as excinfo:
            load_game_registry(path)
        assert expected in str(excinfo.value)

    def test_duplicate_code_or_biz_fails(self, tmp_path):
        twin = _game_entry(key="HONKAI3B", code="hi3")
        with pytest.raises(ValueError, match="duplicate game code 'hi3'"):
            load_game_registry(_fake_registry(tmp_path, [_game_entry(), twin]))
        twin_biz = _game_entry(key="HONKAI3B", code="hi3b")
        with pytest.raises(ValueError, match="duplicate game_biz"):
            load_game_registry(_fake_registry(tmp_path, [_game_entry(), twin_biz]))

    def test_malformed_registry_fails_loudly(self, tmp_path):
        bad_json = tmp_path / "bad.json"
        bad_json.write_text("{not json", encoding="utf-8")
        with pytest.raises(ValueError, match="not valid JSON"):
            load_game_registry(bad_json)

        wrong_version = tmp_path / "v2.json"
        wrong_version.write_text(
            json.dumps({"version": 2, "games": [_game_entry()]}), encoding="utf-8"
        )
        with pytest.raises(ValueError, match="version must be 1"):
            load_game_registry(wrong_version)

        empty = tmp_path / "empty.json"
        empty.write_text(json.dumps({"version": 1, "games": []}), encoding="utf-8")
        with pytest.raises(ValueError, match="non-empty list"):
            load_game_registry(empty)

        with pytest.raises(ValueError, match="cannot be read"):
            load_game_registry(tmp_path / "does-not-exist.json")

    def test_more_malformed_shapes_fail_with_a_named_reason(self, tmp_path):
        def write(data, name="r.json"):
            path = tmp_path / name
            path.write_text(json.dumps(data), encoding="utf-8")
            return path

        with pytest.raises(ValueError, match="top level must be a JSON object"):
            load_game_registry(write(["not", "a", "dict"], "a.json"))
        with pytest.raises(ValueError, match="must be an object"):
            load_game_registry(write({"version": 1, "games": ["not-a-dict"]}, "b.json"))
        with pytest.raises(ValueError, match="field 'key'"):
            load_game_registry(
                write({"version": 1, "games": [_game_entry(key="not a key")]}, "c.json")
            )
        with pytest.raises(ValueError, match="duplicate game key"):
            load_game_registry(
                write({"version": 1, "games": [_game_entry(), _game_entry()]}, "d.json")
            )
        with pytest.raises(ValueError, match="field 'urls' is required"):
            load_game_registry(
                write({"version": 1, "games": [_game_entry(urls=None)]}, "e.json")
            )
        with pytest.raises(ValueError, match="regions must map"):
            load_game_registry(
                write(
                    {"version": 1, "games": [_game_entry(regions={"asia": ""})]},
                    "f.json",
                )
            )
        with pytest.raises(ValueError, match="field 'page_type'"):
            load_game_registry(
                write({"version": 1, "games": [_game_entry(page_type=46)]}, "g.json")
            )

    def test_enum_member_without_registry_entry_fails_at_import(self):
        from src.models.game import _game_info

        with pytest.raises(ValueError, match="has no entry in games.json"):
            _game_info("NOT_A_GAME")

    def test_registry_entry_without_enum_member_fails_at_import(self, tmp_path):
        """A registry with an extra game must fail loudly at import, not
        as a KeyError in REGIONS and not by silently ignoring the game."""
        import os
        import subprocess
        import sys

        shipped = json.loads(GAMES_FILE.read_text(encoding="utf-8"))
        shipped["games"].append(_game_entry())
        path = tmp_path / "games.json"
        path.write_text(json.dumps(shipped), encoding="utf-8")
        env = dict(os.environ, GAMES_FILE=str(path))
        result = subprocess.run(
            [sys.executable, "-c", "import src.models.game"],
            capture_output=True,
            text=True,
            env=env,
            cwd=Path(__file__).resolve().parents[2],
        )
        assert result.returncode != 0
        assert "entries with no Game member" in result.stderr
        assert "HONKAI3" in result.stderr
