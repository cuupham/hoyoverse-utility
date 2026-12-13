"""Centralized configuration - Tất cả constants và settings"""

# ==================== COMMON HEADERS ====================
COMMON_HEADERS = {
    "accept": "application/json, text/plain, */*",
    "accept-language": "en-US,en;q=0.9,vi-VN;q=0.8,vi;q=0.7",
    "dnt": "1",
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "same-site",
    "priority": "u=1, i",
}

# ==================== ORIGINS ====================
ORIGINS = {
    "hoyolab": {
        "origin": "https://www.hoyolab.com",
        "referer": "https://www.hoyolab.com/",
    },
    "act_hoyolab": {
        "origin": "https://act.hoyolab.com",
        "referer": "https://act.hoyolab.com/",
    },
}


# ==================== API URLs ====================
# Only endpoints shared by every game live here. Per-game endpoints
# (check-in info/sign, redeem) live with the game in src/games.json and
# are read off GameInfo — see src/models/game.py. That keeps one source
# of truth per game and makes a missing URL a loud registry error at
# import time instead of a KeyError mid-run.
URLS: dict[str, str] = {
    # Cookie validation
    "check_cookie": "https://bbs-api-os.hoyolab.com/community/misc/wapi/account/user_brief_info",
    # CDKeys
    "fetch_cdkeys": "https://bbs-api-os.hoyolab.com/community/painter/wapi/circle/channel/guide/material",
    # UID
    "fetch_uid": "https://api-account-os.hoyolab.com/binding/api/getUserGameRolesByLtoken",
}

# ==================== SETTINGS ====================
SEMAPHORE_LIMIT = 20  # Max concurrent requests
REDEEM_DELAY_SECONDS = (
    7  # Seconds between redeem codes (provider cooldown ~5s + margin)
)
REQUEST_TIMEOUT_SECONDS = 30  # Maximum timeout for an individual attempt
# Floor timeout per attempt (prevent premature timeouts)
MIN_ATTEMPT_TIMEOUT_SECONDS = 15
CONNECT_TIMEOUT_SECONDS = 10  # Connection timeout
MAX_ATTEMPTS = 3  # Total attempts, including the initial request
RATE_LIMIT_DELAY_SECONDS = 5  # Seconds to wait when rate limited (429)
REDEEM_MAX_COOLDOWN_SECONDS = (
    300  # Cap on a provider-advised redeem cooldown (Retry-After)
)
DEFAULT_TIMEZONE = "Asia/Ho_Chi_Minh"  # IANA standard (Asia/Saigon is deprecated)

# Connection pool (client session)
CONNECTOR_LIMIT = 30
CONNECTOR_LIMIT_PER_HOST = 10

# ==================== RPC HEADER VALUES (single source - dùng trong request_builder) ====================
RPC_LANGUAGE = "en-us"
RPC_CLIENT_TYPE = "4"
RPC_SYS_VERSION = "Windows NT 10.0"
RPC_SHOW_TRANSLATED = "false"
# Page names used by the request builder
PAGE_NAME_HOME_GAME = "HomeGamePage"
PAGE_NAME_HOME = "HomePage"
# Lang param cho redeem API (khác RPC_LANGUAGE)
REDEEM_LANG = "en"

# ==================== PROVIDER RETCODES ====================
RETCODE_INVALID_CREDENTIALS = -100
RETCODE_NO_CHARACTER = -10002
RETCODE_ALREADY_SIGNED = -5003
# Redeem rejections that are known, stable outcomes for a given
# (account, game, region[, code]) and must not fail an otherwise healthy
# run: -2017 the UID already redeemed this code, -2011 the character on
# that server is below the required rank. Any other provider rejection
# (e.g. -2016, -2001, -2003) is still a run failure: it may mean the
# fetched code list is stale or the provider changed behaviour.
RETCODE_REDEEM_ALREADY_USED = -2017
RETCODE_REDEEM_RANK_REQUIREMENT = -2011
KNOWN_NON_FATAL_REDEEM_RETCODES = frozenset(
    {RETCODE_REDEEM_ALREADY_USED, RETCODE_REDEEM_RANK_REQUIREMENT}
)

# x-rpc-app_version cố tình KHÔNG gửi cho cookie check (user_brief_info): đã
# verify trên account thật, header này không ảnh hưởng kết quả.

# ==================== SYSTEM_MESSAGES ====================
SYSTEM_MESSAGES = {
    "REQUEST_FAILED": "Request failed",
    "REDEEM_SUCCESS": "Thành công",
    "REDEEM_SKIPPED_KNOWN": "Đã bỏ qua (lỗi đã biết)",
    "REDEEM_SKIPPED_REDEEMED": "Đã bỏ qua (đã redeem thành công)",
    "REDEEM_OUTCOME_UNKNOWN": "Chưa xác định",
    "REDEEM_UNKNOWN_REGION": "Unknown region: {region_code}",
    "CHECKIN_SUCCESS": "Điểm danh thành công",
    "CHECKIN_ALREADY": "Đã điểm danh trước đó",
    "CHECKIN_CHALLENGE": "Cần xác minh trên trang điểm danh HoYoLAB",
    "VALIDATION_ALL_FAILED": "Không thể xác thực account nào; xem lỗi từng account.",
    "VALIDATION_NONE_FOUND": "Không tìm thấy account nào trong environment variables!",
    "VALIDATION_NONE_VALID": "Không có account nào hợp lệ để tiếp tục!",
    "REDEEM_NO_ELIGIBLE": "Không có account nào có UID cho game đang có code",
    "SYSTEM_NO_CODES": "Không có codes",
    "SYSTEM_NO_UIDS": "Không có UID nào",
    # Display: two-space gap separates a section name from its inline detail
    "HEADER": "HOYOLAB AUTO TOOL · {time} · trace {trace}",
    "SECTION_ACCOUNTS": "ACCOUNTS  {valid}/{total} hợp lệ",
    "SECTION_CHECKIN": "CHECK-IN",
    "SECTION_REDEEM": "REDEEM",
    "REDEEM_NONE": "REDEEM  không có code mới",
    "REDEEM_FETCH_FAILED": "REDEEM  không lấy được dữ liệu (xem LỖI)",
    "LABEL_UIDS": "UIDs:",
    "FAILURE_SCOPE": "LỖI",
    "RESULT_LINE": "KẾT QUẢ  {verdict} · {ok} điểm danh · {skipped} chưa tạo nhân vật · {errors} lỗi · {seconds:.1f}s",
    "ERR_NETWORK": "Network connection failed",
    "ERR_TIMEOUT": "Request timed out",
    "ERR_INVALID_JSON": "Response not JSON",
    "ERR_INVALID_RESPONSE": "Unexpected API response structure",
    "ERR_UNKNOWN_SECURE": "Request failed (details hidden for security)",
}

# ==================== STATUS LABELS ====================
STATUS_ERROR = "LỖI"
STATUS_UNVERIFIED = "CHƯA XÁC MINH"  # cookie check failed transiently
VERDICT_OK = "THÀNH CÔNG"
VERDICT_FAILED = "THẤT BẠI"

# Check-in status -> (table cell, job summary icon)
CHECKIN_LABELS = {
    "claimed": ("Ngày {day}", "✅"),
    "already_claimed": ("Đã điểm danh", "✅"),
    "no_character": ("Chưa tạo nhân vật", "➖"),
    "challenge": ("Cần xác minh", "❌"),
    "failed": (STATUS_ERROR, "❌"),
}
