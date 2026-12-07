"""Runtime account configuration.

Accounts are cookie strings with no human-given name: each cookie
already carries ``account_id_v2``, which becomes the account's stable
name (``account-<account_id_v2>``). The input is a JSON list of cookie
strings, from one place only:

- ``ACCOUNTS_JSON`` (default): a JSON list of cookie strings in an
  environment variable (one GitHub Actions secret), or in
  ``accounts.json`` in the working directory when the variable is
  unset. A ``{"cookies": [...]}`` object is accepted too.
- ``ACCOUNTS_SOURCE=json``: the same JSON source explicitly.
- ``ACCOUNTS_SOURCE=json:/path/to/accounts.json``: that file.
- ``ACCOUNTS_SOURCE=env`` (legacy fallback): scan ``ACC_*`` env vars.
- ``ACCOUNTS_SOURCE=dotenv``: read ``.env`` in the working directory.
- ``ACCOUNTS_SOURCE=dotenv:/path/to/accounts.env``: read that file.
- ``--accounts-from <spec>`` on the CLI overrides the env var.

When no source is named, the default is JSON first (env var, then
``accounts.json`` if it exists) and the legacy ``ACC_*`` env vars
only as a fallback, so existing setups keep working. Only the cookie
*string* format is shared between sources; secrets never leave this
module except as the returned mapping, and callers must never log or
persist them.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Protocol

ACCOUNTS_SOURCE_ENV = "ACCOUNTS_SOURCE"
ACCOUNTS_JSON_ENV = "ACCOUNTS_JSON"
DEFAULT_DOTENV_PATH = ".env"
DEFAULT_JSON_PATH = "accounts.json"

# Optional, secret-free account metadata (display name, last cookie
# rotation). Never contains a cookie. See accounts.meta.json.example.
DEFAULT_ACCOUNT_METADATA_PATH = "accounts.meta.json"
ACCOUNT_METADATA_PATH_ENV = "ACCOUNTS_META_PATH"
_ACCOUNT_METADATA_FIELDS = ("display_name", "last_rotated", "note")

_ACCOUNT_KEY = re.compile(r"^(ACC_[A-Za-z0-9_]+)\s*=\s*(.*)$")
_EXPORT_PREFIX = re.compile(r"^export\s+", re.IGNORECASE)


def account_sort_key(name: str) -> list[str | int]:
    """Natural order so ACC_2 sorts before ACC_10."""
    return [
        int(part) if part.isdigit() else part.lower()
        for part in re.split(r"(\d+)", name)
    ]


def get_accounts_from_env() -> dict[str, str]:
    """Accounts from ``ACC_*`` environment variables (kept for callers
    that already use it; :func:`load_accounts` is the new entry point)."""
    return {
        name: cookie
        for name, cookie in os.environ.items()
        if name.startswith("ACC_") and cookie.strip()
    }


class AccountSource(Protocol):
    """A place account cookies can be loaded from."""

    def load(self) -> dict[str, str]:
        """Return ``{name: cookie string}``; empty when nothing is set."""
        ...


class EnvAccountSource:
    """Accounts from ``ACC_*`` environment variables."""

    def load(self) -> dict[str, str]:
        return get_accounts_from_env()


def parse_json_cookie_text(
    text: str, *, source_label: str = "ACCOUNTS_JSON"
) -> list[str]:
    """Parse a JSON list of cookie strings.

    Accepts a bare list (``["cookie", ...]``) or an object with a
    ``"cookies"`` list (other keys are ignored, so an example file can
    carry a ``"_comment"``). Raises ``ValueError`` — never logs a
    cookie — on malformed JSON, a wrong top-level shape, or a
    non-string / empty element (named by its index in the list).
    """
    try:
        raw = json.loads(text)
    except ValueError as error:
        raise ValueError(f"{source_label}: invalid JSON: {error}") from error
    if isinstance(raw, dict):
        raw = raw.get("cookies")
    if not isinstance(raw, list):
        raise ValueError(
            f"{source_label}: expected a JSON list of cookie strings "
            f'(or an object with a "cookies" list)'
        )
    cookies: list[str] = []
    for index, item in enumerate(raw):
        if not isinstance(item, str) or not item.strip():
            raise ValueError(
                f"{source_label}[{index}]: expected a non-empty cookie string"
            )
        cookies.append(item)
    return cookies


def _account_id_from_cookie(cookie_str: str) -> str:
    """The ``account_id_v2`` value inside a cookie string, or ``""``."""
    for pair in cookie_str.split(";"):
        pair = pair.strip()
        if "=" in pair:
            key, value = pair.split("=", 1)
            if key.strip() == "account_id_v2":
                return value.strip()
    return ""


class JsonAccountSource:
    """Accounts from a JSON list of cookie strings — no names needed.

    With no path: ``ACCOUNTS_JSON`` env var first, then
    ``accounts.json`` in the working directory when the variable is
    unset, then empty (missing file is not an error — the caller
    reports "no accounts"). With an explicit path, that file is read
    and a missing/unreadable file is a ``ValueError``.

    Names are derived, not given: ``account-<account_id_v2>``. A
    cookie without ``account_id_v2`` or a repeated id is a
    ``ValueError`` naming the list index, so a bad entry can be found
    without ever printing a cookie.
    """

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path is not None else None

    def load(self) -> dict[str, str]:
        if self.path is not None:
            try:
                text = self.path.read_text(encoding="utf-8")
            except OSError as error:
                raise ValueError(
                    f"Cannot read accounts file {self.path}: {error}"
                ) from error
            cookies = parse_json_cookie_text(text, source_label=str(self.path))
            label = str(self.path)
        else:
            raw_env = os.environ.get(ACCOUNTS_JSON_ENV, "")
            if raw_env.strip():
                cookies = parse_json_cookie_text(raw_env)
                label = ACCOUNTS_JSON_ENV
            else:
                default = Path(DEFAULT_JSON_PATH)
                if not default.is_file():
                    return {}
                cookies = parse_json_cookie_text(
                    default.read_text(encoding="utf-8"),
                    source_label=DEFAULT_JSON_PATH,
                )
                label = DEFAULT_JSON_PATH
        accounts: dict[str, str] = {}
        seen: dict[str, int] = {}
        for index, cookie_str in enumerate(cookies):
            account_id = _account_id_from_cookie(cookie_str)
            if not account_id:
                raise ValueError(f"{label}[{index}]: cookie is missing account_id_v2")
            if account_id in seen:
                raise ValueError(
                    f"{label}[{index}]: duplicate account_id_v2 {account_id} "
                    f"(already listed at index {seen[account_id]})"
                )
            seen[account_id] = index
            accounts[f"account-{account_id}"] = cookie_str
        return accounts


def _default_account_source() -> AccountSource:
    """No source named: JSON first (env var, then ``accounts.json``),
    legacy ``ACC_*`` env vars only as a fallback."""
    if os.environ.get(ACCOUNTS_JSON_ENV, "").strip():
        return JsonAccountSource()
    if Path(DEFAULT_JSON_PATH).is_file():
        return JsonAccountSource()
    return EnvAccountSource()


def parse_dotenv_text(text: str) -> dict[str, str]:
    """Parse ``KEY=value`` lines; only ``ACC_*`` keys are kept.

    Blank lines and ``#`` comments are skipped. Values may be wrapped in
    single or double quotes, and lines may start with ``export``. Inline
    comments are *not* stripped: a cookie contains ``;`` and spaces, so
    everything after ``=`` is the value.
    """
    accounts: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        line = _EXPORT_PREFIX.sub("", line)
        match = _ACCOUNT_KEY.match(line)
        if not match:
            continue
        name, value = match.group(1), match.group(2).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if value.strip():
            accounts[name] = value
    return accounts


class DotEnvAccountSource:
    """Accounts from a ``.env`` file (gitignored; mode 0600 locally).

    A missing file loads as empty, so a run without the file reports
    "no accounts" instead of crashing on a missing path.
    """

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path is not None else Path(DEFAULT_DOTENV_PATH)

    def load(self) -> dict[str, str]:
        try:
            text = self.path.read_text(encoding="utf-8")
        except OSError:
            return {}
        return parse_dotenv_text(text)


def parse_account_source(spec: str | None) -> AccountSource:
    """Build a source from a spec string: ``env``, ``dotenv[:path]`` or
    ``json[:path]``.

    ``spec`` of ``None``/``""`` falls back to the ``ACCOUNTS_SOURCE``
    environment variable; when that is also unset, the default is
    JSON first (``ACCOUNTS_JSON`` env var, then ``accounts.json``) with
    the legacy ``ACC_*`` env vars as a fallback.
    """
    raw = (spec or os.environ.get(ACCOUNTS_SOURCE_ENV) or "").strip()
    if not raw:
        return _default_account_source()
    kind, _, path = raw.partition(":")
    kind = kind.strip().lower()
    if kind == "env":
        return EnvAccountSource()
    if kind == "dotenv":
        return DotEnvAccountSource(path.strip() or None)
    if kind == "json":
        return JsonAccountSource(path.strip() or None)
    raise ValueError(
        f"Unknown account source: {raw!r} (expected env|dotenv[:path]|json[:path])"
    )


def load_account_metadata(
    path: str | Path | None = None,
) -> dict[str, dict[str, str]]:
    """Load optional account metadata: ``{name: {display_name, last_rotated, note}}``.

    Keys are account names — since accounts are now named
    ``account-<account_id_v2>``, a note is keyed by that name, e.g.
    ``{"account-123456789": {"last_rotated": "2026-12-01"}}``.
    ``display_name`` is optional: accounts have no human name by
    default, a note only adds one where someone wrote it down.

    The file holds no secrets — only human-readable notes about a cookie
    (when it was last rotated), so a ``-100`` failure can say which
    account needs a fresh cookie and how stale it is. A missing or
    unreadable file loads as empty; malformed entries are skipped, so a
    bad optional file never breaks a run. Override the path with
    ``ACCOUNTS_META_PATH``.
    """
    resolved = (
        Path(path)
        if path is not None
        else Path(
            os.environ.get(ACCOUNT_METADATA_PATH_ENV, "")
            or DEFAULT_ACCOUNT_METADATA_PATH
        )
    )
    try:
        raw = json.loads(resolved.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    metadata: dict[str, dict[str, str]] = {}
    for name, entry in raw.items():
        if not isinstance(name, str) or not isinstance(entry, dict):
            continue
        clean = {
            field: value
            for field in _ACCOUNT_METADATA_FIELDS
            if isinstance((value := entry.get(field)), str) and value.strip()
        }
        if clean:
            metadata[name] = clean
    return metadata


def load_accounts(spec: str | AccountSource | None = None) -> dict[str, str]:
    """Load accounts from a source spec, a source object, or the default.

    ``spec=None`` resolves through ``ACCOUNTS_SOURCE`` (default: JSON
    first — ``ACCOUNTS_JSON`` env var, then ``accounts.json`` — with
    legacy ``ACC_*`` env vars as a fallback), so existing GitHub
    Actions runs keep working unchanged.
    """
    if spec is None or isinstance(spec, str):
        return parse_account_source(spec).load()
    return spec.load()
