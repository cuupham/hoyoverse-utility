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
- **Multi-account native** — add `ACC_1` … `ACC_4` secrets and you're done; no config files to edit
- **All 3 games, including Zenless Zone Zero** — some older helpers never added ZZZ
- **Fork-and-forget** — zero local runtime; GitHub Actions runs it daily
- **Tested** — unit + integration suite with a CI coverage gate on pushes to `main` and pull requests touching code, tests or workflows

The best-known helper in this niche (`y1ndan/genshin-impact-helper`) was removed from GitHub, leaving fewer maintained options — this project aims to fill that gap with a modern, tested codebase.

| | This tool | Typical older helper | Manual |
|---|---|---|---|
| Games incl. ZZZ | ✅ | varies | — |
| Multi-account | ✅ native `ACC_*` | config file | — |
| Bounded async requests | ✅ semaphore | varies | — |
| Setup effort | fork + secrets | fork + config edit | daily login |

## Quick Start

1. **Fork** this repository (top-right on GitHub).
2. **Copy your HoYoLAB cookie:**
   1. Log in at [HoYoLab](https://www.hoyolab.com), open avatar → *Personal Homepage*
   2. DevTools (F12) → *Network* tab → find request `getGameRecordCard?uid=...`
   3. Copy the full `Cookie:` header value
3. **Set up the live environment.** In your fork, open *Settings* → *Environments* and create `live`. Under *Deployment branches and tags*, allow only the default branch (normally `main`). Add the cookie as an environment secret named `ACC_1`. Repeat with `ACC_2` through `ACC_4` for more accounts. If you previously added repository-level account secrets, remove those copies after verifying the environment secrets work.
4. **Enable workflows:** GitHub disables workflows on a fresh fork. Open the *Actions* tab and click *I understand my workflows, go ahead and enable them*.
5. **Run:** *Actions* → *Daily Check-in* → *Run workflow* on the default branch. The workflow has no built-in schedule: an external scheduler triggers it via `workflow_dispatch` at **04:45 (UTC+7)** each day with `mode=full` (check-in + redeem), and `mode=redeem-only` runs (only checks for and redeems new codes, no check-in) can be dispatched around a new-version livestream, while `mode=checkin-only` only validates cookies and checks in (no code fetch, no redeem; roles are still read so the summary can name the servers each check-in covers) (GitHub's own `schedule` trigger drifted by hours, so it was removed). To run it yourself, use *Run workflow* or call the `workflow_dispatch` API from your own cron.
6. **Check the report tables** in the run's job summary (and the `results/*.json` artifact) — done in seconds.

> ⏰ A failed run emails you through GitHub's normal notifications, so leave *Settings → Notifications → Actions* on.

> 🔐 Your cookie lives only in encrypted [GitHub Secrets](https://docs.github.com/en/actions/security-guides/using-secrets-in-github-actions) and is sent exclusively to official HoYoLAB API endpoints. Never paste cookies into issues or logs.

## Where accounts and results live

| Where you run it | Where the cookies live | Where the results go |
|---|---|---|
| GitHub Actions (this repo) | Environment secrets `ACC_1`…`ACC_4` in the `live` environment (`ACCOUNTS_SOURCE=env`, the default) | `results/<timestamp>.json` uploaded as a run artifact; the job summary renders the same data |
| Local / VPS | A gitignored `.env` file (mode 0600) with `ACC_1=...` lines — run with `ACCOUNTS_SOURCE=dotenv python -m src.main`, or `python -m src.main --accounts-from dotenv:/path/to/.env` | `results/<timestamp>.json` in the working directory |
| Another CI | That CI's native env vars / secrets, same `ACC_*` names, `ACCOUNTS_SOURCE=env` | `results/<timestamp>.json`; set `RESULTS_DIR` to change the folder |
| An app / website showing results | — (it never touches cookies) | It reads only the `results/*.json` file; no secret is ever written there |

Known redeem outcomes — successful redemptions plus stable failures (`-2017` already used, `-2011` rank requirement) — are remembered per account/game/region/code in `state/redeem-known-failures.json` — gitignored locally, stored in the GitHub Actions cache on CI — so a repeat attempt is skipped instead of re-called. The code list itself is fetched once per game (3 requests per run); another account is only tried when that fetch fails. See [error_codes.md](requirements/error_codes.md) for what is remembered and for how long.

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

Cookies have no expiry date written in them, so rotation is manual: replace the secret and update the date. Within a run, cookies the server sets back (`Set-Cookie`, e.g. the WAF `acw_tc`/`cdn_sec_tc` with a one-hour `Max-Age`) are absorbed into a per-account in-memory jar and sent on subsequent requests to the same host, like a browser; the jar is never written back to the secret. Only eight whitelisted cookies from the copied header are ever sent (`ltoken_v2`, `ltmid_v2`, `ltuid_v2`, `cookie_token_v2`, `account_mid_v2`, `account_id_v2`, `_MHYUUID`, `_HYVUUID`); everything else in the copy — analytics, login-platform state, the timestamp-bound `DEVICEFP` trio — stays in the secret store. To know *whose* cookie expired, copy `accounts.meta.json.example` to `accounts.meta.json` (gitignored) and fill in `display_name` and `last_rotated` per account. The file holds **no secrets** — only human-readable notes. When a cookie check returns `-100`, the run reports `ACC_x · cookie hết hạn, cần lấy lại (display name · đổi cookie lần cuối YYYY-MM-DD)` in the job summary and the `results/*.json` file.

A real secret manager / vault (1Password, Doppler, Vault) with automatic rotation is deliberately **not** built in: it only pays off when running for other people or with more than ~10 accounts. Until then, environment secrets / a mode-0600 `.env` file plus `accounts.meta.json` is the documented setup.

## Example output

The script prints nothing to stdout. Results are viewable in two places:

- **Job summary** — a Markdown table rendered at the top of the run page
  on GitHub Actions (*Actions* → *Daily Check-in* → the run → Summary).
- **Result file** — `results/<timestamp>.json`, uploaded as the
  `run-result-<run_id>` artifact on the same run page (download it from
  the bottom of the run page). Locally it is written to `results/` in the
  working directory.

Only real errors go to the run log, as workflow error annotations.

<details>
<summary>Example job summary (click to expand; statuses translated from runtime Vietnamese)</summary>

```markdown
### KẾT QUẢ  THÀNH CÔNG · 5 điểm danh · 1 chưa tạo nhân vật · 0 lỗi · 4.2s

| Account | Genshin Impact | Honkai: Star Rail | Zenless Zone Zero |
|---|---|---|---|
| ACC_1 | ✅ Ngày 15<br><sub>asia</sub> | ✅ Đã điểm danh<br><sub>asia</sub> | ✅ Đã điểm danh<br><sub>asia</sub> |
| ACC_2 | ✅ Đã điểm danh<br><sub>asia</sub> | ✅ Đã điểm danh<br><sub>asia · euro · tw</sub> | ➖ Chưa tạo nhân vật |
```

One check-in covers every character on the account, so the small line
under a result names the servers it covers rather than separate
check-ins.

</details>

<details>
<summary>Example result JSON (shortened; see <code>src/utils/result_file.py</code> for the full schema)</summary>

```json
{
  "schema_version": 1,
  "run": {
    "run_id": 47771339196,
    "trigger": "workflow_dispatch",
    "commit": "aa7daf5",
    "exit_code": 0
  },
  "accounts": [
    {"name": "ACC_1", "valid": true, "email_mask": "c****u9991@gmail.com"}
  ],
  "checkin": [
    {"account": "ACC_2", "game": "gs", "game_name": "Genshin Impact",
     "regions": ["asia"], "status": "already_claimed", "day": 6,
     "success": true}
  ],
  "redeem": [],
  "failures": [],
  "summary": {"checkin_ok": 7, "checkin_no_character": 5,
              "redeem_ok": 0, "redeem_failed": 0, "redeem_skipped_known": 0,
              "redeem_skipped_redeemed": 0}
}
```

The file never contains cookies, tokens, full emails, full game UIDs
or redeem codes — only masked emails, account names, strongly masked
UIDs (`***` plus the last three characters), and redeem outcomes.
The artifact is kept for 7 days.

</details>

## How it works

```mermaid
flowchart TD
    A[🚀 Start] --> B[📖 Read ACC_* from Env]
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

    H --> I[📋 Write JSON + Job Summary]
    I --> J[✅ Done]
```

## Advanced configuration

<details>
<summary>Environment variables & tuning</summary>

| Variable | Description | Default |
|----------|-------------|---------|
| `ACC_*` | Cookie strings (`ACC_1`, `ACC_2`, …) | required |
| `ACCOUNTS_SOURCE` | Where accounts come from: `env`, `dotenv`, or `dotenv:/path/to/.env` (CLI flag `--accounts-from` overrides it) | `env` |
| `ACCOUNTS_META_PATH` | Optional secret-free account notes file (`display_name`, `last_rotated`) — see `accounts.meta.json.example` | `accounts.meta.json` |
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
The job summary lists the failure and the result JSON records it, e.g.
`ACC_1 · ACC_1: Missing required cookies: ['account_id_v2']`.
Re-grab the cookie from HoYoLab and make sure it contains `_MHYUUID`, `_HYVUUID`, `cookie_token_v2`, `account_id_v2`.

**No accounts found**
The run fails with the workflow error `[SYSTEM] Không tìm thấy account nào trong environment variables!`, also recorded in the result JSON.
Check that secret names match exactly (`ACC_1`, `ACC_2`, …) and re-run the workflow manually.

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
│   ├── config.py              # Operational settings, messages, provider codes
│   ├── constants.py           # Browser fingerprint profile
│   ├── games.json             # Game registry (metadata, endpoints, regions)
│   ├── api/
│   │   ├── client.py          # JSON transport + provider-envelope parsing
│   │   ├── request_builder.py # Browser/RPC headers and game-specific requests
│   │   ├── checkin.py         # Check-in APIs
│   │   ├── redeem_fetch.py    # CDKey & UID fetching (read-only)
│   │   └── redeem_exchange.py # Code redemption (write)
│   ├── models/                # Immutable metadata and results.py contracts
│   └── utils/                 # summary/display helpers, environment, timekeeping, logging
├── tests/                     # Unit + integration + API-health suites
├── scripts/                   # CI verification helpers
├── requirements/              # SPEC & architecture docs
├── requirements.txt           # Pinned runtime dependencies
├── requirements-dev.txt       # Pinned dev/test dependencies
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

# Live read-only API health tests (need real cookies: ACC_1 env var or tests/auth/.env.ps1; no sign/redeem writes)
python -m pytest tests/api_health -m live -v
```

This repository is a CLI application. `src/api/` contains outbound HoYoLAB clients; it does not host a web API or frontend. See the [architecture](requirements/architecture.md) for module ownership.

A run exits with code 1 for account-validation failures, unrecovered fetch errors, check-in failures/challenges, redemption transport/schema errors, unconfirmed check-in/redeem outcomes, or other provider-level redemption rejections (expired/invalid codes, dead credentials, or a rejection with no retcode). Having no eligible code/game/UID combination anywhere in the run is not a failure. Healthy independent work finishes first. A known no-character result remains reported without failing an otherwise healthy run, as do the known redemption rejections `-2017` (already used) and `-2011` (rank requirement) — they are reported in the job summary and `results/*.json`, and may be skipped entirely from the known-failure list on later runs. Cookie-check outages are reported separately from invalid credentials.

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

It's stored in GitHub's encrypted Secrets service, injected only into your own workflow runs, and transmitted only to official HoYoLAB endpoints. Result files record masked emails (`a****@example.com`); nothing secret is printed to the run log. Still, treat cookies like passwords: rotate them periodically and never commit them.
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
