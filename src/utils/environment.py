"""Runtime account configuration.

Accounts are cookie strings keyed by name (``ACC_1``, ``ACC_2``, ...).
Where they come from is pluggable through :class:`AccountSource`, so the
same code runs on GitHub Actions (environment secrets), locally (a
``.env`` file) or on another CI (its native env vars) without edits:

- ``ACCOUNTS_SOURCE=env`` (default): scan ``ACC_*`` env vars.
- ``ACCOUNTS_SOURCE=dotenv``: read ``.env`` in the working directory.
- ``ACCOUNTS_SOURCE=dotenv:/path/to/accounts.env``: read that file.
- ``--accounts-from <spec>`` on the CLI overrides the env var.

Only the cookie *string* format is shared between sources; secrets never
leave this module except as the returned mapping, and callers must never
log or persist it.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Protocol

ACCOUNTS_SOURCE_ENV = "ACCOUNTS_SOURCE"
DEFAULT_DOTENV_PATH = ".env"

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
    """Build a source from a spec string: ``env`` or ``dotenv[:path]``.

    ``spec`` of ``None``/``""`` falls back to the ``ACCOUNTS_SOURCE``
    environment variable, then to ``env``.
    """
    raw = (spec or os.environ.get(ACCOUNTS_SOURCE_ENV) or "env").strip()
    kind, _, path = raw.partition(":")
    kind = kind.strip().lower()
    if kind == "env":
        return EnvAccountSource()
    if kind == "dotenv":
        return DotEnvAccountSource(path.strip() or None)
    raise ValueError(f"Unknown account source: {raw!r} (expected env|dotenv[:path])")


def load_account_metadata(
    path: str | Path | None = None,
) -> dict[str, dict[str, str]]:
    """Load optional account metadata: ``{name: {display_name, last_rotated, note}}``.

    The file holds no secrets — only human-readable notes about a cookie
    (whose it is, when it was last rotated), so a ``-100`` failure can say
    which account needs a fresh cookie and how stale it is. A missing or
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
        import json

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

    ``spec=None`` resolves through ``ACCOUNTS_SOURCE`` (default ``env``),
    so existing GitHub Actions runs keep working unchanged.
    """
    if spec is None or isinstance(spec, str):
        return parse_account_source(spec).load()
    return spec.load()
