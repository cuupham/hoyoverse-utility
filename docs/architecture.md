# System Architecture & Flows

## Application boundary

This is a Python CLI application, run locally or by GitHub Actions. It has no web frontend, HTTP server or database. `src/api/` contains outbound HoYoLAB adapters. CLI formatting is the presentation layer.

| Responsibility | Source owner |
|---|---|
| Entry point, account fallback, scheduling independent tasks, exit status | [main.py](../src/main.py) |
| Endpoint routes, timeouts, attempt limits, shared display messages | [config.py](../src/config.py) |
| Browser fingerprint profile | [fingerprint.py](../src/fingerprint.py) |
| Immutable account/cookie representation | [account.py](../src/models/account.py) |
| Game/region metadata and derived reverse lookups | [game.py](../src/models/game.py) |
| Transport/provider/application result contracts | [results.py](../src/models/results.py) |
| HTTP/JSON transport, retries, semaphore, session isolation, provider envelope parsing | [client.py](../src/api/client.py) |
| Consistent browser headers, RPC headers, page info, sign headers/payload | [request_builder.py](../src/api/request_builder.py) |
| Check-in orchestration and response interpretation | [checkin.py](../src/api/checkin.py) |
| Cookie validation | [cookie_validation.py](../src/api/cookie_validation.py) |
| Read-only redeem-code fetch | [redeem_fetch.py](../src/api/redeem_fetch.py) |
| Game-role (UID/region) lookup | [roles.py](../src/api/roles.py) |
| Code redemption and per-region sequencing | [redeem_exchange.py](../src/api/redeem_exchange.py) |
| Short status labels for summaries | [labels.py](../src/labels.py) |
| Per-account server-set cookie jar | [cookie_jar.py](../src/cookie_jar.py) |
| Remembered redeem outcomes state | [known_outcomes.py](../src/known_outcomes.py) |
| Per-run result JSON file | [run_result.py](../src/run_result.py) |
| Provider-text sanitizing and masking | [sanitize.py](../src/sanitize.py) |
| Job summary rendering | [job_summary.py](../src/job_summary.py) |
| Runtime ACC_* discovery | [account_sources.py](../src/account_sources.py) |
| Shared timezone/clock fields | [timekeeping.py](../src/timekeeping.py) |
| Ordered report logging and execution context | [logger.py](../src/logger.py) |

Models do not import HTTP builders or generate requests. `GameInfo` holds provider identifiers; the request builder consumes it. Display labels consume structured statuses and do not infer business state from translated messages.

## Main flow

1. Read nonempty ACC_* values and parse accounts. Invalid configuration remains a run failure; healthy accounts can continue.
2. Validate cookies concurrently. Credential invalidity and validation outages have separate statuses. If no account is usable, exit with code 1 after session cleanup.
3. Run check-in and redemption-data fetching concurrently (`--mode full`, the default). With `--mode redeem-only` (evening run), skip check-in and only fetch redemption data. With `--mode checkin-only`, only check in: no code fetch, no redeem, and the remembered redeem-outcome state is neither loaded nor saved; roles are still read (display-only, a failed read is not a run failure) so the summary and result JSON can name the servers each check-in covers.
4. Redeem available codes for accounts with UIDs in matching games (skipped in `checkin-only` mode).
5. Write the per-run result JSON and job summary from the structured results.
6. Close the shared session, then return exit 0 or exit 1 according to the [error policy](error_codes.md).

## Concurrency and request lifecycle

- Check-in runs concurrently across accounts/games.
- Code discovery fetches the shared list once per game: any successful response (empty or not) stops there, and sequential account fallback happens only on fetch failure. A successful empty response remains distinct from failure.
- Role discovery uses one account-wide request per account, mapping provider game/region identifiers through derived lookups.
- Accounts and games can redeem concurrently. Regions within one account/game and codes within a region run sequentially, retaining the configured delay between codes.
- Rejection of one code never suppresses another code or region. No undocumented global-expiry cache exists.
- Request permits are shared within the active event loop and reset when a different loop is used. Jitter and retry backoff occur outside the semaphore.
- Requests run through curl_cffi impersonating Chrome (TLS/HTTP2 fingerprint, version locked to the User-Agent). Each request uses a fresh AsyncSession so response cookies cannot cross accounts; each request supplies its account cookie explicitly.
- Safe GET/HEAD reads have bounded attempts. Sign POST and mutating redeem GET use one attempt. Ambiguous sign responses use an info read, never another POST.

## Chrome fingerprint upgrades

The impersonation target and every version-bearing header are locked together in `src/fingerprint.py` (`IMPERSONATE_TARGET`, `CHROME_VERSION`, `SEC_CH_UA`). Only move to a target whose curl_cffi preset is Windows desktop: some newer targets are macOS presets (chrome150/chrome154) and would mismatch the declared Windows profile. Dependabot proposes pip and GitHub Actions bumps weekly and never auto-merges; CI runs `scripts/check_fingerprint.py`, which probes newer presets' platforms locally and warns (without failing) when a newer Windows target exists. To upgrade: review the Dependabot PR, check the newest Windows target, bump the three constants together in one commit with the preset's exact `sec-ch-ua` brand list, keep the version-lock tests green, merge, and let the next scheduled check-in be the live confirmation. Do not bump the library alone while leaving the constants behind, and do not chase a newer macOS preset.

## Single sources of truth

Game metadata, region values and per-game endpoint URLs live in `src/games.json`, loaded and validated by `game.py`; reverse mappings derive from them. Shared endpoints (cookie check, CDKey/UID fetch) live in `config.py`. Browser headers are generated once from a Windows desktop Chrome profile that agrees with RPC system fields and client hints. `parse_provider_envelope()` alone validates provider envelopes; endpoint wrappers validate their own inner payloads.

Runtime dependencies are pinned in [requirements.txt](../requirements.txt). [requirements-dev.txt](../requirements-dev.txt) references that manifest and adds testing/quality tools. [pyproject.toml](../pyproject.toml) owns format, lint and strict source typing settings. The [CI workflow](../.github/workflows/ci.yml) checks Python 3.11 and 3.13.

## Local verification tools and privacy

[tests/support/accounts.py](../tests/support/accounts.py) is the shared live-test/debug loader. It prefers ACC_* environment values and lazily reads `tests/auth/.env.ps1` / `tests/auth/.env.sh` only when no values are configured. It parses declarations without executing them. Invalid configured credentials fail explicitly.

Default mocked tests do not load credentials. Live API health tests and the diagnostic script perform read operations only. Diagnostics use production wrappers and show account aliases, game/region names and check-in state; they do not print cookies, raw account IDs, nicknames or UIDs. Do not commit credential files or share private credentials in logs/issues.

The [daily workflow](../.github/workflows/daily-check-in.yml) explicitly exposes ACC_1 through ACC_5. Local environment discovery supports all nonempty ACC_* names. Workflow manifests, not copied documentation snippets, own the executable configuration. Its redeem-state cache restore uses a per-run unique key with a branch-scoped prefix fallback, so the newest saved state is restored and a stale exact-key entry can never shadow newer saves; the explicit save step is the only saver.
