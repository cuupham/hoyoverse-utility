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
        assert store.record_from_results(results, NOW) == 3
        assert store.lookup("ACC_2", Game.GENSHIN, "asia", "USED", NOW) == -2017
        assert store.lookup("ACC_2", Game.GENSHIN, "tw", "LOW", NOW) == -2011
        assert store.lookup_success("ACC_2", Game.GENSHIN, "asia", "OK", NOW) is True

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


class TestRememberedSuccesses:
    def test_success_is_keyed_by_account_game_region_and_code(self, tmp_path):
        store = _store(tmp_path)
        store.record_success("ACC_2", Game.STAR_RAIL, "asia", "CODE1", NOW)
        assert store.lookup_success("ACC_2", Game.STAR_RAIL, "asia", "CODE1", NOW)
        assert not store.lookup_success("ACC_3", Game.STAR_RAIL, "asia", "CODE1", NOW)
        assert not store.lookup_success("ACC_2", Game.STAR_RAIL, "euro", "CODE1", NOW)
        assert not store.lookup_success("ACC_2", Game.STAR_RAIL, "asia", "CODE2", NOW)
        # 30-day TTL, like -2017.
        assert not store.lookup_success(
            "ACC_2", Game.STAR_RAIL, "asia", "CODE1", NOW + timedelta(days=31)
        )

    def test_success_round_trip_and_old_state_file_still_loads(self, tmp_path):
        store = _store(tmp_path)
        store.record_success("ACC_2", Game.STAR_RAIL, "asia", "CODE1", NOW)
        store.record("ACC_2", Game.STAR_RAIL, "asia", "USED", -2017, NOW)
        assert store.save() is True

        reloaded = _store(tmp_path)
        reloaded.load()
        assert reloaded.lookup_success("ACC_2", Game.STAR_RAIL, "asia", "CODE1", NOW)
        assert reloaded.lookup("ACC_2", Game.STAR_RAIL, "asia", "USED", NOW) == -2017

        # A state file from before success tracking has no
        # success_entries key and must load unchanged.
        old = _store(tmp_path)
        old.path.parent.mkdir(parents=True, exist_ok=True)
        old.path.write_text(
            json.dumps({"version": 1, "entries": reloaded.entries}),
            encoding="utf-8",
        )
        old.load()
        assert old.success_entries == {}
        assert old.lookup("ACC_2", Game.STAR_RAIL, "asia", "USED", NOW) == -2017

    def test_success_prunes_after_absent_runs_and_expiry(self, tmp_path):
        store = _store(tmp_path)
        store.record_success("ACC_2", Game.STAR_RAIL, "asia", "GONE", NOW)
        assert store.prune({Game.STAR_RAIL: {"OTHER"}}, NOW) == 0
        assert store.prune({Game.STAR_RAIL: {"OTHER"}}, NOW) == 0
        assert store.prune({Game.STAR_RAIL: {"OTHER"}}, NOW) == 1
        assert store.success_entries == {}
        store.record_success("ACC_2", Game.STAR_RAIL, "asia", "OLD", NOW)
        assert store.prune({}, NOW + timedelta(days=31)) == 1


class TestMalformedEntries:
    """A hand-edited/corrupt state file must never crash a run: bad
    entries are ignored (fail-open), never treated as valid forever."""

    def _key(self, retcode=-2017):
        return f"ACC_2|gs|asia|CODE1|{retcode}"

    def test_entry_that_is_not_a_dict_is_ignored_and_pruned(self, tmp_path):
        store = _store(tmp_path)
        store.entries[self._key()] = "not-a-dict"
        assert store.lookup("ACC_2", Game.GENSHIN, "asia", "CODE1", NOW) is None
        assert store.lookup_entry("ACC_2", Game.GENSHIN, "asia", "CODE1", NOW) is None
        assert store.prune({Game.GENSHIN: {"CODE1"}}, NOW) == 1
        assert store.entries == {}

    def test_entry_missing_retcode_is_ignored(self, tmp_path):
        store = _store(tmp_path)
        store.entries[self._key()] = {"expires_at": "2027-01-06T02:45:00Z"}
        assert store.lookup("ACC_2", Game.GENSHIN, "asia", "CODE1", NOW) is None

    def test_entry_with_string_or_bool_retcode_is_ignored(self, tmp_path):
        store = _store(tmp_path)
        store.entries[self._key()] = {
            "retcode": "-2017",
            "expires_at": "2027-01-06T02:45:00Z",
        }
        assert store.lookup("ACC_2", Game.GENSHIN, "asia", "CODE1", NOW) is None
        store.entries[self._key()] = {
            "retcode": True,
            "expires_at": "2027-01-06T02:45:00Z",
        }
        assert store.lookup("ACC_2", Game.GENSHIN, "asia", "CODE1", NOW) is None

    def test_entry_with_mismatched_retcode_is_ignored(self, tmp_path):
        store = _store(tmp_path)
        store.entries[self._key()] = {
            "retcode": -2011,
            "expires_at": "2026-12-14T02:45:00Z",
        }
        assert store.lookup("ACC_2", Game.GENSHIN, "asia", "CODE1", NOW) is None

    def test_entry_missing_expires_at_is_treated_as_expired(self, tmp_path):
        store = _store(tmp_path)
        store.entries[self._key()] = {"retcode": -2017, "hits": 3}
        assert store.lookup("ACC_2", Game.GENSHIN, "asia", "CODE1", NOW) is None
        assert store.prune({Game.GENSHIN: {"CODE1"}}, NOW) == 1
        assert store.entries == {}

    def test_entry_with_unparseable_expires_at_is_treated_as_expired(self, tmp_path):
        store = _store(tmp_path)
        store.entries[self._key()] = {"retcode": -2017, "expires_at": "not-a-date"}
        assert store.lookup("ACC_2", Game.GENSHIN, "asia", "CODE1", NOW) is None
        assert store.prune({Game.GENSHIN: {"CODE1"}}, NOW) == 1

    def test_entry_with_non_numeric_hits_still_looks_up(self, tmp_path):
        store = _store(tmp_path)
        store.entries[self._key()] = {
            "retcode": -2017,
            "expires_at": "2027-01-06T02:45:00Z",
            "hits": "many",
        }
        assert store.lookup("ACC_2", Game.GENSHIN, "asia", "CODE1", NOW) == -2017
        assert store.entries[self._key()]["hits"] == 1

    def test_record_replaces_a_corrupt_entry(self, tmp_path):
        store = _store(tmp_path)
        store.entries[self._key()] = "junk"
        assert store.record("ACC_2", Game.GENSHIN, "asia", "CODE1", -2017, NOW) is True
        assert store.lookup("ACC_2", Game.GENSHIN, "asia", "CODE1", NOW) == -2017


class TestPruneNeedsRealFetchData:
    """Absence is only counted when the fetch actually returned code
    data for that game; a failed or empty fetch says nothing."""

    def test_missing_game_is_not_counted_absent(self, tmp_path):
        store = _store(tmp_path)
        store.record("ACC_2", Game.GENSHIN, "asia", "GONE", -2017, NOW)
        assert store.prune({}, NOW) == 0
        assert store.entries["ACC_2|gs|asia|GONE|-2017"]["absent_runs"] == 0
        # A fetch that failed for Genshin but returned data for another
        # game still says nothing about Genshin codes.
        assert store.prune({Game.STAR_RAIL: {"OTHER"}}, NOW) == 0
        assert store.entries["ACC_2|gs|asia|GONE|-2017"]["absent_runs"] == 0

    def test_empty_fetched_set_is_not_counted_absent(self, tmp_path):
        store = _store(tmp_path)
        store.record("ACC_2", Game.GENSHIN, "asia", "GONE", -2017, NOW)
        assert store.prune({Game.GENSHIN: set()}, NOW) == 0
        assert store.entries["ACC_2|gs|asia|GONE|-2017"]["absent_runs"] == 0
        # ...while a real non-empty fetch without the code does count.
        assert store.prune({Game.GENSHIN: {"OTHER"}}, NOW) == 0
        assert store.entries["ACC_2|gs|asia|GONE|-2017"]["absent_runs"] == 1


class TestStateFileContents:
    def test_state_file_contains_no_secrets(self, tmp_path):
        store = _store(tmp_path)
        store.record("ACC_2", Game.GENSHIN, "asia", "CODE1", -2017, NOW)
        store.save()
        text = store.path.read_text(encoding="utf-8")
        assert "cookie" not in text.lower()
        assert json.loads(text)["version"] == 1
