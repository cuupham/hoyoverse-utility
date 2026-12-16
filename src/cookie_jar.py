"""Per-account in-memory jar for cookies the server sets during a run.

The account secret is a static snapshot: it cannot carry values whose
lifetime is relative to when they were issued. Live probe
(2026-12-15, unauthenticated) shows bbs-api-os and sg-act-public-api
responses set WAF cookies (``acw_tc``/``cdn_sec_tc``, Max-Age=3600)
plus session cookies (``SERVERID``/``SERVERCORSID``); a real browser
stores them and sends them on the next request to the same host, and
the same channel is how the server would rotate an auth cookie
mid-run. Each Account owns one jar, so cookies never cross accounts
even though accounts run concurrently over one shared session.

Values are opaque (never parsed, never logged); only the relative
lifetime is computed: Max-Age counts from receipt, Expires is
absolute, Max-Age<=0 deletes. Domain/Path scoping is honoured, so a
cookie set by one HoYoLAB host does not ride requests to another.
The jar lives for one run and is never written back to the secret.
The snapshot side is whitelisted in src/models/account.py, so
timestamp-bound copied cookies (DEVICEFP trio) never leave the
secret store either.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse

_COOKIE_NAME_RE = re.compile(r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$")


@dataclass
class _JarEntry:
    value: str
    expires_at: float | None  # epoch seconds; None = session cookie
    domain: str
    path: str


class SessionCookieJar:
    """Absorb Set-Cookie headers and overlay them on the secret cookie."""

    def __init__(self, now: Callable[[], float] = time.time) -> None:
        self._now = now
        # Keyed by (name, domain, path): the same WAF cookie name is
        # set independently by several HoYoLAB hosts.
        self._entries: dict[tuple[str, str, str], _JarEntry] = {}
        self._deleted: set[tuple[str, str, str]] = set()

    def absorb(self, set_cookies: Iterable[str], request_url: str) -> None:
        """Apply one response's Set-Cookie headers for ``request_url``."""
        host = (urlparse(request_url).hostname or "").lower()
        for raw in set_cookies or ():
            parsed = self._parse(raw, host)
            if parsed is None:
                continue
            name, entry, domain, path = parsed
            if entry is None:  # deletion (Max-Age<=0 / past Expires)
                # Scoped to the deletion's own domain/path: expiring a
                # cookie on one host/path must not drop the same name
                # the jar holds for another.
                self._entries.pop((name, domain, path), None)
                self._deleted.add((name, domain, path))
            else:
                key = (name, entry.domain, entry.path)
                self._entries[key] = entry
                self._deleted.discard(key)

    def _parse(
        self, raw: str, host: str
    ) -> tuple[str, _JarEntry | None, str, str] | None:
        segments = [s.strip() for s in (raw or "").split(";")]
        if not segments or "=" not in segments[0]:
            return None
        name, _, value = segments[0].partition("=")
        name, value = name.strip(), value.strip()
        if not _COOKIE_NAME_RE.match(name):
            return None
        if any(c in value for c in "\r\n") or "\x00" in value:
            return None
        attrs: dict[str, str] = {}
        for segment in segments[1:]:
            if "=" in segment:
                key, _, attr_value = segment.partition("=")
                attrs[key.strip().lower()] = attr_value.strip()
        domain = attrs.get("domain", "").lstrip(".").lower() or host
        # A response may only set cookies for its own host/suffix.
        if not host or not (host == domain or host.endswith("." + domain)):
            return None
        path = attrs.get("path", "/")
        if not path.startswith("/"):
            path = "/"
        expires_at: float | None = None
        if "max-age" in attrs:
            try:
                max_age: int | None = int(attrs["max-age"])
            except ValueError:
                max_age = None
            if max_age is not None:
                if max_age <= 0:
                    return name, None, domain, path
                expires_at = self._now() + max_age
        elif "expires" in attrs:
            try:
                when = parsedate_to_datetime(attrs["expires"])
            except (TypeError, ValueError):
                when = None
            if when is not None:
                expires_at = when.timestamp()
                if expires_at <= self._now():
                    return name, None, domain, path
        return name, _JarEntry(value, expires_at, domain, path), domain, path

    def merge(self, base_cookie_header: str, request_url: str) -> str:
        """Overlay live jar cookies on the copied secret cookie header.

        Jar values win over the snapshot (server rotation), deleted or
        expired names drop out, and cookies only ride requests whose
        host/path they were scoped to.
        """
        parsed_url = urlparse(request_url)
        host = (parsed_url.hostname or "").lower()
        path = parsed_url.path or "/"
        merged: dict[str, str] = {}
        for segment in (base_cookie_header or "").split(";"):
            segment = segment.strip()
            if not segment or "=" not in segment:
                continue
            name, _, value = segment.partition("=")
            merged[name.strip()] = value.strip()
        now = self._now()
        for key in list(self._entries):
            entry = self._entries[key]
            if entry.expires_at is not None and entry.expires_at <= now:
                del self._entries[key]
                self._deleted.add(key)
        for name, domain, deleted_path in self._deleted:
            if (host == domain or host.endswith("." + domain)) and _path_matches(
                path, deleted_path
            ):
                merged.pop(name, None)
        for (name, _domain, _path), entry in self._entries.items():
            if not (host == entry.domain or host.endswith("." + entry.domain)):
                continue
            if not _path_matches(path, entry.path):
                continue
            merged[name] = entry.value
        return "; ".join(f"{name}={value}" for name, value in merged.items())


def _path_matches(request_path: str, cookie_path: str) -> bool:
    if request_path == cookie_path:
        return True
    if not request_path.startswith(cookie_path):
        return False
    return cookie_path.endswith("/") or request_path[len(cookie_path)] == "/"
