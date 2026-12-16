"""HTTP Client - Chrome-impersonating transport, retry, error handling.

Transport: curl_cffi impersonating a real Chrome (TLS ClientHello
JA3/JA4 + HTTP/2 fingerprint), pinned in requirements.txt, with the
User-Agent/sec-ch-ua version locked to the same Chrome release (see
src/fingerprint.py). If curl_cffi is unavailable the client falls back
to aiohttp with a loud stderr warning -- that path has a Python TLS
fingerprint and HTTP/1.1, so it is for local development only; the
GitHub workflow installs the pinned dependency and fails fast if it
cannot import.

SECURITY WARNING: Never log cookies or sensitive headers.
The 'headers' dict passed to request_json contains cookies - do not log it directly.
"""

import asyncio
import json
import random  # nosec B311 - used for request pacing, not cryptography
import sys
from collections.abc import Mapping
from contextlib import AbstractAsyncContextManager
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from types import TracebackType
from typing import Any, Protocol, Self, cast

import aiohttp

from src.config import (
    CONNECT_TIMEOUT_SECONDS,
    CONNECTOR_LIMIT,
    CONNECTOR_LIMIT_PER_HOST,
    MAX_ATTEMPTS,
    MIN_ATTEMPT_TIMEOUT_SECONDS,
    RATE_LIMIT_DELAY_SECONDS,
    REQUEST_TIMEOUT_SECONDS,
    SEMAPHORE_LIMIT,
    SYSTEM_MESSAGES,
)
from src.cookie_jar import SessionCookieJar
from src.fingerprint import IMPERSONATE_TARGET
from src.models.results import HttpCallResult, ProviderResult
from src.sanitize import sanitize_remote_text


class HttpResponse(Protocol):
    status: int
    headers: Mapping[str, str]

    async def json(self) -> Any: ...


class HttpSession(Protocol):
    """Session shape request_json needs; aiohttp and curl wrappers fit.

    ``set_cookies`` is only on the curl wrapper's response; the aiohttp
    fallback exposes Set-Cookie through ``headers.getall`` instead, which
    _response_set_cookies handles. The protocol therefore does not
    promise set_cookies on every response.
    """

    def request(
        self, method: str, url: str, **kwargs: Any
    ) -> AbstractAsyncContextManager[HttpResponse]: ...


class ManagedHttpSession(HttpSession, Protocol):
    """A session the caller owns: async context manager plus close.

    Two real implementations: _CurlSession and aiohttp.ClientSession.
    """

    async def __aenter__(self) -> Self: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None: ...

    async def close(self) -> None: ...


# HTTP status codes that should trigger retry (transient server errors)
_HTTP_TOO_MANY_REQUESTS = 429
_RETRYABLE_STATUS_CODES = {_HTTP_TOO_MANY_REQUESTS, 500, 502, 503, 504}

# Request pacing: small random jitter before every attempt and an
# exponential backoff base between retries. Tuning values, not measured
# provider limits; the provider-advised Retry-After always wins.
_JITTER_MIN_SECONDS = 0.1
_JITTER_MAX_SECONDS = 0.3
_BACKOFF_BASE_SECONDS = 2
_ERROR_MESSAGE_MAX_CHARS = 100

# Lazy semaphore - tạo khi cần, gắn đúng event loop
_SEMAPHORE: asyncio.Semaphore | None = None
_SEMAPHORE_LOOP: asyncio.AbstractEventLoop | None = None


def _get_semaphore() -> asyncio.Semaphore:
    """Share request permits within the active event loop."""
    global _SEMAPHORE, _SEMAPHORE_LOOP
    loop = asyncio.get_running_loop()
    if _SEMAPHORE is None or _SEMAPHORE_LOOP is not loop:
        _SEMAPHORE = asyncio.Semaphore(SEMAPHORE_LIMIT)
        _SEMAPHORE_LOOP = loop
    return _SEMAPHORE


def reset_semaphore() -> None:
    """Reset request permits between isolated test executions."""
    global _SEMAPHORE, _SEMAPHORE_LOOP
    _SEMAPHORE = None
    _SEMAPHORE_LOOP = None


def _sanitize_error_message(error: Exception) -> str:
    """Sanitize error message để không leak sensitive info

    Args:
        error: Exception object

    Returns:
        Safe error message string
    """
    error_str = str(error)

    # Patterns có thể leak info
    sensitive_patterns = [
        "cookie",
        "token",
        "password",
        "secret",
        "key",
        "auth",
    ]

    # Check if error contains sensitive info
    error_lower = error_str.lower()
    for pattern in sensitive_patterns:
        if pattern in error_lower:
            return SYSTEM_MESSAGES["ERR_UNKNOWN_SECURE"]

    # Truncate long error messages
    if len(error_str) > _ERROR_MESSAGE_MAX_CHARS:
        return error_str[:_ERROR_MESSAGE_MAX_CHARS] + "..."

    return error_str


def parse_provider_envelope(
    result: HttpCallResult, *, allow_null_data: bool = False
) -> ProviderResult[dict[str, Any]]:
    """Own provider envelope validation independently of HTTP transport."""
    if not result["success"]:
        return ProviderResult(
            {},
            error=result.get("message") or SYSTEM_MESSAGES["REQUEST_FAILED"],
            error_kind=result.get("error", "unknown"),
        )
    envelope = result.get("data")
    if not isinstance(envelope, dict) or type(envelope.get("retcode")) is not int:
        return ProviderResult(
            {},
            error=SYSTEM_MESSAGES["ERR_INVALID_RESPONSE"],
            error_kind="invalid_response",
        )
    retcode = envelope["retcode"]
    if retcode != 0:
        message = envelope.get("message")
        safe_message = sanitize_remote_text(message) if isinstance(message, str) else ""
        return ProviderResult(
            {},
            error=safe_message or f"Error {retcode}",
            retcode=retcode,
            error_kind="provider",
        )
    data = envelope.get("data")
    if data is None and allow_null_data:
        data = {}
    if not isinstance(data, dict):
        return ProviderResult(
            {},
            error=SYSTEM_MESSAGES["ERR_INVALID_RESPONSE"],
            retcode=0,
            error_kind="invalid_response",
        )
    return ProviderResult(data, retcode=0)


def _retry_after(value: str | None, default: float) -> float:
    """Respect Retry-After seconds or HTTP dates for safe read retries."""
    if not isinstance(value, str):
        return default
    try:
        if value.isascii() and value.isdigit():
            return float(value)
        date = parsedate_to_datetime(value)
        return max(0.0, (date - datetime.now(UTC)).total_seconds())
    except (TypeError, ValueError, OverflowError):
        return default


def _response_set_cookies(resp: HttpResponse) -> list[str]:
    """Set-Cookie values from either transport, each header separate."""
    raw = getattr(resp, "set_cookies", None)
    if isinstance(raw, (list, tuple)):
        return [value for value in raw if isinstance(value, str)]
    getall = getattr(resp.headers, "getall", None)
    if callable(getall):
        values = getall("Set-Cookie", [])
        return [value for value in values if isinstance(value, str)]
    return []


async def request_json(
    session: HttpSession,
    url: str,
    headers: dict[str, str],
    params: Mapping[str, str | int] | None = None,
    json_data: dict[str, str] | None = None,
    method: str = "GET",
    max_attempts: int = MAX_ATTEMPTS,
    *,
    retry: bool = True,
    cookie_jar: SessionCookieJar | None = None,
) -> HttpCallResult:
    """Pattern xử lý exception cho tất cả API calls với retry

    Args:
        session: HTTP session (curl_cffi impersonating Chrome)
        url: URL to call
        headers: Request headers (contains cookies - never log this)
        params: Query params (for GET)
        json_data: JSON body (for POST)
        method: HTTP method
        max_attempts: Total attempts, including the initial request
        retry: Enable retries for a safe read. Mutating GET callers pass False.
        cookie_jar: The calling account's jar. Set-Cookie from every
            response is absorbed and overlaid on the Cookie header of
            the next attempt/request, like a browser. Per-account, so
            cookies never cross accounts on the shared session.

    Returns:
        Dict với format {"success": bool, "data": ... hoặc "error": ..., "message": ...}
    """
    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1")
    kwargs: dict[str, Any] = {"headers": headers}
    if params:
        kwargs["params"] = params
    if json_data:
        kwargs["json"] = json_data

    retryable_read = retry and method.upper() in {"GET", "HEAD"}
    attempts = max_attempts if retryable_read else 1
    if not retryable_read:
        # Mutating calls must never be replayed or redirected into a
        # second submission; the transport enforces both.
        kwargs["allow_redirects"] = False
    failure: HttpCallResult = {
        "success": False,
        "error": "unknown",
        "message": SYSTEM_MESSAGES["REQUEST_FAILED"],
    }
    for attempt in range(attempts):
        delay = _BACKOFF_BASE_SECONDS**attempt
        try:
            # Keep the existing per-attempt timeout floor and configured limit.
            remaining_attempts = attempts - attempt
            kwargs["timeout"] = (
                CONNECT_TIMEOUT_SECONDS,
                max(
                    REQUEST_TIMEOUT_SECONDS / remaining_attempts,
                    MIN_ATTEMPT_TIMEOUT_SECONDS,
                ),
            )

            if cookie_jar is not None:
                attempt_headers = dict(headers)
                for key in list(attempt_headers):
                    if key.lower() == "cookie":
                        attempt_headers[key] = cookie_jar.merge(
                            attempt_headers[key], url
                        )
                kwargs["headers"] = attempt_headers

            await asyncio.sleep(
                random.uniform(_JITTER_MIN_SECONDS, _JITTER_MAX_SECONDS)  # nosec B311
            )
            async with _get_semaphore(), session.request(method, url, **kwargs) as resp:
                if cookie_jar is not None:
                    cookie_jar.absorb(_response_set_cookies(resp), url)
                # Retry cho rate limit (429) và server errors (5xx)
                if resp.status in _RETRYABLE_STATUS_CODES:
                    default_delay = (
                        RATE_LIMIT_DELAY_SECONDS
                        if resp.status == _HTTP_TOO_MANY_REQUESTS
                        else delay
                    )
                    delay = _retry_after(
                        resp.headers.get("Retry-After")
                        or resp.headers.get("retry-after"),
                        default_delay,
                    )
                    last_error = f"HTTP {resp.status} after {attempt + 1} attempts"
                    failure = {
                        "success": False,
                        "error": "http_error",
                        "message": last_error,
                        "status": resp.status,
                    }
                    if resp.status == _HTTP_TOO_MANY_REQUESTS:
                        # Surface the provider-advised cooldown so
                        # callers (redeem) can honour it without
                        # replaying the rejected request.
                        failure["retry_after"] = delay
                elif not 200 <= resp.status < 300:
                    return {
                        "success": False,
                        "error": "http_error",
                        "message": f"HTTP {resp.status}",
                        "status": resp.status,
                    }
                else:
                    data = await resp.json()
                    return {"success": True, "data": data, "status": resp.status}

        except (
            aiohttp.ClientConnectionError,
            aiohttp.ClientPayloadError,
            ConnectionError,
        ):
            last_error = SYSTEM_MESSAGES["ERR_NETWORK"]
            failure = {"success": False, "error": "network", "message": last_error}

        except TimeoutError:
            last_error = SYSTEM_MESSAGES["ERR_TIMEOUT"]
            failure = {"success": False, "error": "timeout", "message": last_error}

        except (aiohttp.ContentTypeError, json.JSONDecodeError, UnicodeDecodeError):
            return {
                "success": False,
                "error": "invalid_json",
                "message": SYSTEM_MESSAGES["ERR_INVALID_JSON"],
            }

        except Exception as e:
            last_error = _sanitize_error_message(e)
            return {"success": False, "error": "unknown", "message": last_error}

        # Release both response and semaphore before waiting for the next attempt.
        if attempt == attempts - 1 or delay > REQUEST_TIMEOUT_SECONDS:
            return failure
        await asyncio.sleep(delay)
    return failure


class _CurlResponse:
    """Adapt a curl_cffi response to the shape request_json consumes."""

    def __init__(
        self,
        status: int,
        headers: Mapping[str, str],
        content: bytes,
        set_cookies: list[str] | None = None,
    ):
        self.status = status
        self.headers = headers
        self.set_cookies = set_cookies or []
        self._content = content

    async def json(self) -> Any:
        return json.loads(self._content.decode("utf-8"))


class _CurlRequestContext:
    """One impersonated request; a fresh AsyncSession per call keeps
    response cookies from ever crossing accounts (no shared jar).
    Set-Cookie values are handed to the calling account's own jar."""

    def __init__(self, method: str, url: str, kwargs: dict[str, Any]):
        self._method = method
        self._url = url
        self._kwargs = kwargs

    async def __aenter__(self) -> _CurlResponse:
        from curl_cffi import requests as curl_requests
        from curl_cffi.requests import exceptions as curl_exc

        headers = dict(self._kwargs.get("headers") or {})
        # Strip preset navigation headers an XHR would not carry.
        headers["Upgrade-Insecure-Requests"] = None
        headers["Sec-Fetch-User"] = None
        try:
            async with curl_requests.AsyncSession(
                impersonate=IMPERSONATE_TARGET
            ) as session:
                resp = await session.request(
                    self._method,
                    self._url,
                    headers=headers,
                    params=self._kwargs.get("params"),
                    json=self._kwargs.get("json"),
                    timeout=self._kwargs.get("timeout"),
                    allow_redirects=self._kwargs.get("allow_redirects", True),
                )
        except curl_exc.Timeout as error:
            raise TimeoutError from error
        except curl_exc.RequestException as error:
            # Includes connection drops mid-response: callers treat this
            # as network/outcome-unknown and never blindly resubmit.
            raise ConnectionError(error.__class__.__name__) from error
        return _CurlResponse(
            resp.status_code,
            dict(resp.headers.items()),
            resp.content,
            set_cookies=list(resp.headers.get_list("set-cookie")),
        )

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None


class _CurlSession:
    """Async-context session facade over per-request AsyncSessions."""

    impersonate = IMPERSONATE_TARGET

    def request(self, method: str, url: str, **kwargs: Any) -> _CurlRequestContext:
        return _CurlRequestContext(method, url, kwargs)

    async def __aenter__(self) -> "_CurlSession":
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        return None

    async def close(self) -> None:
        return None


class _AiohttpSession:
    """Facade over aiohttp.ClientSession for the local-dev fallback.

    request_json passes timeout as a (connect, total) tuple — the
    curl_cffi/requests shape. aiohttp rejects a tuple, so the facade
    translates it to ClientTimeout; without this every fallback
    request died as a generic "unknown" error.
    """

    def __init__(self) -> None:
        self._session = aiohttp.ClientSession(
            connector=aiohttp.TCPConnector(
                limit=CONNECTOR_LIMIT,
                limit_per_host=CONNECTOR_LIMIT_PER_HOST,
            ),
            cookie_jar=aiohttp.DummyCookieJar(),
            timeout=aiohttp.ClientTimeout(
                total=REQUEST_TIMEOUT_SECONDS,
                connect=CONNECT_TIMEOUT_SECONDS,
            ),
        )

    @property
    def cookie_jar(self) -> aiohttp.abc.AbstractCookieJar:
        return self._session.cookie_jar

    def request(
        self, method: str, url: str, **kwargs: Any
    ) -> AbstractAsyncContextManager[HttpResponse]:
        timeout = kwargs.get("timeout")
        if isinstance(timeout, tuple):
            connect, total = timeout
            kwargs["timeout"] = aiohttp.ClientTimeout(total=total, connect=connect)
        return cast(
            AbstractAsyncContextManager[HttpResponse],
            self._session.request(method, url, **kwargs),
        )

    async def __aenter__(self) -> "_AiohttpSession":
        await self._session.__aenter__()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self._session.__aexit__(exc_type, exc, tb)

    async def close(self) -> None:
        await self._session.close()


def create_session() -> ManagedHttpSession:
    """Chrome-impersonating session; loud aiohttp fallback for local dev.

    The aiohttp path (DummyCookieJar, cookies managed per request) has
    a Python TLS fingerprint and HTTP/1.1. Production installs the
    pinned curl_cffi and the workflow fails fast without it.
    """
    try:
        from curl_cffi import requests as _curl_requests  # noqa: F401
    except ImportError:
        print(
            "WARNING: curl_cffi not installed; falling back to aiohttp "
            "(Python TLS fingerprint, HTTP/1.1). Install "
            "requirements.txt for Chrome impersonation.",
            file=sys.stderr,
        )
        return _AiohttpSession()
    return _CurlSession()
