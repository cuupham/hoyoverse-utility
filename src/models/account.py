"""Account model - Đại diện cho một tài khoản HoYoLab"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from src.utils.cookie_jar import SessionCookieJar

# Required keys để đảm bảo cookie hoạt động
REQUIRED_COOKIE_KEYS = ["_MHYUUID", "_HYVUUID", "cookie_token_v2", "account_id_v2"]

# The only cookies ever sent from the copied secret snapshot, in
# canonical order (same set the Mimo client sends: six HoYoLAB core
# cookies plus the two device uuids). Everything else in the copied
# header -- analytics, login-platform state, the timestamp-bound
# DEVICEFP trio -- stays in the secret store and never leaves it.
COOKIE_WHITELIST = (
    "ltoken_v2",
    "ltmid_v2",
    "ltuid_v2",
    "cookie_token_v2",
    "account_mid_v2",
    "account_id_v2",
    "_MHYUUID",
    "_HYVUUID",
)


@dataclass(frozen=True)
class Account:
    """Account snapshot plus its in-run cookie jar.

    The snapshot (name + parsed cookies) is immutable: frozen attributes
    plus a MappingProxyType. The raw copied header is not retained; only
    the parsed mapping is kept, and requests send the whitelisted subset.
    The jar is the one deliberately mutable part, scoped to this account
    for a single run.
    """

    name: str
    cookies: Mapping[str, str] = field(
        default_factory=lambda: MappingProxyType({}), repr=False
    )
    # Server-set cookies for this account only, absorbed during the
    # run (see src/utils/cookie_jar.py). Mutable by design; excluded
    # from equality/repr so Account identity stays the secret snapshot.
    cookie_jar: SessionCookieJar = field(
        default_factory=SessionCookieJar, repr=False, compare=False
    )

    @classmethod
    def from_cookie_string(cls, name: str, cookie_str: str) -> "Account":
        """Parse cookie string thành Account object.

        Raises:
            ValueError: Nếu cookie rỗng hoặc thiếu required keys.
        """
        if not cookie_str or not cookie_str.strip():
            raise ValueError(f"{name}: Cookie string is empty")

        # Parse cookie string
        cookies: dict[str, str] = {}
        for pair in cookie_str.split(";"):
            pair = pair.strip()
            if "=" in pair:
                key, value = pair.split("=", 1)
                key, value = key.strip(), value.strip()
                if key in REQUIRED_COOKIE_KEYS and cookies.get(key, value) != value:
                    raise ValueError(f"{name}: Conflicting cookie key: {key}")
                cookies[key] = value

        # Kiểm tra required keys
        missing = [k for k in REQUIRED_COOKIE_KEYS if not cookies.get(k)]
        if missing:
            raise ValueError(f"{name}: Missing required cookies: {missing}")

        return cls(name=name, cookies=MappingProxyType(cookies))

    @property
    def filtered_cookie_header(self) -> str:
        """Whitelisted cookies only, canonical order, for requests.

        Server-set cookies overlay this via the account jar in
        request_json; the raw copied header is never sent as-is.
        """
        return "; ".join(
            f"{name}={self.cookies[name]}"
            for name in COOKIE_WHITELIST
            if self.cookies.get(name)
        )

    @property
    def mhy_uuid(self) -> str:
        """Trả về _MHYUUID cho x-rpc-device_id"""
        return self.cookies.get("_MHYUUID", "")
