#!/usr/bin/env python3
"""Write the investment hub's API-side preview password hash.

Run by .github/workflows/deploy.yml (deploy-backend) with the same secrets
that protect /preview/ and /hub/ (PREVIEW_BASIC_AUTH_USER and
PREVIEW_BASIC_AUTH_PASSWORD, passed as PREVIEW_USER / PREVIEW_PASS). Writes a
salted PBKDF2-SHA256 hash, never the password, to the path given (normally
backend/hub_preview_auth.json, which is git-ignored). Standard library only.

    PREVIEW_USER=... PREVIEW_PASS=... python3 scripts/hub_preview_auth.py backend/hub_preview_auth.json
"""

import hashlib
import json
import os
import secrets
import sys

ITERATIONS = 200_000


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: hub_preview_auth.py OUTPUT_PATH", file=sys.stderr)
        return 2
    user, password = os.environ.get("PREVIEW_USER", ""), os.environ.get("PREVIEW_PASS", "")
    if not user or not password:
        print("PREVIEW_USER and PREVIEW_PASS are required", file=sys.stderr)
        return 1
    salt = secrets.token_bytes(16)
    record = {
        "username": user,
        "salt": salt.hex(),
        "iterations": ITERATIONS,
        "hash": hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS).hex(),
    }
    with open(sys.argv[1], "w") as fh:
        json.dump(record, fh)
    print("Wrote the hub preview password hash.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
