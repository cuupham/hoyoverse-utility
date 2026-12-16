# HoYoLab Auto Tool

Automated daily check-in and code redemption for **Genshin Impact**, **Honkai: Star Rail** and **Zenless Zone Zero** — multi-account, runs in GitHub Actions or locally.

> ⚠️ **Disclaimer:** This is a personal-use automation tool. Automating game actions may violate the HoYoverse Terms of Service — use at your own risk.

[![CI](https://github.com/cuupham/hoyoverse-utility/actions/workflows/ci.yml/badge.svg)](https://github.com/cuupham/hoyoverse-utility/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

## What it does

- **Check-in** for all three games and every account. One sign-in covers every character on the account, so the report names the servers it covers instead of checking in per server.
- **Redeem** codes from HoYoLAB's official guide/material source — only codes still switched on and unexpired, per account/game/region. Known outcomes (already redeemed, stable rejections) are remembered, so repeat attempts are skipped instead of re-called.
- **Multi-account** via `ACC_*` cookie secrets. The GitHub Actions workflow is wired for `ACC_1`…`ACC_5`; local runs accept any number of `ACC_*` entries.
- **Reports** in the run's job summary plus a `results/*.json` artifact with masked emails/UIDs only — no cookies or redeem codes are ever written there.
- **Tested**: unit + integration suite with a coverage gate in CI on Python 3.11 and 3.13.

| Mode | What runs | When |
|---|---|---|
| `full` (default) | Check-in + fetch codes/roles + redeem | Normal daily run |
| `checkin-only` | Check-in only (roles read for the report; no code fetch, no redeem) | Days with no new codes expected |
| `redeem-only` | Fetch codes/roles + redeem, no check-in | Extra run around a new-version livestream |

## Quick Start (GitHub Actions)

1. **Fork** this repository.
2. **Copy your HoYoLAB cookie:** log in at [HoYoLab](https://www.hoyolab.com), open avatar → *Personal Homepage*, then DevTools (F12) → *Network* tab → find the `getGameRecordCard?uid=...` request and copy the full `Cookie:` header value. It must contain `_MHYUUID`, `_HYVUUID`, `cookie_token_v2` and `account_id_v2`.
3. **Set up the `live` environment:** in your fork, *Settings* → *Environments* → create `live`, allow only the default branch under *Deployment branches and tags*, and add the cookie as an environment secret named `ACC_1` (repeat with `ACC_2`…`ACC_5` for more accounts). Remove any repository-level copies of these secrets.
4. **Enable workflows:** GitHub disables them on a fresh fork — open the *Actions* tab and click *I understand my workflows, go ahead and enable them*.
5. **Run once manually:** *Actions* → *Daily Check-in* → *Run workflow* on the default branch, then check the job summary at the top of the run page.
6. **Schedule it.** The workflow deliberately has no built-in schedule (GitHub's `schedule` trigger can start hours late), so pick one:
   - Add a `schedule` trigger in your fork's `.github/workflows/daily-check-in.yml`, next to `workflow_dispatch`. GitHub cron is UTC; check-in resets at 00:00 UTC+8, so pick a time after that. For 04:45 UTC+7:

     ```yaml
     on:
       schedule:
         - cron: "45 21 * * *" # 04:45 UTC+7; may start late
       workflow_dispatch:
         # …keep the existing inputs block…
     ```

     Scheduled runs use `mode=full`.
   - Or trigger `workflow_dispatch` from your own cron/scheduler, which also lets you choose the mode per run.

To update your fork later, use GitHub's *Sync fork* button — your environment secrets are kept. A failed run is reported through GitHub's normal Actions notifications, so leave *Settings → Notifications → Actions* on.

> 🔐 In GitHub Actions your cookie lives only in encrypted [environment secrets](https://docs.github.com/en/actions/security-guides/using-secrets-in-github-actions) and is sent exclusively to official HoYoLAB API endpoints. Never paste cookies into issues or logs — see [SECURITY.md](.github/SECURITY.md).

## Example output

The script prints nothing to stdout; only real errors go to the run log as workflow annotations. The job summary (runtime text is Vietnamese) looks like:

### KẾT QUẢ&nbsp;&nbsp;THÀNH CÔNG · 7 điểm danh · 5 chưa tạo nhân vật · 0 lỗi · 2.6s

| Account | Genshin Impact | Honkai: Star Rail | Zenless Zone Zero |
|---|---|---|---|
| ACC_1 | ➖ Chưa tạo nhân vật | ✅ Đã điểm danh<br><sub>asia</sub> | ✅ Đã điểm danh<br><sub>asia</sub> |
| ACC_2 | ✅ Đã điểm danh<br><sub>asia · euro · tw</sub> | ✅ Đã điểm danh<br><sub>asia · euro · tw</sub> | ✅ Đã điểm danh<br><sub>asia</sub> |
| ACC_3 | ✅ Đã điểm danh<br><sub>asia</sub> | ➖ Chưa tạo nhân vật | ➖ Chưa tạo nhân vật |
| ACC_4 | ➖ Chưa tạo nhân vật | ✅ Đã điểm danh<br><sub>asia</sub> | ➖ Chưa tạo nhân vật |

The same data is written to `results/<timestamp>.json` (uploaded as the `run-result-<run_id>` artifact, kept 7 days; locally it lands in the working directory). Shortened example:

```json
{
  "schema_version": 1,
  "run": {"run_id": 12345678901, "trigger": "workflow_dispatch",
          "mode": "full", "exit_code": 0},
  "accounts": [
    {"name": "ACC_1", "valid": true, "email_mask": "a****@example.com"}
  ],
  "checkin": [
    {"account": "ACC_1", "game": "gs", "game_name": "Genshin Impact",
     "regions": ["asia"], "status": "already_claimed", "day": 15,
     "success": true}
  ],
  "redeem": [],
  "failures": [],
  "summary": {"checkin_ok": 1, "checkin_no_character": 0,
              "redeem_ok": 0, "redeem_failed": 0}
}
```

## Configuration

| Variable | Description | Default |
|----------|-------------|---------|
| `ACC_*` | Cookie strings (`ACC_1`, `ACC_2`, …) | required |
| `ACCOUNTS_SOURCE` | `env`, `dotenv`, or `dotenv:/path/to/.env` (CLI flag `--accounts-from` overrides it) | `env` |
| `ACCOUNTS_META_PATH` | Optional secret-free account notes file (`display_name`, `last_rotated`) — see `accounts.meta.json.example` | `accounts.meta.json` |
| `RESULTS_DIR` | Folder for the per-run JSON result file | `results` |
| `KNOWN_FAILURES_FILE` | Path of the known redeem-outcome state file | `state/redeem-known-failures.json` |
| `DEBUG` | Enable debug-level logging | `""` |

**Local / VPS run:** put `ACC_1=...` lines in a gitignored `.env` file (mode 0600), then run `ACCOUNTS_SOURCE=dotenv python -m src.main` (or `python -m src.main --accounts-from dotenv:/path/to/.env`). Known redeem outcomes are kept in `state/redeem-known-failures.json` locally and in the GitHub Actions cache on CI.

**Cookie rotation:** cookies carry no written expiry date, so rotation is manual — when a run reports `cookie hết hạn` for an account, copy a fresh cookie and replace its secret. Only eight whitelisted cookies from the copied header are ever sent; the rest stays in the secret store. The optional `accounts.meta.json` notes (display name, last rotation date) make that error say whose cookie expired.

## Troubleshooting

- **Invalid / expired cookie** — the job summary and result JSON name the account. Re-grab the cookie from HoYoLab and make sure it contains `_MHYUUID`, `_HYVUUID`, `cookie_token_v2`, `account_id_v2`.
- **No accounts found** — check the secret names match exactly (`ACC_1`, `ACC_2`, …), that they are in the `live` environment, and re-run manually.
- **Rate limited (429)** — wait and re-run later; reduce the account count if it persists.
- **A code fails** — the report keeps the provider message and retcode per account/game/region. Only codes from the official guide/material source are attempted; see [error_codes.md](requirements/error_codes.md) for exit-code and remembered-outcome rules.

## Local development

```bash
git clone https://github.com/cuupham/hoyoverse-utility.git
cd hoyoverse-utility
python -m venv .venv
source .venv/bin/activate        # Windows: .\.venv\Scripts\activate
pip install -r requirements-dev.txt

# Tests (mock data, no cookie needed)
python -m black --check src tests scripts
python -m ruff check src tests scripts
python -m mypy src
python -m pytest tests/unit tests/integration --cov=src --cov-fail-under=95

# Live read-only API health tests (need real cookies via ACC_1 or tests/auth/.env.*)
python -m pytest tests/api_health -m live -v
```

This is a CLI application: `src/api/` contains outbound HoYoLAB clients; it does not host a web API or frontend. Design docs live in [`requirements/`](requirements/) — [architecture](requirements/architecture.md), [SPEC](requirements/SPEC.md), [API contract](requirements/api_contract.md), [error codes](requirements/error_codes.md). See [CONTRIBUTING.md](CONTRIBUTING.md) before opening a PR.

## FAQ

**Is my cookie safe?** In GitHub Actions it is stored in encrypted environment secrets, injected only into your own workflow runs, and transmitted only to official HoYoLAB endpoints. Reports record masked emails only. Still, treat cookies like passwords: rotate them periodically and never commit them.

**Will I get banned?** Honestly — maybe. Automating check-ins/redeems sits in a gray zone of the HoYoverse Terms of Service. Many people have used such tools without issues, but there is no guarantee, and HoYoverse could tighten enforcement at any time. Use it on accounts you're willing to risk.

**HoYo changed something and it broke!** HoYoLAB APIs change without notice. Check [Issues](../../issues) for existing reports, and open one if new — include the failing run's summary/log excerpt with cookies removed.

## License

[MIT](LICENSE)
