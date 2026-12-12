"""Shared JSON serialization and browser fallback constants."""

# TLS/HTTP2 impersonation target and every version-bearing header MUST
# stay in sync: a Chrome 150 ClientHello under another User-Agent is
# itself a fingerprint mismatch. Bump all together with curl_cffi.
CHROME_VERSION = "150"
IMPERSONATE_TARGET = "chrome150"
DEFAULT_CHROME_VERSION = CHROME_VERSION

# Compact JSON shared by page-info and source-info request fields.
JSON_SEPARATORS = (",", ":")
