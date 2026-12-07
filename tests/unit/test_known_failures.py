"""Tests for the known-failure skip list (src/utils/known_failures.py)."""

import json
from datetime import datetime, timedelta, timezone

from src.models.game import Game
from src.utils.known_failures import KnownFailuresStore

NOW = datetime(2026, 12, 7, 2, 45, tzinfo=timezone.utc)


def _store(tmp_path):
    return KnownFailuresStore(tmp_path / "state" / "known.json")


class TestLookup:
    def test_unknown_code_is_not_known(self, tmp_path):
        store = _store(tmp_path)
        assert store.lookup("ACC_2", Game.GENSHIN, "asia", "NEWCODE", NOW) is None

    def test_2017_is_keyed_by_account_game_region_and_code(self, tmp_path):
        store = _store(tmp_path)
        store.record("ACC_2", Game.GENSHIN, "asia", "CODE1", -2017, NOW)
        assert store.lookup("ACC_2", Game.GENSHIN, "asia", "CODE1", NOW) == -2017
        # Same code, different account/region must still be attempted.
        assert store.lookup("ACC_3", Game.GENSHIN, "asia", "CODE1", NOW) is None
        assert store.lookup("ACC_2", Game.GENSHIN, "euro", "CODE1", NOW) is None
        assert store.lookup("ACC_2", Game.GENSHIN, "asia", "CODE2", NOW) is None

    def test_2011_is_keyed_without_code(self, tmp_path):
        store = _store(tmp_path)
        store.record("ACC_2", Game.GENSHIN, "tw", "ANY", -2011, NOW)
        assert store.lookup("ACC_2", Game.GENSHIN, "tw", "OTHER", NOW) == -2011
        assert store.lookup("ACC_2", Game.GENSHIN, "asia", "OTHER", NOW) is None

    def test_expired_entry_is_not_known(self, tmp_path):
        store = _store(tmp_path)
        store.record("ACC_2", Game.GENSHIN, "tw", "ANY", -2011, NOW)
        assert (
            store.lookup("ACC_2", Game.GENSHIN, "tw", "ANY", NOW + timedelta(days=8))
            is None
        )
        # -2017 lives 30 days: still known after 8 days.
        store.record("ACC_2", Game.GENSHIN, "asia", "CODE1", -2017, NOW)
        assert (
            store.lookup(
                "ACC_2", Game.GENSHIN, "asia", "CODE1", NOW + timedelta(days=8)
            )
            == -2017
        )

    def test_other_retcodes_are_never_remembered(self, tmp_path):
        store = _store(tmp_path)
        assert store.record("ACC_2", Game.GENSHIN, "asia", "CODE1", -2016, NOW) is False
        assert store.record("ACC_2", Game.GENSHIN, "asia", "CODE1", -100, NOW) is False
        assert store.entries == {}


class TestPersistence:
    def test_round_trip_and_fail_open(self, tmp_path):
        store = _store(tmp_path)
        store.record("ACC_2", Game.GENSHIN, "asia", "CODE1", -2017, NOW)
        assert store.save() is True

        reloaded = _store(tmp_path)
        reloaded.load()
        assert reloaded.lookup("ACC_2", Game.GENSHIN, "asia", "CODE1", NOW) == -2017

        corrupt = _store(tmp_path)
        corrupt.path.write_text("not json", encoding="utf-8")
        corrupt.load()
        assert corrupt.entries == {}
        assert corrupt.lookup("ACC_2", Game.GENSHIN, "asia", "CODE1", NOW) is None

    def test_missing_file_loads_empty(self, tmp_path):
        store = _store(tmp_path)
        store.load()
        assert store.entries == {}

    def test_save_to_unwritable_location_returns_false(self, tmp_path):
        store = KnownFailuresStore(tmp_path / "nope" / "x" / "known.json")
        # Make the parent a file so mkdir fails.
        blocker = tmp_path / "nope"
        blocker.write_text("x", encoding="utf-8")
        assert store.save() is False


class TestRecordFromResultsAndPrune:
    def test_records_only_fresh_known_rejections(self, tmp_path):
        store = _store(tmp_path)
        results = {
            "ACC_2": {
                Game.GENSHIN: {
                    "asia": {
                        "USED": {
                            "success": False,
                            "message": "used",
                            "retcode": -2017,
                        },
                        "OK": {"success": True, "message": "ok"},
                        "EXPIRED": {
                            "success": False,
                            "message": "expired",
                            "retcode": -2016,
                        },
                    },
                    "tw": {
                        "LOW": {
                            "success": False,
                            "message": "rank",
                            "retcode": -2011,
                        }
                    },
                }
            }
        }
        assert store.record_from_results(results, NOW) == 2
        assert store.lookup("ACC_2", Game.GENSHIN, "asia", "USED", NOW) == -2017
        assert store.lookup("ACC_2", Game.GENSHIN, "tw", "LOW", NOW) == -2011

    def test_prune_expires_and_drops_absent_codes(self, tmp_path):
        store = _store(tmp_path)
        store.record("ACC_2", Game.GENSHIN, "asia", "GONE", -2017, NOW)
        store.record("ACC_2", Game.GENSHIN, "tw", "ANY", -2011, NOW)
        # Code GONE is absent from every fetch; -2011 has no code to check.
        assert store.prune({Game.GENSHIN: {"OTHER"}}, NOW) == 0
        assert store.prune({Game.GENSHIN: {"OTHER"}}, NOW) == 0
        assert store.prune({Game.GENSHIN: {"OTHER"}}, NOW) == 1
        assert "ACC_2|gs|asia|GONE|-2017" not in store.entries
        assert store.lookup("ACC_2", Game.GENSHIN, "tw", "ANY", NOW) == -2011
        # Present again resets the absent counter.
        store.record("ACC_2", Game.GENSHIN, "asia", "BACK", -2017, NOW)
        store.prune({Game.GENSHIN: {"BACK"}}, NOW)
        assert store.lookup("ACC_2", Game.GENSHIN, "asia", "BACK", NOW) == -2017
        # Expired entries are pruned regardless.
        assert store.prune({}, NOW + timedelta(days=31)) == 2

    def test_state_file_contains_no_secrets(self, tmp_path):
        store = _store(tmp_path)
        store.record("ACC_2", Game.GENSHIN, "asia", "CODE1", -2017, NOW)
        store.save()
        text = store.path.read_text(encoding="utf-8")
        assert "cookie" not in text.lower()
        assert json.loads(text)["version"] == 1
