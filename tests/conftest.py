"""Pytest fixtures và mock data cho testing"""

from typing import Any
from unittest.mock import AsyncMock

import pytest

from src.models.account import Account
from src.models.game import Game

# ==================== MARKER EXCLUSION ====================
# Markers bị loại khỏi default test run (pytest không có -m flag)
# Muốn chạy riêng: pytest -m live
# Thêm/bớt marker ở đây khi cần
EXCLUDED_MARKERS = ["live"]


def pytest_configure(config):
    """Register custom markers"""
    for marker in EXCLUDED_MARKERS:
        config.addinivalue_line(
            "markers", f"{marker}: Excluded from default run. Chạy: pytest -m {marker}"
        )


def pytest_collection_modifyitems(config, items):
    """Tự động skip các tests có marker trong EXCLUDED_MARKERS khi không chỉ định -m"""
    if config.getoption("-m"):
        return  # User đã chỉ định -m, không can thiệp

    skip_expr = " or ".join(EXCLUDED_MARKERS)
    for item in items:
        if any(item.get_closest_marker(m) for m in EXCLUDED_MARKERS):
            item.add_marker(
                pytest.mark.skip(
                    reason=f"Excluded by default (markers: {skip_expr}). Chạy: pytest -m <marker>"
                )
            )


@pytest.fixture(autouse=True)
def isolate_ci_environment(monkeypatch):
    """Tests run on GitHub Actions too; they must not write to its job summary,
    and must not leak CI metadata (run id / event / SHA) into result files."""
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.delenv("GITHUB_RUN_ID", raising=False)
    monkeypatch.delenv("GITHUB_EVENT_NAME", raising=False)
    monkeypatch.delenv("GITHUB_SHA", raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)


@pytest.fixture(autouse=True)
def isolate_run_outputs(monkeypatch, tmp_path):
    """main() writes results/*.json and state/*.json; keep them in tmp
    so unit/integration runs never pollute the repo checkout."""
    monkeypatch.setenv("RESULTS_DIR", str(tmp_path / "results"))
    monkeypatch.setenv("KNOWN_FAILURES_FILE", str(tmp_path / "state" / "known.json"))


# ==================== MOCK HELPERS ====================
class MockAsyncCM:
    """Mock async context manager cho session.request() trong tests.

    Dùng thay vì duplicate class trong mỗi test file.
    """

    def __init__(self, return_value=None, side_effect=None):
        self.return_value = return_value
        self.side_effect = side_effect

    async def __aenter__(self):
        if self.side_effect:
            raise self.side_effect
        return self.return_value

    async def __aexit__(self, *args):
        pass


# ==================== MOCK ACCOUNTS ====================
@pytest.fixture
def mock_account() -> Account:
    """Tạo mock account cho testing"""
    cookie_str = "ltoken_v2=mock_ltoken_v2; ltuid_v2=123456789; cookie_token_v2=mock_cookie_token; account_id_v2=123456789; _MHYUUID=mock-mhyuuid-1234; _HYVUUID=mock-hyvuuid-5678"
    return Account.from_cookie_string("TEST_ACC", cookie_str)


@pytest.fixture
def mock_accounts() -> list[Account]:
    """Tạo list mock accounts"""
    return [
        Account.from_cookie_string(
            "ACC_1",
            "ltoken_v2=mock_ltoken_1; ltuid_v2=111111111; cookie_token_v2=mock_cookie_1; account_id_v2=111111111; _MHYUUID=mock-mhyuuid-1111; _HYVUUID=mock-hyvuuid-1111",
        ),
        Account.from_cookie_string(
            "ACC_2",
            "ltoken_v2=mock_ltoken_2; ltuid_v2=222222222; cookie_token_v2=mock_cookie_2; account_id_v2=222222222; _MHYUUID=mock-mhyuuid-2222; _HYVUUID=mock-hyvuuid-2222",
        ),
    ]


# ==================== MOCK CDKEYS ====================
@pytest.fixture
def mock_cdkeys_all_games() -> dict[Game, list[str]]:
    """Mock CDKeys cho tất cả games"""
    return {
        Game.GENSHIN: ["GENSHINGIFT2024", "WELKINCODE123", "PRIMOGEMS500"],
        Game.STAR_RAIL: ["HSRGIFT2024", "STELLARJADE100", "RAILPASS999"],
        Game.ZZZ: ["ZZZGIFT2024", "POLYCHROME200", "BANGBOO666"],
    }


@pytest.fixture
def mock_cdkeys_partial() -> dict[Game, list[str]]:
    """Mock CDKeys - chỉ có 1 số games"""
    return {
        Game.GENSHIN: ["GENSHINGIFT2024"],
        Game.STAR_RAIL: [],
        Game.ZZZ: ["ZZZGIFT2024", "POLYCHROME200"],
    }


@pytest.fixture
def mock_cdkeys_empty() -> dict[Game, list[str]]:
    """Mock CDKeys - không có codes nào"""
    return {
        Game.GENSHIN: [],
        Game.STAR_RAIL: [],
        Game.ZZZ: [],
    }


@pytest.fixture
def mock_cdkeys_invalid() -> dict[Game, list[str]]:
    """Mock CDKeys - có codes không hợp lệ"""
    return {
        Game.GENSHIN: ["EXPIREDCODE001", "INVALIDXXX123", "USEDCODE999"],
        Game.STAR_RAIL: ["ALREADYREDEEMED"],
        Game.ZZZ: [],
    }


# ==================== MOCK UIDS ====================
@pytest.fixture
def mock_uids_all_regions() -> dict[Game, dict[str, str]]:
    """Mock UIDs cho tất cả regions. Key = region code (asia, usa, euro, tw) như production."""
    return {
        Game.GENSHIN: {
            "asia": "800000001",
            "usa": "600000001",
            "euro": "700000001",
            "tw": "900000001",
        },
        Game.STAR_RAIL: {
            "asia": "1300000001",
            "usa": "1500000001",
            "euro": "1700000001",
            "tw": "1900000001",
        },
        Game.ZZZ: {
            "asia": "1000000001",
            "usa": "1100000001",
            "euro": "1200000001",
            "tw": "1300000001",
        },
    }


@pytest.fixture
def mock_uids_partial() -> dict[Game, dict[str, str]]:
    """Mock UIDs - chỉ có 1 số games/regions. Key = region code như production."""
    return {
        Game.GENSHIN: {"asia": "800000001"},
        Game.STAR_RAIL: {},
        Game.ZZZ: {"asia": "1000000001", "usa": "1100000001"},
    }


@pytest.fixture
def mock_uids_empty() -> dict[Game, dict[str, str]]:
    """Mock UIDs - không có UID nào"""
    return {
        Game.GENSHIN: {},
        Game.STAR_RAIL: {},
        Game.ZZZ: {},
    }


# ==================== MOCK API RESPONSES ====================
@pytest.fixture
def mock_check_cookie_success() -> dict[str, Any]:
    """Mock response - check cookie thành công"""
    return {
        "success": True,
        "data": {
            "retcode": 0,
            "message": "OK",
            "data": {"email_mask": "a****x1234@example.com"},
        },
    }


@pytest.fixture
def mock_check_cookie_invalid() -> dict[str, Any]:
    """Mock response - cookie hết hạn"""
    return {
        "success": True,
        "data": {"retcode": -100, "message": "Please login", "data": None},
    }


@pytest.fixture
def mock_checkin_info_not_signed() -> dict[str, Any]:
    """Mock response - chưa điểm danh"""
    return {
        "success": True,
        "data": {
            "retcode": 0,
            "message": "OK",
            "data": {"total_sign_day": 10, "is_sign": False, "today": "2026-01-18"},
        },
    }


@pytest.fixture
def mock_checkin_info_signed() -> dict[str, Any]:
    """Mock response - đã điểm danh"""
    return {
        "success": True,
        "data": {
            "retcode": 0,
            "message": "OK",
            "data": {"total_sign_day": 11, "is_sign": True, "today": "2026-01-18"},
        },
    }


@pytest.fixture
def mock_checkin_sign_success() -> dict[str, Any]:
    """Mock response - điểm danh POST thành công"""
    return {
        "success": True,
        "data": {"retcode": 0, "message": "OK", "data": {"code": "", "risk_code": 0}},
    }


@pytest.fixture
def mock_checkin_no_character() -> dict[str, Any]:
    """Mock response - không có nhân vật"""
    return {
        "success": True,
        "data": {
            "retcode": -10002,
            "message": "No in-game character detected",
            "data": None,
        },
    }


# Format: request_json returns {"success": True, "data": <api_response>}
@pytest.fixture
def mock_redeem_success() -> dict[str, Any]:
    """Mock response - redeem thành công"""
    return {
        "success": True,
        "data": {
            "retcode": 0,
            "message": "OK",
            "data": None,
        },
    }


@pytest.fixture
def mock_redeem_rejection_2017() -> dict[str, Any]:
    """Mock response - đã nhận rồi"""
    return {
        "success": True,
        "data": {
            "retcode": -2017,
            "message": "Redemption code has been used",
            "data": None,
        },
    }


@pytest.fixture
def mock_redeem_rejection_2001() -> dict[str, Any]:
    """Mock response - code không tồn tại (provider rejection -2001; no inferred global semantics)"""
    return {
        "success": True,
        "data": {
            "retcode": -2001,
            "message": "Redemption code does not exist",
            "data": None,
        },
    }


@pytest.fixture
def mock_redeem_rejection_2003() -> dict[str, Any]:
    """Mock response - code đã sử dụng (retcode -2003)"""
    return {
        "success": True,
        "data": {
            "retcode": -2003,
            "message": "Invalid redemption code",
            "data": None,
        },
    }


@pytest.fixture
def mock_redeem_rejection_2016() -> dict[str, Any]:
    """Mock response - code đã hết hạn (provider rejection -2016; no inferred global semantics)"""
    return {
        "success": True,
        "data": {
            "retcode": -2016,
            "message": "Redemption code has expired",
            "data": None,
        },
    }


@pytest.fixture
def mock_redeem_rejection_2011() -> dict[str, Any]:
    """Mock response - chưa đủ rank (Adventure Rank < 10, etc.)"""
    return {
        "success": True,
        "data": {
            "retcode": -2011,
            "message": "You do not meet the Adventure Rank requirements",
            "data": None,
        },
    }


# ==================== MOCK SESSION ====================
@pytest.fixture
def mock_session() -> AsyncMock:
    """Tạo mock aiohttp session"""
    session = AsyncMock()
    session.get = AsyncMock()
    session.post = AsyncMock()
    return session
