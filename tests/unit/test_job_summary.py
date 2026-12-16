"""Tests cho job_summary.py - GitHub job summary"""

from src.config import VERDICT_FAILED
from src.job_summary import SUMMARY_PATH_ENV, build_summary, write_job_summary
from src.models.game import Game


def _result(status, **extra):
    success = status in {"claimed", "already_claimed"}
    return {"success": success, "status": status, "message": "msg", **extra}


RESULTS = {
    "ACC_1": {
        Game.GENSHIN: _result("claimed", day=4),
        Game.STAR_RAIL: _result("no_character"),
        Game.ZZZ: _result("failed"),
    }
}


class TestBuildSummary:
    def test_table_has_one_row_per_account_and_column_per_game(self):
        lines = build_summary(RESULTS, [], 1.0).splitlines()
        header = next(line for line in lines if line.startswith("| Account"))
        row = next(line for line in lines if line.startswith("| ACC_1"))
        for game in Game:
            assert game.value.name in header
        assert header.count("|") == row.count("|")
        assert "✅ Ngày 4" in row and "➖" in row and "❌" in row

    def test_servers_shown_on_second_line_in_registry_order(self):
        uids = {
            "ACC_1": {
                Game.GENSHIN: {"tw": "1", "asia": "2", "euro": "3"},
                Game.STAR_RAIL: {},
                Game.ZZZ: {"asia": "4"},
            }
        }
        summary = build_summary(RESULTS, [], 1.0, account_uids=uids)
        row = next(line for line in summary.splitlines() if line.startswith("| ACC_1"))
        assert "✅ Ngày 4<br><sub>asia · euro · tw</sub>" in row
        # No character on any server: no server line under the label.
        assert "➖ Chưa tạo nhân vật |" in row
        assert "❌ LỖI<br><sub>asia</sub>" in row

    def test_no_server_line_without_uid_data(self):
        summary = build_summary(RESULTS, [], 1.0)
        assert "<sub>" not in summary

    def test_failures_are_listed(self):
        summary = build_summary(RESULTS, ["ACC_1 · boom"], 1.0)
        assert "- `ACC_1 · boom`" in summary
        assert VERDICT_FAILED in summary.splitlines()[0]

    def test_provider_text_is_not_parsed_as_markdown(self):
        hostile = (
            "[x](https://evil.example) ![i](https://evil.example/p.png) <img src=x>"
        )
        summary = build_summary(RESULTS, [f"ACC_1 · {hostile}"], 1.0)
        line = next(item for item in summary.splitlines() if item.startswith("- "))
        # The whole failure is one code span, so nothing inside it is rendered.
        assert line == f"- `ACC_1 · {hostile}`"

    def test_backticks_in_failures_cannot_close_the_code_span(self):
        summary = build_summary(RESULTS, ["boom `` ``` [x](https://evil.example)"], 1.0)
        line = next(item for item in summary.splitlines() if item.startswith("- "))
        assert line.startswith("- ````") and line.endswith("````")

    def test_failure_starting_or_ending_with_backtick_is_padded(self):
        summary = build_summary(RESULTS, ["`edge`"], 1.0)
        assert "- `` `edge` ``" in summary

    def test_no_failure_section_when_clean(self):
        assert "\n- " not in build_summary(RESULTS, [], 1.0)

    def test_no_table_without_results(self):
        assert "| Account" not in build_summary({}, [], 1.0)

    def test_checkin_only_header_marks_mode_and_has_no_redeem_section(self):
        summary = build_summary(RESULTS, [], 1.0, mode="checkin-only")
        assert "checkin-only (không fetch code/redeem)" in summary.splitlines()[0]
        assert "| Account" in summary
        assert "### Redeem" not in summary

    def test_redeem_only_header_marks_mode(self):
        summary = build_summary({}, [], 1.0, mode="redeem-only")
        assert "redeem-only (không điểm danh)" in summary.splitlines()[0]

    def test_redeem_section_is_full_and_counts_skips(self):
        redeem = {
            "ACC_1": {
                Game.GENSHIN: {
                    "asia": {
                        "CODE1": {"success": True, "message": "ok"},
                        "USED": {
                            "success": False,
                            "message": "This Redemption Code is already in use",
                            "retcode": -2017,
                            "error_kind": "provider",
                            "skipped_known_failure": True,
                        },
                    }
                }
            }
        }
        summary = build_summary(RESULTS, [], 1.0, redeem)
        assert "### Redeem" in summary
        assert "This Redemption Code is already in use" in summary
        assert "1 lượt bỏ qua" in summary
        assert "| ACC_1 | Genshin Impact | asia | ***SED |" in summary
        assert "CODE1" not in summary and "USED" not in summary

    def test_redeem_cells_cannot_break_table(self):
        redeem = {
            "ACC_1": {
                Game.GENSHIN: {
                    "asia": {
                        "CODE1": {
                            "success": False,
                            "message": "a|b",
                            "retcode": -1,
                        }
                    }
                }
            }
        }
        summary = build_summary(RESULTS, [], 1.0, redeem)
        assert "CODE1" not in summary
        row = next(line for line in summary.splitlines() if "***DE1" in line)
        assert row.count("|") == 6

    def test_failure_echoing_code_is_redacted(self):
        redeem = {
            "ACC_1": {
                Game.GENSHIN: {
                    "asia": {
                        "SECRETCODE9": {
                            "success": False,
                            "message": "rejected SECRETCODE9",
                            "retcode": -1,
                        }
                    }
                }
            }
        }
        summary = build_summary(
            RESULTS,
            ["ACC_1 · asia · SECRETCODE9 · boom"],
            1.0,
            redeem,
        )
        assert "SECRETCODE9" not in summary
        assert "***DE9" in summary


class TestWriteJobSummary:
    def test_appends_to_summary_file(self, tmp_path, monkeypatch):
        path = tmp_path / "summary.md"
        path.write_text("previous\n", encoding="utf-8")
        monkeypatch.setenv(SUMMARY_PATH_ENV, str(path))

        write_job_summary(RESULTS, [], 1.0)

        text = path.read_text(encoding="utf-8")
        assert text.startswith("previous\n")
        assert "ACC_1" in text

    def test_noop_without_env(self, monkeypatch, tmp_path):
        monkeypatch.delenv(SUMMARY_PATH_ENV, raising=False)
        monkeypatch.chdir(tmp_path)

        write_job_summary(RESULTS, [], 1.0)

        assert list(tmp_path.iterdir()) == []

    def test_unwritable_path_does_not_raise(self, tmp_path, monkeypatch):
        monkeypatch.setenv(SUMMARY_PATH_ENV, str(tmp_path / "missing" / "summary.md"))

        write_job_summary(RESULTS, [], 1.0)


class TestBatchDeadlineLines:
    def test_batch_deadline_and_skips_shown_in_vn_time(self):
        # 1797177600 = 2026-12-13 23:00 Asia/Ho_Chi_Minh (SR 4.8 batch).
        summary = build_summary(
            RESULTS,
            [],
            1.0,
            mode="redeem-only",
            batch_offline_at={Game.STAR_RAIL: 1797177600},
            skipped_inactive={Game.STAR_RAIL: 2},
        )
        assert "Batch code Honkai: Star Rail: hết hạn 23:00 13/12/2026" in summary
        assert "bỏ qua 2 code OFF/hết hạn" in summary

    def test_no_batch_no_lines(self):
        summary = build_summary(RESULTS, [], 1.0)
        assert "Batch code" not in summary
