"""Browser headers are locked to the TLS impersonation target."""

from src.api.request_builder import BROWSER_HEADERS, generate_browser_headers
from src.fingerprint import CHROME_VERSION, IMPERSONATE_TARGET, SEC_CH_UA


class TestGenerateBrowserHeaders:
    def test_returns_required_keys(self):
        headers = generate_browser_headers()
        assert "user-agent" in headers
        assert "sec-ch-ua" in headers
        assert "sec-ch-ua-mobile" in headers
        assert "sec-ch-ua-platform" in headers

    def test_version_locked_to_impersonate_target(self):
        # A chrome152 ClientHello under another UA version is itself a
        # fingerprint mismatch; all three must move together.
        assert f"chrome{CHROME_VERSION}" == IMPERSONATE_TARGET
        headers = generate_browser_headers()
        assert f"Chrome/{CHROME_VERSION}.0.0.0" in headers["user-agent"]
        assert headers["sec-ch-ua"] == SEC_CH_UA
        assert f'"Chromium";v="{CHROME_VERSION}"' in headers["sec-ch-ua"]
        assert f'"Google Chrome";v="{CHROME_VERSION}"' in headers["sec-ch-ua"]

    def test_profile_is_windows_desktop(self):
        headers = generate_browser_headers()
        assert "Windows NT 10.0" in headers["user-agent"]
        assert "Mobile" not in headers["user-agent"]
        assert headers["sec-ch-ua-platform"] == '"Windows"'
        assert headers["sec-ch-ua-mobile"] == "?0"

    def test_profile_is_never_randomized(self):
        assert generate_browser_headers() == generate_browser_headers()


class TestBrowserHeadersCache:
    def test_module_level_cache_exists(self):
        assert isinstance(BROWSER_HEADERS, dict)
        assert generate_browser_headers() == BROWSER_HEADERS
