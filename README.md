# HoYoLab Auto Tool

Automated daily check-in & redeem codes for **Genshin Impact**, **Honkai: Star Rail** and **Zenless Zone Zero** — free, multi-account, runs entirely in GitHub Actions.

> ⚠️ **Disclaimer:** This is a personal-use automation tool. Automating game actions may violate the HoYoverse Terms of Service — use at your own risk.

<p align="center">
  <img src="assets/actions-run.png" alt="Real GitHub Actions run showing the check-in matrix and redeem results" width="720">
</p>

If this saves you time, a ⭐ star helps others find it.

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Code style: black](https://img.shields.io/badge/code%20style-black-000000.svg)](https://github.com/psf/black)

## Why this tool

- **Bounded async engine** — check-in and read-only fetches use the shared semaphore; redemption preserves sequential code/region order
- **Multi-account, no names to manage** — paste cookie strings into one `ACCOUNTS_JSON` secret and you're done; each account is identified by the `account_id_v2` already inside its cookie
- **All 3 games, including Zenless Zone Zero** — some older helpers never added ZZZ
- **Fork-and-forget** — zero local runtime; GitHub Actions runs it daily
- **Tested** — unit + integration suite with a CI coverage gate on every push

The best-known helper in this niche (`y1ndan/genshin-impact-helper`) was removed from GitHub, leaving fewer maintained options — this project aims to fill that gap with a modern, tested codebase.

| | This tool | Typical older helper | Manual |
|---|---|---|---|
| Games incl. ZZZ | ✅ | varies | — |
| Multi-account | ✅ one JSON secret, no names | config file | — |
| Bounded async requests | ✅ semaphore | varies | — |
| Setup effort | fork + secrets | fork + config edit | daily login |

## Quick Start

1. **Fork** this repository (top-right on GitHub).
2. **Copy your HoYoLAB cookie:**
   1. Log in at [HoYoLab](https://www.hoyolab.com), open avatar → *Personal Homepage*
   2. DevTools (F12) → *Network* tab → find request `getGameRecordCard?uid=...`
   3. Copy the full `Cookie:` header value
3. **Set up the live environment.** In your fork, open *Settings* → *Environments* and create `live`. Under *Deployment branches and tags*, allow only the default branch (normally `main`). Add **one** environment secret named `ACCOUNTS_JSON` whose value is a JSON list of cookie strings, e.g. `["<cookie 1>", "<cookie 2>"]`. If you previously added per-account secrets (`ACC_1` …), remove those copies after verifying the new secret works.
4. **Enable workflows:** GitHub disables workflows on a fresh fork. Open the *Actions* tab and click *I understand my workflows, go ahead and enable them*.
5. **Run:** *Actions* → *Daily Check-in* → *Run workflow* on the default branch. The workflow is scheduled for **04:45 (UTC+7)** each day.
6. **Check the report tables** in the run log — done in seconds.

> ⏰ **Keep the schedule alive:** GitHub automatically disables scheduled workflows after 60 days without repository activity, and scheduled runs may start hours late, or not run at all on a given day — observed starts have drifted by hours from the 04:45 target, and some UTC dates have no scheduled run. If the daily run stops appearing, re-enable it under *Actions* → *Daily Check-in* → *Enable workflow* (a manual run or any commit also resets the timer). A failed run emails you through GitHub's normal notifications, so leave *Settings → Notifications → Actions* on.

> 🔐 Your cookie lives only in encrypted [GitHub Secrets](https://docs.github.com/en/actions/security-guides/using-secrets-in-github-actions) and is sent exclusively to official HoYoLAB API endpoints. Never paste cookies into issues or logs.

## Where accounts and results live

| Where you run it | Where the cookies live | Where the results go |
|---|---|---|
| GitHub Actions (this repo) | One environment secret `ACCOUNTS_JSON` (a JSON list of cookie strings) in the `live` environment | `results/<timestamp>.json` uploaded as a run artifact; the job summary renders the same data |
| Local / VPS | A gitignored `accounts.json` file (mode 0600; copy `accounts.json.example` and replace the strings) or the `ACCOUNTS_JSON` env var with the same JSON | `results/<timestamp>.json` in the working directory |
| Another CI | That CI's native secret/env var named `ACCOUNTS_JSON`, same JSON list | `results/<timestamp>.json`; set `RESULTS_DIR` to change the folder |
| An app / website showing results | — (it never touches cookies) | It reads only the `results/*.json` file; no secret is ever written there |

### Adding, rotating, or removing an account

Accounts have no name and no number: each cookie is identified by the `account_id_v2` inside it, shown in logs and results as `account-<account_id_v2>`.

- **Add:** append one cookie string to the JSON list and sync it — locally just edit `accounts.json`; on GitHub Actions, save the list to `accounts.json` and run `gh secret set ACCOUNTS_JSON --body-file accounts.json`. No code, workflow, or PR change is needed.
- **Rotate (cookie expired, `-100`):** the run log and result file name the account id; replace that one string in the list and sync it the same way.
- **Remove:** delete that string from the list and sync.
- **Local legacy setups still work:** if neither `ACCOUNTS_JSON` nor `accounts.json` is present, the loader falls back to the old `ACC_*` env vars (or a `.env` file with `ACCOUNTS_SOURCE=dotenv`). The one-time helper `scripts/migrate_accounts.py` reads `ACC_*` from the environment and prints the JSON list — it never calls `gh` or writes a file:
  ```bash
  python scripts/migrate_accounts.py > accounts.json
  chmod 600 accounts.json
  gh secret set ACCOUNTS_JSON --body-file accounts.json
  ```

> ⚠️ **First run after migrating:** the known-failure list (`state/redeem-known-failures.json`) is keyed by account name, and names change from `ACC_1`… to `account-<account_id_v2>`. On the first run after migrating, already-known rejections (`-2017` already used, `-2011` rank requirement) are tried once more and then remembered again under the new name. Later runs skip them as before.

Known redeem failures (`-2017` already used, `-2011` rank requirement) are remembered in `state/redeem-known-failures.json` — gitignored locally, stored in the GitHub Actions cache on CI — so a repeat attempt is skipped instead of re-called and re-failed. See [error_codes.md](requirements/error_codes.md) for which retcodes are remembered and for how long.

| Game | Check-in | Redeem |
|------|----------|--------|
| Genshin Impact | ✅ | ✅ |
| Honkai: Star Rail | ✅ | ✅ |
| Zenless Zone Zero | ✅ | ✅ |

## Adding a game

All game metadata lives in one data file, [`src/games.json`](src/games.json) — identifiers (`code`, `game_id`, `act_id`, `game_biz`, `sign_game`), the three endpoint URLs, the region map, and the sign variant (`sign_lang_in_query`: Genshin sends `lang` in the query string, Star Rail/ZZZ send it in the body).

1. Add one entry to `src/games.json` (copy an existing entry; every field is required except `page_type` and `sign_lang_in_query`).
2. Add one member line to the `Game` enum in [`src/models/game.py`](src/models/game.py) — mypy strict needs members it can see, so the enum itself is not built dynamically. No other `src/` change is needed.
3. Add a case to `tests/unit/test_game_registry.py` for the new game.

Removing a game is the reverse: delete its JSON entry and its enum member. A bad entry fails at import with the game and field named (`ValueError`), never with a `KeyError` mid-run. The loader is `load_game_registry()` in `src/models/game.py`; set `GAMES_FILE` to load a different registry file.

Limits: this only covers games that share the same check-in/sign/redeem API shape. A game with a different sign flow or API needs code in `src/api/request_builder.py` / the API adapters, not just a JSON entry.

## Account notes and cookie rotation

Cookies have no expiry date written in them, so rotation is manual: replace the cookie string in `ACCOUNTS_JSON` / `accounts.json` (see above) and update the date. Notes are optional — accounts have no human name by default. If you want a note (e.g. whose cookie it is), copy `accounts.meta.json.example` to `accounts.meta.json` (gitignored) and fill in `display_name` and `last_rotated`, keyed by the account name `account-<account_id_v2>`. The file holds **no secrets** — only human-readable notes. When a cookie check returns `-100`, the run logs `account-<id> · cookie hết hạn, cần lấy lại (display name · đổi cookie lần cuối YYYY-MM-DD)` when a note exists, otherwise just `account-<id> · cookie hết hạn, cần lấy lại`.

A real secret manager / vault (1Password, Doppler, Vault) with automatic rotation is deliberately **not** built in: it only pays off when running for other people or with more than ~10 accounts. Until then, the single `ACCOUNTS_JSON` secret / a mode-0600 `accounts.json` file plus `accounts.meta.json` is the documented setup.

## Example output

<details>
<summary>Example run log (click to expand; statuses translated from runtime Vietnamese)</summary>

```
HOYOLAB AUTO TOOL · 2026-10-16 22:46:20 · trace c1d21ecb

ACCOUNTS  2/2 valid
  account-111111111  a****@example.com
  account-222222222  b****@example.com

CHECK-IN
  Account            GI                 HSR                ZZZ
  account-111111111  Day 15             Already claimed    Already claimed
  account-222222222  Already claimed    Already claimed    No character yet

REDEEM
  Genshin Impact: 3 codes [ABC, DEF, XYZ]
UIDs:
  account-111111111: Genshin Impact(asia)
  account-222222222: Genshin Impact(asia, usa)

[Genshin Impact]
Account            Region  ABC         DEF         XYZ
account-111111111  asia    Success     Success     ERROR [-2017] Provider message
account-222222222  asia    Success     Success     ERROR [-2017] Provider message
                   usa     Success     Success     ERROR [-2017] Provider message

RESULT  SUCCESS · 5 checked in · 1 no character yet · 0 errors · 4.2s
```

</details>

On GitHub Actions each run also publishes the check-in table to the job summary, and failures appear as workflow annotations.

## How it works

```mermaid
flowchart TD
    A[🚀 Start] --> B[📖 Read ACCOUNTS_JSON]
    B --> C{Accounts found?}
    C -->|No| X[❌ Exit]
    C -->|Yes| D[✅ Validate Cookies]
    D --> E{Valid?}
    E -->|No| Y[❌ Report Error]
    E -->|Yes| F[⚡ Parallelize]

    F --> G1[🎁 Check-in]
    F --> G2[🔑 Fetch CDKeys]
    F --> G3[🔑 Fetch UIDs]

    G1 --> H[📊 Collect Results]
    G2 --> H
    G3 --> H

    H --> I[📋 Display Report]
    I --> J[✅ Done]
```

## Advanced configuration

<details>
<summary>Environment variables & tuning</summary>

| Variable | Description | Default |
|----------|-------------|---------|
| `ACCOUNTS_JSON` | JSON list of cookie strings (one GitHub secret / env var); a `{"cookies": [...]}` object is also accepted | — (falls back to `accounts.json`, then legacy `ACC_*`) |
| `ACCOUNTS_SOURCE` | Where accounts come from: `json`, `json:/path/to/accounts.json`, `env`, `dotenv`, or `dotenv:/path/to/.env` (CLI flag `--accounts-from` overrides it). Unset: JSON first, legacy `ACC_*` as fallback | `json` |
| `ACCOUNTS_META_PATH` | Optional secret-free account notes file (`display_name`, `last_rotated`), keyed by `account-<account_id_v2>` — see `accounts.meta.json.example` | `accounts.meta.json` |
| `GAMES_FILE` | Registry file `load_game_registry()` reads instead of `src/games.json` (tests; must still contain every `Game` member) | `src/games.json` |
| `RESULTS_DIR` | Folder for the per-run JSON result file | `results` |
| `KNOWN_FAILURES_FILE` | Path of the known redeem-failure state file | `state/redeem-known-failures.json` |
| `DEBUG` | Enable debug-level logging | `""` |

Runtime settings and defaults are owned by [`src/config.py`](src/config.py):

- `SEMAPHORE_LIMIT` and connector limits bound concurrency.
- `REDEEM_DELAY_SECONDS` is the minimum delay between codes in a region; a provider-advised cooldown (`Retry-After` after an HTTP 429) can extend the wait, and it carries over across regions and games of the same account.
- `REDEEM_MAX_COOLDOWN_SECONDS` caps that provider-advised cooldown so a runaway value cannot stall the run.
- `MAX_ATTEMPTS` includes the initial request; it is not an additional retry count.
- `REQUEST_TIMEOUT_SECONDS`, `MIN_ATTEMPT_TIMEOUT_SECONDS` and `CONNECT_TIMEOUT_SECONDS` bound each attempt. Backoff and later attempts can make the complete operation take longer.
- `RATE_LIMIT_DELAY_SECONDS` supplies the default HTTP 429 backoff.


</details>

<details>
<summary>Troubleshooting</summary>

**Invalid cookie**
```
[✗] account-111111111: Missing required cookies: ['account_id_v2']
```
Re-grab the cookie from HoYoLab and make sure it contains `_MHYUUID`, `_HYVUUID`, `cookie_token_v2`, `account_id_v2`.

**No accounts found**
```
[SYSTEM] No accounts found in environment variables!
```
Check that the `ACCOUNTS_JSON` secret exists in the `live` environment and holds a JSON list of cookie strings, then re-run the workflow manually.

**Rate limited (429)**
Wait and re-run later; reduce account count if it persists; limits reset after ~24 h.

**A code fails**
The report keeps the provider message and retcode for that code and region. Numeric HoYoLAB retcodes are not interpreted as permanent expiry or region ineligibility. New codes arrive via livestreams/events.

</details>

<details>
<summary>Project structure</summary>

```
hoyoverse-utility/
├── .github/workflows/
│   ├── daily-check-in.yml     # Daily-run workflow
│   └── ci.yml                 # CI: format, lint, types, tests + coverage gate
├── src/
│   ├── main.py                # Entry point / orchestration
│   ├── config.py              # Central config
│   ├── constants.py           # Shared constants
│   ├── api/
│   │   ├── client.py          # JSON transport + provider-envelope parsing
│   │   ├── request_builder.py # Browser/RPC headers and game-specific requests
│   │   ├── checkin.py         # Check-in APIs
│   │   ├── redeem_fetch.py    # CDKey & UID fetching (read-only)
│   │   └── redeem_exchange.py # Code redemption (write)
│   ├── models/                # Immutable metadata and results.py contracts
│   └── utils/                 # CLI display, environment, timekeeping, logging
├── tests/                     # Unit + integration + API-health suites
├── requirements/              # SPEC & architecture docs
└── pytest.ini
```

</details>

## Local development

```bash
git clone https://github.com/cuupham/hoyoverse-utility.git
cd hoyoverse-utility

python -m venv .venv
.\.venv\Scripts\activate        # Windows
# source .venv/bin/activate     # Linux/Mac

pip install -r requirements.txt

# Optional: run against real accounts locally
# Linux/Mac: copy tests/auth/cookies.env.example -> tests/auth/.env.sh, fill in cookies,
#            then: set -a; . tests/auth/.env.sh; set +a   (and skip the .ps1 line below)
# Windows:   copy tests/auth/cookies.ps1.example -> tests/auth/.env.ps1, fill in cookies
.\tests\auth\.env.ps1
python -m src.main

# Tests (mock data, no cookie needed)
pip install -r requirements-dev.txt
python -m black --check src tests
python -m ruff check src tests
python -m mypy src
python -m pytest tests/unit tests/integration --cov=src --cov-report=term-missing --cov-fail-under=95

# Live read-only API health tests (need real cookies: ACCOUNTS_JSON env var, accounts.json, or tests/auth/.env.ps1; no sign/redeem writes)
python -m pytest tests/api_health -m live -v
```

This repository is a CLI application. `src/api/` contains outbound HoYoLAB clients; it does not host a web API or frontend. See the [architecture](requirements/architecture.md) for module ownership.

A run exits with code 1 for account-validation failures, unrecovered fetch errors, check-in failures/challenges, redemption transport/schema errors, unconfirmed check-in/redeem outcomes, or other provider-level redemption rejections (expired/invalid codes, dead credentials, or a rejection with no retcode). Having no eligible code/game/UID combination anywhere in the run is only logged, not a failure. Healthy independent work finishes first. A known no-character result remains reported without failing an otherwise healthy run, as do the known redemption rejections `-2017` (already used) and `-2011` (rank requirement) — they are reported in the log, job summary and `results/*.json`, and may be skipped entirely from the known-failure list on later runs. Cookie-check outages are reported separately from invalid credentials.

The optional read-only diagnostic uses the same credential loader and production wrappers, without printing account IDs or UIDs:

```bash
python tests/scripts/debug_checkin_info.py --help
# With real credentials, reads only; never signs in or redeems:
python tests/scripts/debug_checkin_info.py
```

See [CONTRIBUTING.md](CONTRIBUTING.md) before opening a PR.

## FAQ

<details>
<summary><b>Is my cookie safe?</b></summary>

It's stored in GitHub's encrypted Secrets service, injected only into your own workflow runs, and transmitted only to official HoYoLAB endpoints. Run logs mask emails (`a****@example.com`). Still, treat cookies like passwords: rotate them periodically and never commit them.
</details>

<details>
<summary><b>Will I get banned?</b></summary>

Honestly — maybe. Automating check-ins/redeems sits in a gray zone of the HoYoverse Terms of Service. Many people have used such tools without issues, but there is no guarantee, and HoYoverse could tighten enforcement at any time. Use it on accounts you're willing to risk.
</details>

<details>
<summary><b>How is this different from other helpers?</b></summary>

See the comparison table above: native multi-account via secrets (no config editing), bounded async reads, sequential redemption ordering, and ZZZ support out of the box — plus a tested, CI-gated codebase.
</details>

<details>
<summary><b>HoYo changed something and it broke!</b></summary>

HoYoLAB APIs change without notice. Check [Issues](../../issues) for existing reports, and open one if new — include the failing workflow log (with cookies removed).
</details>

## License

[MIT](LICENSE) — personal use at your own risk.

---

<p align="center">Made with ❤️ for Travelers, Trailblazers & Proxies</p>
