"""Account model - Đại diện cho một tài khoản HoYoLab"""

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Mapping

from src.utils.cookie_jar import SessionCookieJar

# Required keys để đảm bảo cookie hoạt động
REQUIRED_COOKIE_KEYS = ["_MHYUUID", "_HYVUUID", "cookie_token_v2", "account_id_v2"]


@dataclass(frozen=True)
class Account:
    """Account dataclass - truly immutable, thread-safe.

    cookies sử dụng MappingProxyType để đảm bảo immutability hoàn toàn,
    vì frozen=True chỉ ngăn reassign attribute, không ngăn mutate dict.
    """

    name: str
    cookie_str: str = field(repr=False)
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

        return cls(name=name, cookie_str=cookie_str, cookies=MappingProxyType(cookies))

    @property
    def mhy_uuid(self) -> str:
        """Trả về _MHYUUID cho x-rpc-device_id"""
        return self.cookies.get("_MHYUUID", "")
