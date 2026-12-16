"""Server-set cookies are time-relative; the secret snapshot cannot
carry them, so each account absorbs Set-Cookie during the run."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.api.client import request_json, reset_semaphore
from src.api.request_builder import build_rpc_headers
from src.cookie_jar import SessionCookieJar
from src.models.account import Account
from tests.conftest import MockAsyncCM

BBS = "https://bbs-api-os.hoyolab.com/community/misc/wapi/account/user_brief_info"
SG = "https://sg-act-public-api.hoyolab.com/event/luna/hkrpg/os/info"
ACCOUNT_OS = "https://api-account-os.hoyolab.com/binding/api/getUserGameRolesByLtoken"


class TestSessionCookieJar:
    def test_waf_cookie_rides_next_request_same_host_only(self):
        jar = SessionCookieJar(now=lambda: 1000.0)
        jar.absorb(
            [
                "acw_tc=waf-1; Path=/; HttpOnly; Max-Age=3600",
                "SERVERID=srv-1; Path=/",
            ],
            BBS,
        )
        merged = jar.merge("ltoken_v2=t", BBS)
        assert "acw_tc=waf-1" in merged
        assert "SERVERID=srv-1" in merged
        # Host-only scope: another HoYoLAB host does not get them.
        assert "acw_tc" not in jar.merge("ltoken_v2=t", ACCOUNT_OS)

    def test_same_name_per_host_kept_separately(self):
        jar = SessionCookieJar(now=lambda: 1000.0)
        jar.absorb(["acw_tc=bbs; Path=/; Max-Age=3600"], BBS)
        jar.absorb(["acw_tc=sg; Path=/; Max-Age=3600"], SG)
        assert "acw_tc=bbs" in jar.merge("ltoken_v2=t", BBS)
        assert "acw_tc=sg" in jar.merge("ltoken_v2=t", SG)

    def test_max_age_counts_from_receipt_then_expires(self):
        clock = [1000.0]
        jar = SessionCookieJar(now=lambda: clock[0])
        jar.absorb(["acw_tc=waf; Path=/; Max-Age=3600"], BBS)
        assert "acw_tc=waf" in jar.merge("ltoken_v2=t", BBS)
        clock[0] += 3601
        assert "acw_tc" not in jar.merge("ltoken_v2=t", BBS)

    def test_server_rotation_replaces_snapshot_and_deletion_drops(self):
        jar = SessionCookieJar(now=lambda: 1000.0)
        jar.absorb(["ltoken_v2=rotated; Path=/; Max-Age=86400"], BBS)
        merged = jar.merge("ltoken_v2=old; ltuid_v2=1", BBS)
        assert "ltoken_v2=rotated" in merged
        assert "ltoken_v2=old" not in merged
        jar.absorb(["ltoken_v2=; Path=/; Max-Age=0"], BBS)
        assert "ltoken_v2" not in jar.merge("ltoken_v2=old; ltuid_v2=1", BBS)

    def test_deletion_scoped_to_its_own_host(self):
        """Expiring a cookie on one host must not drop the same name
        the jar holds for another host."""
        jar = SessionCookieJar(now=lambda: 1000.0)
        jar.absorb(["acw_tc=bbs; Path=/; Max-Age=3600"], BBS)
        jar.absorb(["acw_tc=sg; Path=/; Max-Age=3600"], SG)
        jar.absorb(["acw_tc=; Path=/; Max-Age=0"], BBS)
        assert "acw_tc" not in jar.merge("ltoken_v2=t", BBS)
        assert "acw_tc=sg" in jar.merge("ltoken_v2=t", SG)

    def test_foreign_domain_and_path_scope_ignored(self):
        jar = SessionCookieJar(now=lambda: 1000.0)
        jar.absorb(
            [
                "evil=x; Domain=example.com; Path=/",
                "scoped=y; Path=/event/luna",
            ],
            SG,
        )
        assert "evil" not in jar.merge("ltoken_v2=t", SG)
        assert "scoped=y" in jar.merge("ltoken_v2=t", SG)
        assert "scoped" not in jar.merge(
            "ltoken_v2=t", "https://sg-act-public-api.hoyolab.com/event/sol/info"
        )


class TestWhitelistFiltering:
    def test_only_eight_whitelisted_cookies_sent_canonical_order(self):
        account = Account.from_cookie_string(
            "ACC_1",
            "_ga=GA1.1.123.456; mi18nLang=en-us; _HYVUUID=h; _MHYUUID=m; "
            "DEVICEFP=fp; DEVICEFP_SEED_ID=s; "
            "DEVICEFP_SEED_TIME=1702242600669; ltuid_v2=42; "
            "HYV_LOGIN_PLATFORM_LIFECYCLE_ID={}; ltoken_v2=t; "
            "account_id_v2=42; cookie_token_v2=c; ltmid_v2=mid; "
            "account_mid_v2=amid; G_ENABLED_IDPS=google",
        )
        sent = account.filtered_cookie_header
        names = [pair.split("=")[0] for pair in sent.split("; ")]
        assert names == [
            "ltoken_v2",
            "ltmid_v2",
            "ltuid_v2",
            "cookie_token_v2",
            "account_mid_v2",
            "account_id_v2",
            "_MHYUUID",
            "_HYVUUID",
        ]
        assert "DEVICEFP" not in sent
        assert "mi18nLang" not in sent
        assert "_ga" not in sent

    def test_builder_cookie_header_is_whitelisted(self):
        account = Account.from_cookie_string(
            "ACC_1",
            "cookie_token_v2=c; account_id_v2=1; _MHYUUID=m; _HYVUUID=h; "
            "mi18nLang=en-us; DEVICEFP=fp; DEVICEFP_SEED_TIME=1702242600669",
        )
        headers = build_rpc_headers(account, "hoyolab", "{}", "Page")
        assert headers["Cookie"] == account.filtered_cookie_header
        assert "DEVICEFP" not in headers["Cookie"]
        assert "mi18nLang" not in headers["Cookie"]
        assert "cookie_token_v2=c" in headers["Cookie"]


class TestRequestJsonJar:
    @pytest.fixture(autouse=True)
    def _reset(self):
        reset_semaphore()
        yield
        reset_semaphore()

    async def test_set_cookie_absorbed_and_sent_on_retry(self, mock_session):
        resp_502 = MagicMock(status=502, headers={})
        resp_502.set_cookies = ["acw_tc=waf-1; Path=/; Max-Age=3600"]
        resp_200 = MagicMock(status=200, headers={})
        resp_200.set_cookies = []
        resp_200.json = AsyncMock(return_value={"retcode": 0})
        mock_session.request = MagicMock(
            side_effect=[MockAsyncCM(resp_502), MockAsyncCM(resp_200)]
        )
        jar = SessionCookieJar()
        with patch("src.api.client.asyncio.sleep"):
            result = await request_json(
                mock_session,
                BBS,
                {"Cookie": "ltoken_v2=t"},
                cookie_jar=jar,
            )
        assert result["success"] is True
        first_cookie = mock_session.request.call_args_list[0].kwargs["headers"][
            "Cookie"
        ]
        second_cookie = mock_session.request.call_args_list[1].kwargs["headers"][
            "Cookie"
        ]
        assert "acw_tc" not in first_cookie
        assert "acw_tc=waf-1" in second_cookie
        assert "ltoken_v2=t" in second_cookie

    async def test_jars_do_not_cross_accounts(self, mock_accounts):
        acc1, acc2 = mock_accounts
        acc1.cookie_jar.absorb(["acw_tc=only-acc1; Path=/; Max-Age=3600"], BBS)
        assert "only-acc1" in acc1.cookie_jar.merge(acc1.filtered_cookie_header, BBS)
        assert "only-acc1" not in acc2.cookie_jar.merge(
            acc2.filtered_cookie_header, BBS
        )
