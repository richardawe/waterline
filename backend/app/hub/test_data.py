"""The guide's test rows (past offers from Proshare's round-up of 25 November
2026), for testing only. Loaded from the admin screen as Drafts, always marked
as test data, and never published as open (they closed in Nov/Dec 2026).

Only the figures in the guide are entered. Everything else stays empty and
shows "Not published". The source is Proshare's round-up (link below, checked
2 Jan 2027). The rows stay marked TEST DATA whatever their source.
"""

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.hub import service
from app.hub.models import HubOffer, OfferStatus

SOURCE_URL = "https://proshare.co/articles/nigerias-financial-market-offerings-this-week-from-november-25-2026"
SOURCE_CHECKED_ON = date(2027, 1, 2)
SOURCE_NOTE = "TEST DATA. Source: Proshare round-up of 25 November 2026 (checked 2 Jan 2027)."

ROWS = [
    {
        "instrument_type": "commercial_paper", "name": "Agro-Eknor", "series": "Series 1", "tranche": "Tranche A",
        "closing_date": date(2026, 11, 27),
        "fields": {"ratings": [{"agency": "DataPro", "grade": "A2 / A-", "expiry": None, "belongs_to": "issuer"}],
                   "yield_pct": "22.0001", "discount_rate_pct": "18.9209", "tenor_days": 270,
                   "minimum_subscription_ngn": 5_000_000},
    },
    {
        "instrument_type": "commercial_paper", "name": "Agro-Eknor", "series": "Series 1", "tranche": "Tranche B",
        "closing_date": date(2026, 11, 27),
        "fields": {"ratings": [{"agency": "DataPro", "grade": "A2 / A-", "expiry": None, "belongs_to": "issuer"}],
                   "yield_pct": "23.75", "discount_rate_pct": "19.2020", "tenor_days": 364,
                   "minimum_subscription_ngn": 5_000_000},
    },
    {
        "instrument_type": "commercial_paper", "name": "Veritasi Non-Interest SPV", "series": "Series 1", "tranche": None,
        "closing_date": date(2026, 11, 30),
        "fields": {"ratings": [{"agency": None, "grade": None, "expiry": None, "belongs_to": "originator"}],
                   "is_non_interest": True, "profit_rate_pct": "23.00", "tenor_days": 364,
                   "minimum_subscription_ngn": 5_000_000},
    },
    {
        "instrument_type": "commercial_paper", "name": "Ojaja Pan Africa", "series": "Series 4 and 5", "tranche": None,
        "closing_date": date(2026, 12, 2),
        "fields": {"ratings": [{"agency": "DataPro", "grade": "A1", "expiry": None, "belongs_to": "issuer"},
                               {"agency": "GCR", "grade": "A3(NG)", "expiry": None, "belongs_to": "issuer"}]},
    },
]


def load(db: Session) -> list[HubOffer]:
    """Insert any guide test row not already present. Returns the new rows."""
    created = []
    for row in ROWS:
        exists = db.scalar(select(HubOffer.id).where(
            HubOffer.is_test_data.is_(True), HubOffer.name == row["name"],
            HubOffer.series == row["series"], HubOffer.tranche.is_(None) if row["tranche"] is None else HubOffer.tranche == row["tranche"],
        ))
        if exists:
            continue
        offer = HubOffer(
            instrument_type=row["instrument_type"], name=row["name"], series=row["series"], tranche=row["tranche"],
            closing_date=row["closing_date"], fields=dict(row["fields"]), status=OfferStatus.DRAFT,
            source_url=SOURCE_URL, source_checked_on=SOURCE_CHECKED_ON,
            is_test_data=True, origin="test_data", notes=SOURCE_NOTE,
        )
        with db.no_autoflush:
            offer.slug = "test-" + service.unique_slug(db, offer)
        db.add(offer)
        db.flush()
        created.append(offer)
    return created
