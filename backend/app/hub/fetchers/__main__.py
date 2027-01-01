"""Cron entry: `python -m app.hub.fetchers` (from the backend folder).

Named in docs/investment-hub.md and the PR; not installed. Does nothing
while the fetchers are switched off (the default)."""

import sys

from app.db import SessionLocal
from app.hub import fetchers
from app.hub.timeutil import lagos_today


def main() -> int:
    db = SessionLocal()
    try:
        results = fetchers.run_all(db, lagos_today())
        db.commit()
    finally:
        db.close()
    for r in results:
        print(r["fetcher"], r["result"], r.get("reason", ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
