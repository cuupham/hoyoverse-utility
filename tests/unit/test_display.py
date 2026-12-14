"""Tests cho display.py - nhãn check-in và dòng kết quả cho summary"""

from typing import get_args

from src.config import CHECKIN_LABELS, STATUS_ERROR, VERDICT_FAILED, VERDICT_OK
from src.models.game import Game
from src.models.results import CheckinStatus
from src.utils.display import checkin_label, format_result_line


def _result(status, **extra):
    success = status in {"claimed", "already_claimed"}
    return {"success": success, "status": status, "message": "msg", **extra}


class TestCheckinLabel:
    def test_every_status_has_a_label(self):
        assert set(CHECKIN_LABELS) == set(get_args(CheckinStatus))

    def test_already_claimed(self):
        assert checkin_label(_result("already_claimed", day=14)) == "Đã điểm danh"

    def test_claimed_shows_day(self):
        assert checkin_label(_result("claimed", day=15)) == "Ngày 15"

    def test_no_character_is_independent_of_provider_message(self):
        result = _result("no_character", message="Translated provider text")
        assert checkin_label(result) == "Chưa tạo nhân vật"

    def test_failed_message_is_not_reclassified(self):
        result = _result("failed", message="Character service unavailable")
        assert checkin_label(result) == STATUS_ERROR

    def test_challenge_asks_for_verification(self):
        assert checkin_label(_result("challenge")) == "Cần xác minh"

    def test_markdown_labels_prefix_the_icon(self):
        assert checkin_label(_result("claimed", day=3), markdown=True) == "✅ Ngày 3"
        assert checkin_label(_result("failed"), markdown=True) == f"❌ {STATUS_ERROR}"

    def test_labels_are_self_explanatory(self):
        """Không dùng mã viết tắt: người đọc log không cần bảng chú thích."""
        for text, _ in CHECKIN_LABELS.values():
            assert text == STATUS_ERROR or len(text) > 5


class TestResult:
    RESULTS = {
        "ACC_1": {
            Game.GENSHIN: _result("claimed", day=1),
            Game.STAR_RAIL: _result("already_claimed"),
            Game.ZZZ: _result("no_character"),
        },
        "ACC_2": {
            Game.GENSHIN: _result("failed"),
            Game.STAR_RAIL: _result("challenge"),
            Game.ZZZ: _result("already_claimed"),
        },
    }

    def test_counts_and_ok_verdict(self):
        line = format_result_line(self.RESULTS, [], 3.14)
        assert line.startswith(f"KẾT QUẢ  {VERDICT_OK}")
        assert "3 điểm danh" in line
        assert "1 chưa tạo nhân vật" in line
        assert "0 lỗi" in line
        assert line.endswith("3.1s")

    def test_failed_verdict(self):
        line = format_result_line(self.RESULTS, ["ACC_2 · x", "ACC_2 · y"], 1)
        assert VERDICT_FAILED in line
        assert "2 lỗi" in line

    def test_empty_results(self):
        assert "0 điểm danh" in format_result_line({}, [], 0)
