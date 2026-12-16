"""Tests cho main.py - tất cả functions và exit paths"""

import json
from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import pytest

import src.main as main_module
from src.config import SYSTEM_MESSAGES
from src.models.game import Game
from src.models.results import AccountValidationResult, ProviderResult, RedemptionData


@pytest.fixture
def valid_cookie():
    return "ltoken_v2=v; ltuid_v2=1; cookie_token_v2=c; account_id_v2=a; _MHYUUID=m; _HYVUUID=h"


class TestRunCheckin:
    async def test_returns_dict_by_account_name(self, mock_session, mock_accounts):
        mock_result = {game: {"success": True, "message": "OK"} for game in Game}
        with patch(
            "src.main.run_checkin_for_account",
            new_callable=AsyncMock,
            return_value=mock_result,
        ):
            result = await main_module.run_checkin(mock_session, mock_accounts)

        assert "ACC_1" in result
        assert "ACC_2" in result


class TestFetchRedemptionData:
    async def test_returns_cdkeys_and_uids(self, mock_session, mock_accounts):
        uids = {game: {"asia": "123"} for game in Game}
        with (
            patch(
                "src.main.fetch_cdkeys",
                new=AsyncMock(return_value=ProviderResult(["CODE1"])),
            ) as fetch,
            patch(
                "src.main.fetch_all_uids",
                new=AsyncMock(return_value=ProviderResult(uids)),
            ),
        ):
            result = await main_module.fetch_redemption_data(
                mock_session, mock_accounts
            )
        assert result.cdkeys == {game: ["CODE1"] for game in Game}
        assert set(result.account_uids) == {"ACC_1", "ACC_2"}
        assert result.errors == []
        assert fetch.await_count == 3

    async def test_fallback_is_per_game_and_preserves_partial_results(
        self, mock_session, mock_accounts
    ):
        calls = []

        async def fetch(session, account, game):
            calls.append((account.name, game))
            if account.name == "ACC_1" and game is not Game.GENSHIN:
                return ProviderResult([], error="timeout")
            return ProviderResult([game.value.code])

        with (
            patch("src.main.fetch_cdkeys", side_effect=fetch),
            patch(
                "src.main.fetch_all_uids",
                new=AsyncMock(return_value=ProviderResult({game: {} for game in Game})),
            ),
        ):
            result = await main_module.fetch_redemption_data(
                mock_session, mock_accounts
            )
        assert result.cdkeys == {game: [game.value.code] for game in Game}
        assert result.errors == []
        assert ("ACC_2", Game.GENSHIN) not in calls
        assert len(calls) == 5

    async def test_successful_empty_is_distinct_from_failed_fetch(
        self, mock_session, mock_accounts
    ):
        async def fetch(session, account, game):
            return (
                ProviderResult([])
                if game is Game.GENSHIN
                else ProviderResult([], error="timeout")
            )

        with (
            patch("src.main.fetch_cdkeys", side_effect=fetch),
            patch(
                "src.main.fetch_all_uids",
                new=AsyncMock(return_value=ProviderResult({}, error="Please log in")),
            ),
        ):
            result = await main_module.fetch_redemption_data(
                mock_session, mock_accounts
            )
        assert result.cdkeys == {Game.GENSHIN: []}
        assert result.account_uids == {}
        assert len(result.errors) == 4
        assert any("timeout" in error for error in result.errors)
        assert any("Please log in" in error for error in result.errors)

    async def test_returns_empty_when_all_accounts_empty(
        self, mock_session, mock_accounts
    ):
        with (
            patch(
                "src.main.fetch_cdkeys", new=AsyncMock(return_value=ProviderResult([]))
            ) as fetch,
            patch(
                "src.main.fetch_all_uids",
                new=AsyncMock(return_value=ProviderResult({game: {} for game in Game})),
            ),
        ):
            result = await main_module.fetch_redemption_data(
                mock_session, mock_accounts
            )
        assert result.cdkeys == {game: [] for game in Game}
        assert result.errors == []
        # The code list is shared: a successful empty fetch is the
        # answer, so exactly one request per game, no account fallback.
        assert fetch.await_count == 3

    async def test_empty_accounts(self, mock_session):
        result = await main_module.fetch_redemption_data(mock_session, [])
        assert result == RedemptionData({game: [] for game in Game}, {})


class TestRunRedeemForAll:
    async def test_filters_eligible_accounts(self, mock_session, mock_accounts):
        cdkeys = {Game.GENSHIN: ["CODE1"], Game.STAR_RAIL: [], Game.ZZZ: []}
        # ACC_1 có UID, ACC_2 không
        account_uids = {
            "ACC_1": {Game.GENSHIN: {"asia": "800"}, Game.STAR_RAIL: {}, Game.ZZZ: {}},
            "ACC_2": {Game.GENSHIN: {}, Game.STAR_RAIL: {}, Game.ZZZ: {}},
        }

        with patch(
            "src.main.run_redeem_for_account", new_callable=AsyncMock, return_value={}
        ) as mock_redeem:
            result = await main_module.run_redeem_for_all(
                mock_session, mock_accounts, cdkeys, account_uids
            )

        assert mock_redeem.call_count == 1  # chỉ ACC_1
        assert "ACC_1" in result

    async def test_no_eligible_returns_empty(self, mock_session, mock_accounts):
        cdkeys = {game: ["CODE1"] for game in Game}
        account_uids = {
            "ACC_1": {game: {} for game in Game},
            "ACC_2": {game: {} for game in Game},
        }

        result = await main_module.run_redeem_for_all(
            mock_session, mock_accounts, cdkeys, account_uids
        )
        assert result == {}


class TestMainExitPaths:
    async def test_fetch_error_fails_run_and_closes_session(
        self, mock_account, valid_cookie, tmp_path
    ):
        session = AsyncMock()
        session.__aenter__.return_value = session
        data = RedemptionData({}, {}, ["CDKeys / Genshin Impact: timeout"])
        with (
            patch("src.main.load_accounts", return_value={"ACC_1": valid_cookie}),
            patch("src.main.create_session", return_value=session),
            patch(
                "src.main.validate_accounts",
                new=AsyncMock(return_value=AccountValidationResult([mock_account])),
            ),
            patch("src.main.run_checkin", new=AsyncMock(return_value={})),
            patch("src.main.fetch_redemption_data", new=AsyncMock(return_value=data)),
            patch("src.main.run_redeem_for_all", new=AsyncMock()) as redeem,
            pytest.raises(SystemExit, match="1"),
        ):
            await main_module.main()
        redeem.assert_not_awaited()
        session.__aexit__.assert_awaited_once()
        # The fetch error lands in the JSON result file, not stdout.
        files = list((tmp_path / "results").glob("*.json"))
        assert len(files) == 1
        result = json.loads(files[0].read_text(encoding="utf-8"))
        assert result["run"]["exit_code"] == 1
        assert result["failures"] == ["CDKeys / Genshin Impact: timeout"]

    async def test_redeem_only_mode_skips_checkin(
        self, mock_account, valid_cookie, tmp_path
    ):
        session = AsyncMock()
        session.__aenter__.return_value = session
        data = RedemptionData({game: [] for game in Game}, {}, [])
        with (
            patch("src.main.load_accounts", return_value={"ACC_1": valid_cookie}),
            patch("src.main.create_session", return_value=session),
            patch(
                "src.main.validate_accounts",
                new=AsyncMock(return_value=AccountValidationResult([mock_account])),
            ) as validate,
            patch("src.main.run_checkin", new=AsyncMock(return_value={})) as checkin,
            patch(
                "src.main.fetch_redemption_data", new=AsyncMock(return_value=data)
            ) as fetch,
        ):
            await main_module.main(
                main_module.parse_cli_args(["--mode", "redeem-only"])
            )
        validate.assert_awaited_once()
        fetch.assert_awaited_once()
        checkin.assert_not_awaited()
        files = list((tmp_path / "results").glob("*.json"))
        assert len(files) == 1
        result = json.loads(files[0].read_text(encoding="utf-8"))
        assert result["run"]["mode"] == "redeem-only"
        assert result["run"]["exit_code"] == 0
        assert result["checkin"] == []

    async def test_checkin_only_mode_skips_code_fetch_and_redeem(
        self, mock_account, valid_cookie, tmp_path
    ):
        """checkin-only: validate + check-in — no code fetch, no redeem,
        redeem-outcome state untouched. Roles are read display-only so
        the result can name the servers each check-in covers."""
        session = AsyncMock()
        session.__aenter__.return_value = session
        checkin_results = {
            "TEST_ACC": {
                game: {
                    "success": True,
                    "status": "claimed",
                    "message": "OK",
                    "day": 1,
                }
                for game in Game
            }
        }
        with (
            patch("src.main.load_accounts", return_value={"ACC_1": valid_cookie}),
            patch("src.main.create_session", return_value=session),
            patch(
                "src.main.validate_accounts",
                new=AsyncMock(return_value=AccountValidationResult([mock_account])),
            ) as validate,
            patch(
                "src.main.run_checkin", new=AsyncMock(return_value=checkin_results)
            ) as checkin,
            patch("src.main.fetch_redemption_data", new=AsyncMock()) as fetch_data,
            patch("src.main.fetch_cdkeys", new=AsyncMock()) as fetch_codes,
            patch(
                "src.main.fetch_all_uids",
                new=AsyncMock(
                    return_value=ProviderResult(
                        {
                            Game.GENSHIN: {"asia": "1"},
                            Game.STAR_RAIL: {"tw": "2", "asia": "3", "euro": "4"},
                            Game.ZZZ: {},
                        }
                    )
                ),
            ) as fetch_uids,
            patch("src.main.run_redeem_for_all", new=AsyncMock()) as redeem_all,
            patch("src.main.run_redeem_for_account", new=AsyncMock()) as redeem_one,
            patch("src.main.KnownFailuresStore") as store,
        ):
            await main_module.main(
                main_module.parse_cli_args(["--mode", "checkin-only"])
            )
        validate.assert_awaited_once()
        checkin.assert_awaited_once()
        fetch_data.assert_not_awaited()
        fetch_codes.assert_not_awaited()
        fetch_uids.assert_awaited_once()
        redeem_all.assert_not_awaited()
        redeem_one.assert_not_awaited()
        store.assert_not_called()
        files = list((tmp_path / "results").glob("*.json"))
        assert len(files) == 1
        result = json.loads(files[0].read_text(encoding="utf-8"))
        assert result["run"]["mode"] == "checkin-only"
        assert result["run"]["exit_code"] == 0
        assert len(result["checkin"]) == len(Game)
        regions = {entry["game"]: entry["regions"] for entry in result["checkin"]}
        assert regions == {
            "gs": ["asia"],
            "sr": ["asia", "euro", "tw"],
            "zzz": [],
        }
        assert result["redeem"] == []
        assert result["summary"]["checkin_ok"] == len(Game)
        assert result["summary"]["redeem_ok"] == 0
        assert result["summary"]["redeem_failed"] == 0
        assert result["failures"] == []

    async def test_checkin_only_failure_exits_one_without_fetch_or_redeem(
        self, mock_account, valid_cookie, tmp_path
    ):
        session = AsyncMock()
        session.__aenter__.return_value = session
        checkin_results = {
            "ACC_1": {
                game: {
                    "success": False,
                    "status": "failed",
                    "message": "boom",
                    "retcode": -1,
                }
                for game in Game
            }
        }
        with (
            patch("src.main.load_accounts", return_value={"ACC_1": valid_cookie}),
            patch("src.main.create_session", return_value=session),
            patch(
                "src.main.validate_accounts",
                new=AsyncMock(return_value=AccountValidationResult([mock_account])),
            ),
            patch(
                "src.main.run_checkin", new=AsyncMock(return_value=checkin_results)
            ) as checkin,
            patch("src.main.fetch_redemption_data", new=AsyncMock()) as fetch_data,
            patch(
                "src.main.fetch_all_uids",
                new=AsyncMock(
                    return_value=ProviderResult(
                        {game: {} for game in Game}, error="timeout"
                    )
                ),
            ),
            patch("src.main.run_redeem_for_all", new=AsyncMock()) as redeem_all,
            pytest.raises(SystemExit, match="1"),
        ):
            await main_module.main(
                main_module.parse_cli_args(["--mode", "checkin-only"])
            )
        checkin.assert_awaited_once()
        fetch_data.assert_not_awaited()
        redeem_all.assert_not_awaited()
        files = list((tmp_path / "results").glob("*.json"))
        assert len(files) == 1
        result = json.loads(files[0].read_text(encoding="utf-8"))
        assert result["run"]["mode"] == "checkin-only"
        assert result["run"]["exit_code"] == 1
        assert result["redeem"] == []
        assert len(result["failures"]) == len(Game)

    async def test_no_env_accounts_exits(self, tmp_path):
        with (
            patch("src.main.load_accounts", return_value={}),
            patch("src.main.log_error"),
            pytest.raises(SystemExit, match="1"),
        ):
            await main_module.main()

        # Even this earliest exit writes a result file (exit 1, empty).
        files = list((tmp_path / "results").glob("*.json"))
        assert len(files) == 1
        data = json.loads(files[0].read_text(encoding="utf-8"))
        assert data["run"]["exit_code"] == 1
        assert data["accounts"] == []
        assert data["checkin"] == []
        assert data["redeem"] == []
        assert data["failures"] == [SYSTEM_MESSAGES["VALIDATION_NONE_FOUND"]]

    async def test_invalid_account_source_exits_with_clear_error(self, tmp_path):
        """A bad ACCOUNTS_SOURCE is a clear error, not a bare traceback —
        and it still writes a result file."""
        with (
            patch(
                "src.main.load_accounts",
                side_effect=ValueError(
                    "Unknown account source: 'bogus' (expected env|dotenv[:path])"
                ),
            ),
            patch("src.main.log_error") as mock_error,
            pytest.raises(SystemExit, match="1"),
        ):
            await main_module.main()

        mock_error.assert_called_once()
        assert "không hợp lệ" in mock_error.call_args.args[1].lower()
        files = list((tmp_path / "results").glob("*.json"))
        assert len(files) == 1
        data = json.loads(files[0].read_text(encoding="utf-8"))
        assert data["run"]["exit_code"] == 1
        assert data["failures"] == [mock_error.call_args.args[1]]

    async def test_all_cookies_invalid_exits(self, valid_cookie, tmp_path):
        with (
            patch("src.main.load_accounts", return_value={"ACC_1": "bad_cookie"}),
            patch("src.main.log_error"),
            pytest.raises(SystemExit, match="1"),
        ):
            await main_module.main()

        files = list((tmp_path / "results").glob("*.json"))
        assert len(files) == 1
        data = json.loads(files[0].read_text(encoding="utf-8"))
        assert data["run"]["exit_code"] == 1
        assert data["accounts"] == []
        assert any("ACC_1" in failure for failure in data["failures"])

    async def test_all_validation_failed_exits(self, valid_cookie, tmp_path):
        mock_session = AsyncMock()
        mock_session.__aenter__.return_value = mock_session

        with (
            patch("src.main.load_accounts", return_value={"ACC_1": valid_cookie}),
            patch("src.main.log_error"),
            patch("src.main.create_session", return_value=mock_session),
            patch(
                "src.main.validate_accounts",
                new_callable=AsyncMock,
                return_value=AccountValidationResult([]),
            ),
            pytest.raises(SystemExit, match="1"),
        ):
            await main_module.main()

        files = list((tmp_path / "results").glob("*.json"))
        assert len(files) == 1
        data = json.loads(files[0].read_text(encoding="utf-8"))
        assert data["run"]["exit_code"] == 1
        assert data["accounts"] == [
            {"name": "ACC_1", "valid": False, "email_mask": None}
        ]

    async def test_prune_skipped_when_fetch_returns_no_data(
        self, mock_account, valid_cookie, tmp_path
    ):
        """An all-failed fetch must not count known-failure codes as
        'absent': the pre-seeded entry survives the run untouched."""
        import json as json_module

        from src.utils.known_failures import KnownFailuresStore

        store = KnownFailuresStore(tmp_path / "state" / "known.json")
        store.record(
            "ACC_1",
            Game.GENSHIN,
            "asia",
            "USED",
            -2017,
            datetime(2026, 12, 7, tzinfo=UTC),
        )
        assert store.save() is True

        mock_session = AsyncMock()
        mock_session.__aenter__.return_value = mock_session
        with (
            patch("src.main.load_accounts", return_value={"ACC_1": valid_cookie}),
            patch("src.main.create_session", return_value=mock_session),
            patch(
                "src.main.validate_accounts",
                new_callable=AsyncMock,
                return_value=AccountValidationResult([mock_account]),
            ),
            patch("src.main.run_checkin", new_callable=AsyncMock, return_value={}),
            patch(
                "src.main.fetch_redemption_data",
                new_callable=AsyncMock,
                return_value=RedemptionData(
                    {}, {}, ["CDKeys / Genshin Impact: timeout"]
                ),
            ),
            pytest.raises(SystemExit, match="1"),
        ):
            await main_module.main()

        state = json_module.loads(store.path.read_text(encoding="utf-8"))
        entry = state["entries"]["ACC_1|gs|asia|USED|-2017"]
        assert entry["absent_runs"] == 0

    async def test_full_flow_no_codes(self, mock_account, valid_cookie):
        """Full flow khi không có codes → skip redeem"""
        mock_session = AsyncMock()
        mock_session.__aenter__.return_value = mock_session
        empty_cdkeys = {game: [] for game in Game}

        with (
            patch("src.main.load_accounts", return_value={"ACC_1": valid_cookie}),
            patch("src.main.create_session", return_value=mock_session),
            patch(
                "src.main.validate_accounts",
                new_callable=AsyncMock,
                return_value=AccountValidationResult([mock_account]),
            ),
            patch("src.main.run_checkin", new_callable=AsyncMock, return_value={}),
            patch(
                "src.main.fetch_redemption_data",
                new_callable=AsyncMock,
                return_value=RedemptionData(empty_cdkeys, {}),
            ),
            patch("src.main.run_redeem_for_all", new_callable=AsyncMock) as mock_redeem,
        ):
            await main_module.main()
            mock_redeem.assert_not_called()

    async def test_full_flow_with_codes_and_redeem_results(
        self, mock_account, valid_cookie, tmp_path
    ):
        """Full flow có codes + redeem kết quả → redeem chạy, JSON ghi lại."""
        mock_session = AsyncMock()
        mock_session.__aenter__.return_value = mock_session
        cdkeys = {Game.GENSHIN: ["CODE1"], Game.STAR_RAIL: [], Game.ZZZ: []}
        uids = {
            "ACC_1": {Game.GENSHIN: {"asia": "800"}, Game.STAR_RAIL: {}, Game.ZZZ: {}}
        }
        redeem_results = {
            "ACC_1": {Game.GENSHIN: {"asia": {"CODE1": {"success": True}}}}
        }

        with (
            patch("src.main.load_accounts", return_value={"ACC_1": valid_cookie}),
            patch("src.main.create_session", return_value=mock_session),
            patch(
                "src.main.validate_accounts",
                new_callable=AsyncMock,
                return_value=AccountValidationResult([mock_account]),
            ),
            patch(
                "src.main.run_checkin", new_callable=AsyncMock, return_value={}
            ) as mock_checkin,
            patch(
                "src.main.fetch_redemption_data",
                new_callable=AsyncMock,
                return_value=RedemptionData(cdkeys, uids),
            ) as mock_fetch,
            patch(
                "src.main.run_redeem_for_all",
                new_callable=AsyncMock,
                return_value=redeem_results,
            ) as mock_redeem,
        ):
            await main_module.main()
            # full (default) keeps its behavior: check-in + fetch + redeem.
            mock_checkin.assert_awaited_once()
            mock_fetch.assert_awaited_once()
            mock_redeem.assert_awaited_once()

        files = list((tmp_path / "results").glob("*.json"))
        assert len(files) == 1
        data = json.loads(files[0].read_text(encoding="utf-8"))
        assert data["run"]["exit_code"] == 0
        assert len(data["redeem"]) == 1
        assert "code" not in data["redeem"][0]
        assert data["redeem"][0]["success"] is True

    async def test_codes_without_matching_uids_is_not_a_failure(
        self, mock_account, valid_cookie, tmp_path
    ):
        mock_session = AsyncMock()
        mock_session.__aenter__.return_value = mock_session
        cdkeys = {Game.GENSHIN: ["CODE1"], Game.STAR_RAIL: [], Game.ZZZ: []}
        uids = {"ACC_1": {game: {} for game in Game}}

        with (
            patch("src.main.load_accounts", return_value={"ACC_1": valid_cookie}),
            patch("src.main.create_session", return_value=mock_session),
            patch(
                "src.main.validate_accounts",
                new_callable=AsyncMock,
                return_value=AccountValidationResult([mock_account]),
            ),
            patch("src.main.run_checkin", new_callable=AsyncMock, return_value={}),
            patch(
                "src.main.fetch_redemption_data",
                new_callable=AsyncMock,
                return_value=RedemptionData(cdkeys, uids),
            ),
            patch(
                "src.main.run_redeem_for_all", new_callable=AsyncMock, return_value={}
            ),
            patch("src.main.log_error") as mock_error,
        ):
            await main_module.main()
        mock_error.assert_not_called()
        # No eligible code/game/UID combination: not a failure — the
        # run exits 0 and the JSON result records no redeem attempts.
        files = list((tmp_path / "results").glob("*.json"))
        assert len(files) == 1
        data = json.loads(files[0].read_text(encoding="utf-8"))
        assert data["run"]["exit_code"] == 0
        assert data["redeem"] == []
        assert data["failures"] == []

    async def test_only_known_redeem_rejection_exits_zero_and_writes_result(
        self, mock_accounts, valid_cookie, tmp_path
    ):
        """Run with only -2017 redeem rejections: exit 0, JSON written."""
        import json

        from src.models.account import Account

        mock_account = Account.from_cookie_string("ACC_1", valid_cookie)
        mock_session = AsyncMock()
        mock_session.__aenter__.return_value = mock_session
        cdkeys = {Game.GENSHIN: ["CODE1"], Game.STAR_RAIL: [], Game.ZZZ: []}
        uids = {
            "ACC_1": {Game.GENSHIN: {"asia": "800"}, Game.STAR_RAIL: {}, Game.ZZZ: {}}
        }
        redeem_results = {
            "ACC_1": {
                Game.GENSHIN: {
                    "asia": {
                        "CODE1": {
                            "success": False,
                            "message": "used",
                            "retcode": -2017,
                            "error_kind": "provider",
                        }
                    }
                }
            }
        }

        with (
            patch("src.main.load_accounts", return_value={"ACC_1": valid_cookie}),
            patch("src.main.create_session", return_value=mock_session),
            patch(
                "src.main.validate_accounts",
                new_callable=AsyncMock,
                return_value=AccountValidationResult(
                    [mock_account], [], {"ACC_1": "a****@example.com"}
                ),
            ),
            patch("src.main.run_checkin", new_callable=AsyncMock, return_value={}),
            patch(
                "src.main.fetch_redemption_data",
                new_callable=AsyncMock,
                return_value=RedemptionData(cdkeys, uids),
            ),
            patch(
                "src.main.run_redeem_for_all",
                new_callable=AsyncMock,
                return_value=redeem_results,
            ),
        ):
            await main_module.main()

        files = list((tmp_path / "results").glob("*.json"))
        assert len(files) == 1
        data = json.loads(files[0].read_text(encoding="utf-8"))
        assert data["schema_version"] == 1
        assert data["run"]["exit_code"] == 0
        assert data["run"]["trigger"] == "local"
        assert data["accounts"] == [
            {"name": "ACC_1", "valid": True, "email_mask": "a****@example.com"}
        ]
        assert data["summary"]["redeem_failed"] == 1  # failed attempt, but
        # a known -2017 rejection is not a run failure: exit stays 0
        assert data["redeem"][0]["retcode"] == -2017
        assert data["failures"] == []

    def test_parse_cli_args_accounts_from(self):
        args = main_module.parse_cli_args(["--accounts-from", "dotenv:.env"])
        assert args.accounts_from == "dotenv:.env"
        assert main_module.parse_cli_args([]).accounts_from is None

    def test_parse_cli_args_mode_defaults_to_full(self):
        assert main_module.parse_cli_args([]).mode == "full"
        assert main_module.parse_cli_args(["--mode", "redeem-only"]).mode == (
            "redeem-only"
        )
        assert main_module.parse_cli_args(["--mode", "checkin-only"]).mode == (
            "checkin-only"
        )


class TestFetchRedemptionDataEmpty:
    async def test_empty_accounts_returns_empty(self, mock_session):
        """Empty accounts produce empty redemption data without fetch errors."""
        from src.main import fetch_redemption_data

        result = await fetch_redemption_data(mock_session, [])
        assert all(codes == [] for codes in result.cdkeys.values())
        assert result.account_uids == {}
        assert result.errors == []


def _checkin(status, **extra):
    return {
        "success": status in {"claimed", "already_claimed"},
        "status": status,
        "message": "msg",
        **extra,
    }


class TestFailureCollection:
    def test_checkin_failures_skip_missing_character(self):
        results = {
            "ACC_1": {
                Game.GENSHIN: _checkin("no_character"),
                Game.STAR_RAIL: _checkin("already_claimed"),
                Game.ZZZ: _checkin("failed", message="boom", retcode=-1),
            }
        }
        assert main_module._checkin_failures(results) == [
            "ACC_1 · Zenless Zone Zero · [-1] boom"
        ]

    def test_redeem_failures_include_provider_rejections(self):
        results = {
            "ACC_1": {
                Game.GENSHIN: {
                    "asia": {
                        "USED": {
                            "success": False,
                            "message": "used",
                            "error_kind": "provider",
                        },
                        "OK": {"success": True, "message": "ok"},
                        "LOST": {
                            "success": False,
                            "message": "net",
                            "error_kind": "network",
                        },
                    }
                }
            }
        }
        assert main_module._redeem_failures(results) == [
            "ACC_1 · Genshin Impact · asia · ***SED · used",
            "ACC_1 · Genshin Impact · asia · ***OST · net",
        ]

    def test_known_redeem_rejections_do_not_fail_run(self):
        """-2017 (already used) and -2011 (rank) are definite provider
        answers, not run failures; other rejections still fail."""
        results = {
            "ACC_1": {
                Game.GENSHIN: {
                    "asia": {
                        "USED": {
                            "success": False,
                            "message": "used",
                            "retcode": -2017,
                            "error_kind": "provider",
                        },
                        "EXPIRED": {
                            "success": False,
                            "message": "expired",
                            "retcode": -2016,
                            "error_kind": "provider",
                        },
                    },
                    "tw": {
                        "LOW": {
                            "success": False,
                            "message": "rank",
                            "retcode": -2011,
                            "error_kind": "provider",
                        },
                        "DEAD": {
                            "success": False,
                            "message": "login",
                            "retcode": -100,
                            "error_kind": "provider",
                        },
                    },
                }
            }
        }
        assert main_module._redeem_failures(results) == [
            "ACC_1 · Genshin Impact · asia · ***RED · [-2016] expired",
            "ACC_1 · Genshin Impact · tw · ***EAD · [-100] login",
        ]

    def test_skipped_known_failures_do_not_fail_run(self):
        results = {
            "ACC_1": {
                Game.GENSHIN: {
                    "asia": {
                        "USED": {
                            "success": False,
                            "message": "skipped",
                            "retcode": -2017,
                            "error_kind": "provider",
                            "skipped_known_failure": True,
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
        assert main_module._redeem_failures(results) == [
            "ACC_1 · Genshin Impact · asia · ***OST · net"
        ]


class TestValidateAccountsOutput:
    async def test_lists_each_account_and_reports_errors_once(
        self, mock_session, mock_accounts
    ):
        checks = [
            {"valid": True, "email_mask": "v****@example.com", "error": None},
            {"valid": False, "email_mask": None, "error": "expired"},
        ]
        # No ACCOUNTS section is printed anymore (job summary covers it);
        # masked emails stay only in the JSON result file.
        with patch("src.main.check_cookie", side_effect=checks):
            result = await main_module.validate_accounts(mock_session, mock_accounts)

        assert result.errors == ["ACC_2 · expired"]

    async def test_transient_check_failure_keeps_account_but_reports_error(
        self, mock_session, mock_accounts
    ):
        checks = [
            {"valid": True, "email_mask": "v****@example.com", "error": None},
            {
                "valid": False,
                "status": "check_failed",
                "email_mask": None,
                "error": "timeout",
            },
        ]
        with patch("src.main.check_cookie", side_effect=checks):
            result = await main_module.validate_accounts(mock_session, mock_accounts)

        assert [acc.name for acc in result.valid_accounts] == ["ACC_1", "ACC_2"]
        assert result.errors == ["ACC_2 · timeout"]

    async def test_invalid_credentials_are_still_excluded(
        self, mock_session, mock_accounts
    ):
        checks = [
            {"valid": True, "email_mask": "v****@example.com", "error": None},
            {
                "valid": False,
                "status": "invalid_credentials",
                "email_mask": None,
                "error": "login required",
            },
        ]
        with (patch("src.main.check_cookie", side_effect=checks),):
            result = await main_module.validate_accounts(mock_session, mock_accounts)

        assert [acc.name for acc in result.valid_accounts] == ["ACC_1"]

    async def test_expired_cookie_error_names_account_and_rotation(
        self, mock_session, mock_accounts
    ):
        """-100: the error says the cookie expired and, when metadata is
        known, whose account it is and when it was last rotated."""
        checks = [
            {"valid": True, "email_mask": "v****@example.com", "error": None},
            {
                "valid": False,
                "status": "invalid_credentials",
                "email_mask": None,
                "error": "cookie hết hạn, cần lấy lại",
            },
        ]
        metadata = {"ACC_2": {"display_name": "Phụ", "last_rotated": "2026-11-20"}}
        with (patch("src.main.check_cookie", side_effect=checks),):
            result = await main_module.validate_accounts(
                mock_session, mock_accounts, metadata
            )

        assert [acc.name for acc in result.valid_accounts] == ["ACC_1"]
        assert result.errors == [
            "ACC_2 · cookie hết hạn, cần lấy lại (Phụ · đổi cookie lần cuối 2026-11-20)"
        ]


class TestMainReporting:
    async def test_failed_run_reports_result_and_writes_summary(
        self, mock_account, valid_cookie, tmp_path
    ):
        session = AsyncMock()
        session.__aenter__.return_value = session
        results = {
            "ACC_1": {
                game: _checkin("failed", message="boom", retcode=-1) for game in Game
            }
        }

        with (
            patch("src.main.load_accounts", return_value={"ACC_1": valid_cookie}),
            patch("src.main.create_session", return_value=session),
            patch(
                "src.main.validate_accounts",
                new_callable=AsyncMock,
                return_value=AccountValidationResult([mock_account]),
            ),
            patch("src.main.run_checkin", new_callable=AsyncMock, return_value=results),
            patch(
                "src.main.fetch_redemption_data",
                new_callable=AsyncMock,
                return_value=RedemptionData({game: [] for game in Game}, {}),
            ),
            patch("src.main.write_job_summary") as write_summary,
            pytest.raises(SystemExit, match="1"),
        ):
            await main_module.main()

        failures = write_summary.call_args.args[1]
        assert len(failures) == len(Game)
        assert write_summary.call_args.args[0] == results
        # The same failures land in the JSON result file.
        files = list((tmp_path / "results").glob("*.json"))
        assert len(files) == 1
        data = json.loads(files[0].read_text(encoding="utf-8"))
        assert data["run"]["exit_code"] == 1
        assert data["failures"] == failures


class TestRedeemFailuresRedaction:
    def test_failure_masks_code_and_echo(self):
        redeem = {
            "ACC_1": {
                Game.GENSHIN: {
                    "asia": {
                        "SECRETCODE9": {
                            "success": False,
                            "message": "rejected SECRETCODE9",
                            "retcode": -2001,
                        }
                    }
                }
            }
        }
        failures = main_module._redeem_failures(redeem)
        assert len(failures) == 1
        assert "SECRETCODE9" not in failures[0]
        assert "***DE9" in failures[0]
