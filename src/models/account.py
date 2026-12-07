"""Account model - Đại diện cho một tài khoản HoYoLab"""

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Mapping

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

    @classmethod
    def _parse_cookie_pairs(cls, cookie_str: str, label: str) -> dict[str, str]:
        """Split a cookie string into ``{key: value}`` pairs.

        ``label`` is only used in error messages (an account name, or a
        position such as ``ACCOUNTS_JSON[2]`` when the account has no
        name yet). Raises ``ValueError`` on an empty string or a
        conflicting required key.
        """
        if not cookie_str or not cookie_str.strip():
            raise ValueError(f"{label}: Cookie string is empty")

        cookies: dict[str, str] = {}
        for pair in cookie_str.split(";"):
            pair = pair.strip()
            if "=" in pair:
                key, value = pair.split("=", 1)
                key, value = key.strip(), value.strip()
                if key in REQUIRED_COOKIE_KEYS and cookies.get(key, value) != value:
                    raise ValueError(f"{label}: Conflicting cookie key: {key}")
                cookies[key] = value
        return cookies

    @classmethod
    def from_cookie_string(cls, name: str, cookie_str: str) -> "Account":
        """Parse cookie string thành Account object.

        Raises:
            ValueError: Nếu cookie rỗng hoặc thiếu required keys.
        """
        cookies = cls._parse_cookie_pairs(cookie_str, name)

        # Kiểm tra required keys
        missing = [k for k in REQUIRED_COOKIE_KEYS if not cookies.get(k)]
        if missing:
            raise ValueError(f"{name}: Missing required cookies: {missing}")

        return cls(name=name, cookie_str=cookie_str, cookies=MappingProxyType(cookies))

    @classmethod
    def from_cookie_string_auto(
        cls, cookie_str: str, label: str = "cookie"
    ) -> "Account":
        """Parse cookie string thành Account object, tự sinh tên.

        The name is ``account-<account_id_v2>`` — the id is already in
        every valid cookie, so accounts need no human-given name at all.
        ``label`` names the cookie in error messages (e.g. its position
        in the JSON list); it is only used when the id itself cannot be
        read. Raises ``ValueError`` on an empty string, a missing
        ``account_id_v2``, or any other missing required key.
        """
        cookies = cls._parse_cookie_pairs(cookie_str, label)
        account_id = cookies.get("account_id_v2", "").strip()
        if not account_id:
            raise ValueError(f"{label}: Missing required cookies: ['account_id_v2']")
        name = f"account-{account_id}"
        missing = [k for k in REQUIRED_COOKIE_KEYS if not cookies.get(k)]
        if missing:
            raise ValueError(f"{name}: Missing required cookies: {missing}")
        return cls(name=name, cookie_str=cookie_str, cookies=MappingProxyType(cookies))

    @property
    def mhy_uuid(self) -> str:
        """Trả về _MHYUUID cho x-rpc-device_id"""
        return self.cookies.get("_MHYUUID", "")
