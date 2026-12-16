"""Tests for the per-run JSON result file (src/utils/result_file.py)."""

import json
from datetime import UTC, datetime

from src.models.game import Game
from src.utils.result_file import (
    build_run_result,
    result_filename,
    write_run_result,
)

STARTED = datetime(2026, 12, 6, 2, 45, tzinfo=UTC)
FINISHED = datetime(2026, 12, 6, 2, 46, 1, tzinfo=UTC)


def _data(**overrides):
    checkin = {
        "ACC_1": {
            Game.GENSHIN: {
                "success": True,
                "status": "claimed",
                "message": "ok",
                "day": 15,
                "retcode": 0,
            },
            Game.STAR_RAIL: {
                "success": False,
                "status": "no_character",
                "message": "none",
            },
        }
    }
    redeem = {
        "ACC_1": {
            Game.GENSHIN: {
                "asia": {
                    "CODE1": {"success": True, "message": "ok", "retcode": 0},
                    "USED": {
                        "success": False,
                        "message": "used",
                        "retcode": -2017,
                        "error_kind": "provider",
                    },
                    "SKIP": {
                        "success": False,
                        "message": "skipped",
                        "retcode": -2017,
                        "error_kind": "provider",
                        "skipped_known_failure": True,
                    },
                    "DONE": {
                        "success": False,
                        "message": "already redeemed",
                        "skipped_already_redeemed": True,
                    },
                    "LOST": {
                        "success": False,
                        "message": "net",
                        "error_kind": "network",
                        "outcome_unknown": True,
                    },
                }
            }
        }
    }
    data = build_run_result(
        run_id=123,
        trigger="schedule",
        commit="abc1234",
        trace_id="trace01",
        started_at=STARTED,
        finished_at=FINISHED,
        accounts=[{"name": "ACC_1", "valid": True, "email_mask": "a****@x.com"}],
        checkin_results=checkin,
        redeem_results=redeem,
        account_uids={"ACC_1": {Game.GENSHIN: {"asia": "800000001"}}},
        failures=["ACC_1 · Genshin Impact · asia · LOST · net"],
        exit_code=1,
    )
    data.update(overrides)
    return data


class TestBuildRunResult:
    def test_schema_and_summary_counts(self):
        data = _data()
        assert data["schema_version"] == 1
        assert data["run"]["run_id"] == 123
        assert data["run"]["started_at"] == "2026-12-06T02:45:00Z"
        assert data["run"]["duration_seconds"] == 61.0
        assert data["summary"] == {
            "checkin_ok": 1,
            "checkin_no_character": 1,
            "redeem_ok": 1,
            "redeem_failed": 2,  # USED (failed) + LOST (unknown)
            "redeem_skipped_known": 1,
            "redeem_skipped_redeemed": 1,
            "redeem_skipped_inactive": 0,
        }

    def test_checkin_entries_name_the_servers_covered(self):
        data = _data()
        by_game = {entry["game"]: entry for entry in data["checkin"]}
        assert by_game["gs"]["regions"] == ["asia"]
        assert by_game["sr"]["regions"] == []

    def test_redeem_statuses_and_uid(self):
        data = _data()
        statuses = [entry["status"] for entry in data["redeem"]]
        assert statuses == [
            "success",
            "failed",
            "skipped_known_failure",
            "skipped_already_redeemed",
            "unknown",
        ]
        assert data["redeem"][0]["uid"] == "***001"
        assert data["redeem"][0]["skipped_known_failure"] is False

    def test_no_full_uid_or_redeem_code_anywhere(self):
        data = _data()
        text = json.dumps(data)
        assert "800000001" not in text
        for code in ("CODE1", "USED", "SKIP", "DONE", "LOST"):
            assert code not in text
        assert all("code" not in entry for entry in data["redeem"])

    def test_no_secret_fields(self):
        data = _data()
        text = json.dumps(data)
        # Masked email is allowed by design; raw secrets are not.
        for forbidden in ("cookie", "token", "account_id_v2"):
            assert forbidden not in text.lower()
        assert data["accounts"][0]["email_mask"] == "a****@x.com"

    def test_accounts_are_whitelisted(self):
        data = _data()
        data["accounts"] = [
            {
                "name": "ACC_1",
                "valid": True,
                "email_mask": "a****@x.com",
                "cookie": "secret-cookie",
                "token": "secret-token",
            }
        ]
        # build_run_result already whitelists, but re-check through the
        # public shape: only name/valid/email_mask may reach the file.
        rebuilt = build_run_result(
            run_id=123,
            trigger="schedule",
            commit="abc1234",
            trace_id="trace01",
            started_at=STARTED,
            finished_at=FINISHED,
            accounts=data["accounts"],
            checkin_results={},
            redeem_results={},
            account_uids={},
            failures=[],
            exit_code=0,
        )
        assert rebuilt["accounts"] == [
            {"name": "ACC_1", "valid": True, "email_mask": "a****@x.com"}
        ]
        assert "secret-cookie" not in json.dumps(rebuilt)
        assert "secret-token" not in json.dumps(rebuilt)


class TestWriteRunResult:
    def test_writes_file_named_by_start_time(self, tmp_path):
        path = write_run_result(_data(), tmp_path)
        assert path is not None
        assert path.name == result_filename(STARTED, 123)
        assert json.loads(path.read_text(encoding="utf-8"))["run"]["run_id"] == 123

    def test_same_second_runs_do_not_overwrite_each_other(self, tmp_path):
        first = write_run_result(_data(), tmp_path)
        second_data = _data()
        second_data["run"]["run_id"] = 124
        second = write_run_result(second_data, tmp_path)
        assert first is not None and second is not None
        assert first.name != second.name
        assert json.loads(first.read_text(encoding="utf-8"))["run"]["run_id"] == 123
        assert json.loads(second.read_text(encoding="utf-8"))["run"]["run_id"] == 124

    def test_local_run_without_run_id_uses_trace_id(self, tmp_path):
        data = _data()
        data["run"]["run_id"] = None
        path = write_run_result(data, tmp_path)
        assert path is not None
        assert path.name == result_filename(STARTED, trace_id="trace01")

    def test_unwritable_directory_returns_none(self, tmp_path):
        blocker = tmp_path / "blocker"
        blocker.write_text("x", encoding="utf-8")
        assert write_run_result(_data(), blocker / "results") is None

    def test_filename_has_no_colons(self):
        assert ":" not in result_filename(STARTED)


def test_cdkey_batches_recorded_with_deadline():
    data = build_run_result(
        run_id=124,
        trigger="workflow_dispatch",
        commit="abc1234",
        trace_id="trace02",
        started_at=STARTED,
        finished_at=FINISHED,
        accounts=[{"name": "ACC_1", "valid": True, "email_mask": None}],
        checkin_results={},
        redeem_results={},
        account_uids={},
        failures=[],
        exit_code=0,
        mode="redeem-only",
        batch_offline_at={Game.STAR_RAIL: 1797177600, Game.GENSHIN: None},
        skipped_inactive={Game.STAR_RAIL: 1},
    )
    assert data["cdkey_batches"] == [
        {
            "game": "sr",
            "game_name": "Honkai: Star Rail",
            "offline_at": 1797177600,
            "offline_at_utc": "2026-12-13T16:00:00Z",
            "skipped_inactive": 1,
        }
    ]
    assert data["summary"]["redeem_skipped_inactive"] == 1


def test_cdkey_batches_empty_without_metadata():
    data = _data()
    assert data["cdkey_batches"] == []
    assert data["summary"]["redeem_skipped_inactive"] == 0
