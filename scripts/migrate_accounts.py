#!/usr/bin/env python3
"""One-time migration: legacy ``ACC_*`` env vars -> ``ACCOUNTS_JSON``.

Reads the ``ACC_1``, ``ACC_2``, ... cookie strings from the current
environment and prints a JSON list of cookie strings to stdout — the
new ``ACCOUNTS_JSON`` format, where accounts need no name (each cookie
is identified by the ``account_id_v2`` inside it).

This script never calls ``gh`` and never writes a file: you decide
where the output goes. Typical use (run in a shell that has the old
secrets, e.g. after sourcing your ``.env.sh``):

    python scripts/migrate_accounts.py > accounts.json
    chmod 600 accounts.json
    gh secret set ACCOUNTS_JSON --body-file accounts.json

Then delete the old per-account secrets (``gh secret remove ACC_1``,
... or in the repo Settings) and remove the ``ACC_*`` lines from the
workflow — the new workflow only reads ``ACCOUNTS_JSON``.

Cookies are printed to stdout by design (that is the migration
output); do not redirect it into a committed file and do not paste
it into an issue or chat.
"""

from __future__ import annotations

import json
import os
import sys


def main() -> int:
    names = sorted(
        name
        for name in os.environ
        if name.startswith("ACC_") and name != "ACCOUNTS_JSON"
    )
    cookies = [os.environ[name] for name in names if os.environ[name].strip()]
    if not cookies:
        print("No ACC_* cookie variables found in the environment.", file=sys.stderr)
        return 1
    for name, cookie in zip(names, cookies):
        if "account_id_v2=" not in cookie:
            print(
                f"Warning: {name} has no account_id_v2 — the JSON loader "
                "will reject it; re-grab that cookie before migrating.",
                file=sys.stderr,
            )
    json.dump(cookies, sys.stdout, indent=2)
    sys.stdout.write("\n")
    print(
        "Next: save the output above to accounts.json (chmod 600), then run:\n"
        "  gh secret set ACCOUNTS_JSON --body-file accounts.json\n"
        "After the next daily run succeeds, delete the old ACC_* secrets.",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
