"""Warn (never fail) when curl_cffi ships a newer Windows Chrome target.

Why: the impersonation target is pinned (src.constants.IMPERSONATE_TARGET)
and must stay in sync with User-Agent/sec-ch-ua. Newer library
targets are not automatically suitable -- some presets are macOS
(e.g. chrome150/chrome154) while this client declares Windows.
This script lists the targets the installed curl_cffi supports,
probes each newer desktop-Chrome preset's platform by calling a
throwaway localhost server (no external network, no cookie), and
prints a GitHub Actions ::warning:: only when a newer *Windows*
target exists. Exit code is always 0 unless curl_cffi is missing,
which CI already treats as fatal in the install step.

Run in CI after installing requirements.txt; see
requirements/architecture.md "Chrome fingerprint upgrades" for the
human procedure.
"""

from __future__ import annotations

import os
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from src.constants import CHROME_VERSION, IMPERSONATE_TARGET

_DESKTOP_CHROME = re.compile(r"^chrome(\d+)$")


def desktop_chrome_targets(values) -> list[tuple[int, str]]:
    """[(version, target)] for plain chromeNN targets, sorted."""
    found = []
    for value in values:
        match = _DESKTOP_CHROME.match(str(value))
        if match:
            found.append((int(match.group(1)), str(value)))
    return sorted(found)


def is_windows_ua(user_agent: str) -> bool:
    return "Windows NT" in (user_agent or "")


def probe_preset_ua(target: str) -> str:
    """Preset User-Agent for a target, via a localhost echo server."""
    from curl_cffi import requests

    seen: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.update(self.headers)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *args):  # silence
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.handle_request, daemon=True)
    thread.start()
    try:
        requests.get(
            f"http://127.0.0.1:{server.server_port}/",
            impersonate=target,
            timeout=10,
        )
    finally:
        server.server_close()
    return seen.get("User-Agent", "")


def main() -> int:
    try:
        from curl_cffi.requests.impersonate import BrowserType
    except ImportError:
        print(
            "::error::curl_cffi not installed; fingerprint check "
            "cannot run (install requirements.txt)"
        )
        return 1
    current = int(CHROME_VERSION)
    targets = desktop_chrome_targets(b.value for b in BrowserType)
    newer = [(v, t) for v, t in targets if v > current]
    print(
        f"fingerprint: current {IMPERSONATE_TARGET}; "
        f"installed curl_cffi desktop Chrome targets: "
        f"{[t for _v, t in targets]}"
    )
    if not newer:
        print("fingerprint: no newer Chrome target available.")
        return 0
    windows, other = [], []
    for _version, target in newer:
        ua = probe_preset_ua(target)
        (windows if is_windows_ua(ua) else other).append(target)
        print(f"fingerprint: {target} preset UA: {ua}")
    if other:
        print(
            f"fingerprint: newer non-Windows targets ignored "
            f"(preset platform mismatch): {other}"
        )
    if windows:
        print(
            f"::warning::curl_cffi supports newer Windows Chrome "
            f"target(s) {windows} (current {IMPERSONATE_TARGET}). "
            f"Follow requirements/architecture.md 'Chrome "
            f"fingerprint upgrades': bump "
            f"IMPERSONATE_TARGET/CHROME_VERSION/SEC_CH_UA "
            f"together, run tests, probe after merge. "
            f"Do not auto-merge."
        )
    else:
        print(
            "fingerprint: no newer Windows Chrome target; "
            "current target is the newest suitable one."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
