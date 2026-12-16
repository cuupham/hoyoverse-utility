# Contributing

Thanks for your interest in improving **hoyoverse-utility**! This guide is deliberately short — please read it before opening an issue or PR. Participation is covered by the [Code of Conduct](.github/CODE_OF_CONDUCT.md); security issues go through [SECURITY.md](.github/SECURITY.md), not public issues.

## ⚠️ First, a boundary

This tool automates ToS-gray-area game actions. Contributions are welcome for:

- 🌍 New game **region** support (region map in `src/games.json`, the game registry)
- 📖 Documentation improvements & translations
- 🐛 Bug fixes (especially after HoYoLAB API changes)
- ♻️ Refactors that reduce detection surface or improve reliability

Contributions that are **not** welcome: new automation features that increase ToS risk (e.g., auto-claiming events, posting, purchases).

## Local setup

Full instructions live in the [README](README.md#local-development) — they must work on first try; if they don't, that's a bug worth reporting.

Python 3.11+ is required (CI verifies 3.11 and 3.13).

```bash
python -m venv .venv
.\.venv\Scripts\activate        # Windows
# source .venv/bin/activate     # Linux/Mac
pip install -r requirements-dev.txt
```

Checks and test commands match [`.github/workflows/ci.yml`](.github/workflows/ci.yml); tests use mock data, no cookie required.

Live API-health tests additionally need real cookies — set `ACC_1` in your environment or create `tests/auth/.env.ps1` (Windows; read automatically) or `tests/auth/.env.sh` (Linux/Mac; source it into your shell first). Never commit yours (see [`cookies.ps1.example`](tests/auth/cookies.ps1.example) and [`cookies.env.example`](tests/auth/cookies.env.example)).

## Code style

- Format with **black** from the pinned dev requirements (`black src tests scripts`)
- Runtime code must pass strict source typechecking; keep required TypedDict fields compatible with Python 3.11.
- Keep modules small and focused. Game metadata belongs in `src/games.json` (validated by `src/models/game.py`), shared results in `src/models/results.py`, request construction in `src/api/request_builder.py`, and settings/messages in `src/config.py`.
- Runtime dependency pins belong only in `requirements.txt`; `requirements-dev.txt` references that file.
- Keep provider wire keys and ACC_* names stable; internal names use snake_case. Tests should describe the behavior they assert, not coverage targets or historical audit labels.

## Adding a game

All game metadata lives in one data file, [`src/games.json`](src/games.json) — identifiers (`code`, `game_id`, `act_id`, `game_biz`, `sign_game`), the three endpoint URLs, the region map, and the sign variant (`sign_lang_in_query`: Genshin sends `lang` in the query string, Star Rail/ZZZ send it in the body).

1. Add one entry to `src/games.json` (copy an existing entry; every field is required except `page_type` and `sign_lang_in_query`).
2. Add one member line to the `Game` enum in [`src/models/game.py`](src/models/game.py) — mypy strict needs members it can see, so the enum itself is not built dynamically. No other `src/` change is needed.
3. Add a case to `tests/unit/test_game_registry.py` for the new game.

Removing a game is the reverse: delete its JSON entry and its enum member. A bad entry fails at import with the game and field named. This only covers games that share the same check-in/sign/redeem API shape; a different sign flow needs code in `src/api/request_builder.py` / the API adapters, not just a JSON entry.

## Pull requests

Use the PR template. CI must pass formatting, lint, strict source typing, tests and the coverage gate on Python 3.11 and 3.13. One logical change per PR keeps review fast.

## Reporting issues

Use the issue templates. **Never paste cookies, account IDs, or emails** into issues or logs — run logs already mask emails, keep it that way.
