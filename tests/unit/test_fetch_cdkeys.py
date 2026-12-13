"""Tests cho fetch CDKeys functionality"""

from unittest.mock import patch

import pytest

from src.api.redeem_fetch import fetch_cdkeys
from src.models.game import Game


class TestFetchCdkeys:
    """Test cases cho fetch_cdkeys function"""

    @pytest.mark.asyncio
    async def test_fetch_cdkeys_genshin_success(self, mock_session, mock_account):
        """Test fetch CDKeys cho Genshin thành công"""
        mock_api_response = {
            "success": True,
            "data": {
                "retcode": 0,
                "data": {
                    "modules": [
                        {
                            "exchange_group": {
                                "bonuses": [
                                    {"exchange_code": "GENSHINGIFT2024"},
                                    {"exchange_code": "PRIMOGEMS500"},
                                ]
                            }
                        }
                    ]
                },
            },
        }

        with patch("src.api.redeem_fetch.request_json") as mock_api:
            mock_api.return_value = mock_api_response

            result = await fetch_cdkeys(mock_session, mock_account, Game.GENSHIN)

            assert result.success
            assert result.data == ["GENSHINGIFT2024", "PRIMOGEMS500"]

    @pytest.mark.asyncio
    async def test_fetch_cdkeys_empty_response(self, mock_session, mock_account):
        """Test fetch CDKeys khi API trả về rỗng"""
        mock_api_response = {
            "success": True,
            "data": {"retcode": 0, "data": {"modules": []}},
        }

        with patch("src.api.redeem_fetch.request_json") as mock_api:
            mock_api.return_value = mock_api_response

            result = await fetch_cdkeys(mock_session, mock_account, Game.STAR_RAIL)

            assert result.data == []
            assert result.success

    @pytest.mark.asyncio
    async def test_fetch_cdkeys_api_error(self, mock_session, mock_account):
        """Test fetch CDKeys khi API lỗi"""
        with patch("src.api.redeem_fetch.request_json") as mock_api:
            mock_api.return_value = {
                "success": False,
                "error": "network",
                "message": "Connection failed",
            }

            result = await fetch_cdkeys(mock_session, mock_account, Game.ZZZ)

            assert result.data == []
            assert result.error == "Connection failed"

    @pytest.mark.asyncio
    async def test_fetch_cdkeys_invalid_structure(self, mock_session, mock_account):
        """Test fetch CDKeys khi response structure không đúng"""
        mock_api_response = {
            "success": True,
            "data": {"retcode": 0, "data": {"unexpected_field": "value"}},
        }

        with patch("src.api.redeem_fetch.request_json") as mock_api:
            mock_api.return_value = mock_api_response

            result = await fetch_cdkeys(mock_session, mock_account, Game.GENSHIN)

            assert result.data == []
            assert not result.success


class TestFetchCdkeysRetcode:
    @pytest.mark.asyncio
    async def test_retcode_not_zero(self, mock_session, mock_account):
        """fetch_cdkeys khi retcode != 0 → return []"""
        mock_resp = {"success": True, "data": {"retcode": -1, "message": "error"}}
        with patch("src.api.redeem_fetch.request_json", return_value=mock_resp):
            result = await fetch_cdkeys(mock_session, mock_account, Game.GENSHIN)
        assert result.data == []
        assert result.error == "error"
        assert result.retcode == -1


def _material(bonuses, server_time=1_000_000, group_offline=None):
    group = {"bonuses": bonuses}
    if group_offline is not None:
        group["offline_at"] = group_offline
    data = {"modules": [{"module_type": 7, "exchange_group": group}]}
    if server_time is not None:
        data["server_time"] = server_time
    return {"success": True, "data": {"retcode": 0, "data": data}}


class TestFetchCdkeysBatchMetadata:
    """code_status/offline_at from guide/material (verified live 2026-12-13)."""

    async def _fetch(self, mock_session, mock_account, payload):
        with patch("src.api.redeem_fetch.request_json", return_value=payload):
            return await fetch_cdkeys(mock_session, mock_account, Game.STAR_RAIL)

    @pytest.mark.asyncio
    async def test_on_codes_carry_earliest_offline_at(self, mock_session, mock_account):
        result = await self._fetch(
            mock_session,
            mock_account,
            _material(
                [
                    {
                        "exchange_code": "AAA111",
                        "code_status": "ON",
                        "offline_at": 2_000_000,
                    },
                    {
                        "exchange_code": "BBB222",
                        "code_status": "ON",
                        "offline_at": 1_500_000,
                    },
                ]
            ),
        )
        assert result.success
        assert result.data == ["AAA111", "BBB222"]
        assert result.offline_at == 1_500_000
        assert result.skipped_inactive == 0

    @pytest.mark.asyncio
    async def test_off_and_expired_skipped_not_error(self, mock_session, mock_account):
        result = await self._fetch(
            mock_session,
            mock_account,
            _material(
                [
                    {
                        "exchange_code": "AAA111",
                        "code_status": "OFF",
                        "offline_at": 2_000_000,
                    },
                    {
                        "exchange_code": "BBB222",
                        "code_status": "ON",
                        "offline_at": 999_999,
                    },
                    {
                        "exchange_code": "CCC333",
                        "code_status": "ON",
                        "offline_at": 2_000_000,
                    },
                ]
            ),
        )
        assert result.success
        assert result.data == ["CCC333"]
        assert result.skipped_inactive == 2
        assert result.offline_at == 2_000_000

    @pytest.mark.asyncio
    async def test_missing_fields_keep_old_behaviour(self, mock_session, mock_account):
        result = await self._fetch(
            mock_session,
            mock_account,
            _material(
                [
                    {"exchange_code": "AAA111"},
                    {"exchange_code": "BBB222"},
                ],
                server_time=None,
            ),
        )
        assert result.success
        assert result.data == ["AAA111", "BBB222"]
        assert result.offline_at is None
        assert result.skipped_inactive == 0

    @pytest.mark.asyncio
    async def test_group_offline_at_fallback(self, mock_session, mock_account):
        result = await self._fetch(
            mock_session,
            mock_account,
            _material(
                [
                    {"exchange_code": "AAA111", "code_status": "ON"},
                ],
                group_offline=2_000_000,
            ),
        )
        assert result.data == ["AAA111"]
        assert result.offline_at == 2_000_000

    @pytest.mark.asyncio
    async def test_expiry_judged_by_server_time(self, mock_session, mock_account):
        # offline_at is in the past by wall clock but still ahead of the
        # payload's server_time: the batch is live.
        result = await self._fetch(
            mock_session,
            mock_account,
            _material(
                [
                    {
                        "exchange_code": "AAA111",
                        "code_status": "ON",
                        "offline_at": 1_100_000,
                    },
                ],
                server_time=1_000_000,
            ),
        )
        assert result.data == ["AAA111"]

    @pytest.mark.asyncio
    async def test_malformed_status_is_invalid_response(
        self, mock_session, mock_account
    ):
        result = await self._fetch(
            mock_session,
            mock_account,
            _material(
                [
                    {"exchange_code": "AAA111", "code_status": 1},
                ]
            ),
        )
        assert not result.success
        assert result.data == []
