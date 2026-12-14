"""Browser fingerprint profile and shared JSON serialization.

Boundary: fingerprint/version-locked values live here; operational
settings, messages and provider codes live in src/config.py.
"""

# TLS/HTTP2 impersonation target and every version-bearing header MUST
# stay in sync: a Chrome 152 ClientHello under another User-Agent is
# itself a fingerprint mismatch. Bump all together with curl_cffi,
# and only to a target whose preset is Windows desktop: some newer
# targets are macOS presets (chrome150/chrome154), which mismatch
# the Windows profile declared below. scripts/check_fingerprint.py
# probes preset platforms in CI and warns about newer Windows
# targets. Upgrade procedure: requirements/architecture.md,
# "Chrome fingerprint upgrades".
CHROME_VERSION = "152"
IMPERSONATE_TARGET = f"chrome{CHROME_VERSION}"
# Exact brand list curl_cffi's chrome152 preset sends. Brand names
# and order change between Chrome versions, so this is a literal:
# bumping CHROME_VERSION without updating it fails the version-lock
# test instead of silently sending a mismatched brand list.
SEC_CH_UA = '"Chromium";v="152", "Not?A_Brand";v="24", "Google Chrome";v="152"'

# Compact JSON shared by page-info and source-info request fields.
JSON_SEPARATORS = (",", ":")
