"""Load local verification accounts without executing PowerShell or logging secrets."""

import re
from pathlib import Path

from src.models.account import Account
from src.utils.environment import get_accounts_from_env, parse_dotenv_text

DEFAULT_COOKIE_FILE = Path(__file__).resolve().parents[1] / "auth" / ".env.ps1"
DEFAULT_SH_COOKIE_FILE = Path(__file__).resolve().parents[1] / "auth" / ".env.sh"

_PS1_PATTERN = re.compile(r'\$env:(ACC_\d+)\s*=\s*"(.*?)"')


def _read_ps1(cookie_file: Path) -> dict[str, str]:
    return dict(_PS1_PATTERN.findall(cookie_file.read_text(encoding="utf-8")))


def _read_sh(cookie_file: Path) -> dict[str, str]:
    return parse_dotenv_text(cookie_file.read_text(encoding="utf-8"))


def load_live_accounts(
    cookie_file: Path = DEFAULT_COOKIE_FILE,
    sh_cookie_file: Path | None = None,
) -> list[Account]:
    """Prefer configured ACC_* values; read local fallbacks only when absent.

    The PowerShell fallback (``.env.ps1``) is tried first, then the
    bash/zsh fallback (``.env.sh``) — both are gitignored. A name present
    in more than one place is a configuration error.
    """
    cookies = get_accounts_from_env()
    fallbacks = [(cookie_file, _read_ps1)]
    sh_file = sh_cookie_file if sh_cookie_file is not None else DEFAULT_SH_COOKIE_FILE
    fallbacks.append((sh_file, _read_sh))
    if not cookies:
        for path, reader in fallbacks:
            if not path.exists():
                continue
            for name, cookie in reader(path).items():
                if name in cookies:
                    raise ValueError(f"{name}: Duplicate account configuration")
                if cookie.strip():
                    cookies[name] = cookie
    return [
        Account.from_cookie_string(name, cookie)
        for name, cookie in sorted(cookies.items())
    ]
