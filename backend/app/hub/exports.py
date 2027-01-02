"""Admin export of approved weekly data as JSON and CSV, for drafting LinkedIn,
X, WhatsApp Channel and Telegram posts by hand. Nothing here posts or
schedules anything.

Approved rows only: no drafts, and no subscriber data of any kind. Any export
that includes test data is marked as test data (top-level flag, per-row
column and the file name).
"""

import csv
import io
from datetime import date

from app.hub import service
from app.hub.pages import offer_title

COLUMNS = ["test_data", "instrument", "issuer", "offer", "rate_type", "published_rate_pct", "other_rates",
           "tenor_days", "minimum_subscription_ngn", "closing_date", "source_url", "source_checked_on", "notice"]


def rows(offers: list[dict]) -> list[dict]:
    out = []
    for o in offers:
        rates = o["rates"]
        first = rates[0] if rates else None
        out.append({
            "test_data": service.TEST_DATA_LABEL if o["is_test_data"] else "",
            "instrument": o["instrument_label"],
            "issuer": o["name"],
            "offer": offer_title(o),
            "rate_type": first["label"] if first else service.NOT_PUBLISHED,
            "published_rate_pct": first["value_pct"] if first else service.NOT_PUBLISHED,
            "other_rates": "; ".join(f"{r['label']}: {r['value_pct']}" for r in rates[1:]),
            "tenor_days": o["tenor_days"] if o["tenor_days"] is not None else service.NOT_PUBLISHED,
            "minimum_subscription_ngn": o["minimum_subscription_ngn"] if o["minimum_subscription_ngn"] is not None else service.NOT_PUBLISHED,
            "closing_date": o["closing_date"] or service.NOT_PUBLISHED,
            "source_url": o["source_url"],
            "source_checked_on": o["source_checked_on"],
            "notice": service.NOTICE,
        })
    return out


def as_json(offers: list[dict], edition_date: date) -> dict:
    data = rows(offers)
    return {
        "edition_date": edition_date.isoformat(),
        "contains_test_data": any(o["is_test_data"] for o in offers),
        "notice": service.NOTICE,
        "notice_status": service.NOTICE_STATUS,
        "rows": data,
    }


def as_csv(offers: list[dict]) -> str:
    buf = io.StringIO()
    if any(o["is_test_data"] for o in offers):
        buf.write(f"# {service.TEST_DATA_LABEL}: this export contains test rows that are not real offers\n")
    w = csv.DictWriter(buf, fieldnames=COLUMNS)
    w.writeheader()
    for r in rows(offers):
        w.writerow(r)
    return buf.getvalue()


def filename(edition_date: date, ext: str, test: bool) -> str:
    return f"waterline-weekly-{edition_date.isoformat()}{'-TEST-DATA' if test else ''}.{ext}"
