"""Offer rules shared by the API, pages, exports and emails: what is public,
what is archived, display status, slugs and serialisation."""

import re
import unicodedata
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.hub import checks
from app.hub import instruments as ins
from app.hub.models import HubEvent, HubOffer, OfferStatus

NOTICE = (
    "Waterline publishes information only. We do not sell securities, take investments or give "
    "investment advice. Check the official offer documents and speak to a licensed adviser before investing."
)
NOT_PUBLISHED = "Not published"
TEST_DATA_LABEL = "TEST DATA"


def rate_text(value) -> str:
    """A rate for display: exactly 2 decimal places, rounded half up on the
    published decimal ("13.905" -> "13.91%"). Display only: the stored and API
    value is unchanged. Same rule as rateText in assets/hub.js."""
    try:
        d = Decimal(str(value).strip())
    except InvalidOperation:
        return f"{value}%"
    if not d.is_finite():
        return f"{value}%"
    d = d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{d + 0:.2f}%"  # + 0 turns -0.00 into 0.00


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return text[:150] or "offer"


def unique_slug(db: Session, offer: HubOffer) -> str:
    itype = ins.get_type(offer.instrument_type)
    parts = [offer.name, offer.series or "", offer.tranche or ""]
    if itype:
        parts += [str((offer.fields or {}).get(k) or "") for k in itype.identity_fields if k not in ("series", "tranche")]
        if itype.kind in (ins.KIND_AUCTION, ins.KIND_FUND, ins.KIND_LISTED, ins.KIND_LINK):
            parts.insert(0, itype.label)
    base = slugify(" ".join(p for p in parts if p))
    slug, n = base, 2
    while db.scalar(select(HubOffer.id).where(HubOffer.slug == slug, HubOffer.id != offer.id)):
        slug, n = f"{base}-{n}", n + 1
    return slug


def is_public(offer: HubOffer) -> bool:
    """Only rows that went through approval can appear. Drafts never do."""
    if offer.approved_at is None:
        return False
    return offer.status in OfferStatus.PUBLISHED or offer.status == OfferStatus.WITHDRAWN


def time_limited(offer: HubOffer) -> bool:
    itype = ins.get_type(offer.instrument_type)
    return bool(itype) and ins.is_time_limited(itype, offer.fields or {}, offer.closing_date)


def is_archived(offer: HubOffer, today: date) -> bool:
    """Closed offers move to the archive the day after their closing date
    (Lagos). On the closing date itself the offer is still listed."""
    if offer.status in (OfferStatus.CLOSED, OfferStatus.WITHDRAWN):
        return True
    return time_limited(offer) and offer.closing_date is not None and today > offer.closing_date


def display_status(offer: HubOffer, today: date) -> str:
    if offer.status == OfferStatus.WITHDRAWN:
        return "Withdrawn"
    if offer.status == OfferStatus.DRAFT:
        return "Draft"
    if not time_limited(offer):
        return "Latest published data"
    if is_archived(offer, today):
        return "Closed"
    if offer.opening_date and today < offer.opening_date:
        return "Not yet open"
    return "Open"


def effective_tenor_days(offer: HubOffer) -> int | None:
    f = offer.fields or {}
    if ins.is_money_market_fund(offer.instrument_type, f):
        return None  # money market funds have no tenor
    if f.get("tenor_days") is not None:
        return int(f["tenor_days"])
    if f.get("tenor_years") is not None:
        return int(f["tenor_years"]) * 365
    start = offer.opening_date or (date.fromisoformat(f["auction_date"]) if f.get("auction_date") else None)
    if f.get("maturity_date") and start:
        return (date.fromisoformat(f["maturity_date"]) - start).days
    return None


def tenor_band(days: int | None) -> str | None:
    if days is None:
        return None
    for key, (_, lo, hi) in ins.TENOR_BANDS.items():
        if lo <= days <= hi:
            return key
    return None


def published_rates(offer: HubOffer) -> list[dict]:
    """Every published rate with its own type. Never merged or relabelled."""
    itype = ins.get_type(offer.instrument_type)
    out = []
    for f in itype.fields if itype else ():
        if f.rate and (offer.fields or {}).get(f.key) is not None:
            out.append({"type": f.rate, "label": f.label, "value_pct": offer.fields[f.key]})
    return out


def serialize(offer: HubOffer, today: date, admin: bool = False) -> dict:
    itype = ins.get_type(offer.instrument_type)
    fields = offer.fields or {}
    if ins.is_money_market_fund(offer.instrument_type, fields) and "tenor_years" in fields:
        fields = {k: v for k, v in fields.items() if k != "tenor_years"}  # no tenor for money market funds
    if fields.get("ratings"):
        # Each rating says whether it has expired (by its expiry date, Lagos, or
        # as published), so no page shows an expired rating as current.
        fields = dict(fields)
        fields["ratings"] = [dict(r, expired=checks.rating_is_expired(r, today)) for r in fields["ratings"]]
    tenor = effective_tenor_days(offer)
    d = {
        "slug": offer.slug,
        "instrument_type": offer.instrument_type,
        "instrument_label": ins.type_label(itype, fields) if itype else offer.instrument_type,
        "instrument_type_label": itype.label if itype else offer.instrument_type,
        "name": offer.name,
        "name_label": itype.name_label if itype else "Name",
        "issuer_slug": slugify(offer.name),
        "series": offer.series,
        "tranche": offer.tranche,
        "opening_date": offer.opening_date.isoformat() if offer.opening_date else None,
        "closing_date": offer.closing_date.isoformat() if offer.closing_date else None,
        "fields": fields,
        "source_url": offer.source_url,
        "source_checked_on": offer.source_checked_on.isoformat() if offer.source_checked_on else None,
        "status": display_status(offer, today),
        "is_archived": is_archived(offer, today),
        "time_limited": time_limited(offer),
        "is_test_data": offer.is_test_data,
        "tenor_days": tenor,
        "tenor_band": tenor_band(tenor),
        "tenor_years": None if ins.is_money_market_fund(offer.instrument_type, fields) else fields.get("tenor_years"),
        "minimum_subscription_ngn": fields.get("minimum_subscription_ngn"),
        "public_summary": fields.get("public_summary"),
        "rates": published_rates(offer),
        "expired_ratings": [r for r in fields.get("ratings") or [] if r["expired"]],
    }
    if itype and not d["time_limited"]:
        dd = checks.data_date(itype, fields, offer.source_checked_on)
        d["data_date"] = dd.isoformat() if dd else None
        d["out_of_date"] = checks.is_out_of_date(itype, fields, offer.source_checked_on, today, offer.closing_date)
    if admin:
        d.update({
            "id": offer.id,
            "stored_status": offer.status,
            "origin": offer.origin,
            "duplicate_of": offer.duplicate_of,
            "notes": offer.notes,
            "approved_at": offer.approved_at.isoformat() if offer.approved_at else None,
            "yield_check": checks.yield_check(itype, fields) if itype else None,
        })
    return d


def public_offers(db: Session) -> list[HubOffer]:
    rows = db.scalars(select(HubOffer).where(HubOffer.approved_at.is_not(None))).all()
    return [o for o in rows if is_public(o)]


def sort_key(offer: HubOffer):
    # Sort by closing date by default; rows with no closing date go last.
    return (offer.closing_date is None, offer.closing_date or date.max, offer.name.lower())


def current_offers(db: Session, today: date) -> list[HubOffer]:
    return sorted([o for o in public_offers(db) if not is_archived(o, today)], key=sort_key)


def archived_offers(db: Session, today: date) -> list[HubOffer]:
    rows = [o for o in public_offers(db) if is_archived(o, today)]
    return sorted(rows, key=lambda o: (o.closing_date or date.min), reverse=True)


def log(db: Session, action: str, **detail) -> None:
    db.add(HubEvent(action=action, detail=detail))


def now() -> datetime:
    return datetime.now(timezone.utc)
