"""Figures and chart data for the hub pages, built from approved rows only.

Every block here comes from `service.public_offers` (rows that went through
approval). A block with no approved data is returned as None or an empty
list, and the pages leave that chart out instead of drawing it empty.

Rates keep their own type. A chart point always carries the rate type it
plots (yield, discount rate, profit rate or coupon); nothing is converted
or estimated.
"""

import re
from datetime import date, timedelta

from sqlalchemy.orm import Session

from app.hub import instruments as ins
from app.hub import service
from app.hub.models import HubOffer

# Types plotted on the yield-by-tenor chart: commercial paper, bonds and T-bills.
TENOR_CHART_TYPES = ("commercial_paper", "treasury_bill", "fgn_bond", "fgn_savings_bond", "sukuk",
                     "green_bond", "corporate_bond", "state_bond")

# Which published rate a row shows on the chart, in order of preference.
# Yield-type rates first; a row with none of them shows its own rate type.
RATE_PREFERENCE = {
    "commercial_paper": ("yield_pct", "profit_rate_pct", "discount_rate_pct"),
    "treasury_bill": ("true_yield_pct", "stop_rate_pct"),
    "fgn_bond": ("latest_yield_pct", "marginal_rate_pct", "coupon_pct"),
    "fgn_savings_bond": ("coupon_pct",),
    "sukuk": ("profit_rate_pct",),
    "green_bond": ("latest_yield_pct", "profit_rate_pct", "coupon_pct"),
    "corporate_bond": ("latest_yield_pct", "coupon_pct"),
    "state_bond": ("latest_yield_pct", "coupon_pct"),
}

# Instrument mix groups (at most six, so each keeps its own colour).
MIX_GROUPS = [
    ("commercial_paper", "Commercial paper", ("commercial_paper",)),
    ("treasury_bill", "Treasury bills", ("treasury_bill",)),
    ("fgn", "FGN bonds and Savings Bonds", ("fgn_bond", "fgn_savings_bond")),
    ("other_bonds", "Sukuk, green, corporate and state bonds", ("sukuk", "green_bond", "corporate_bond", "state_bond")),
    ("funds", "Funds and REITs", ("fund", "reit")),
    ("crowdfunding", "Crowdfunding intermediaries", ("crowdfunding",)),
]

_MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
     "november", "december"], start=1)}


def _rate_for_chart(offer: HubOffer) -> dict | None:
    itype = ins.get_type(offer.instrument_type)
    fields = offer.fields or {}
    fmap = ins.field_map(itype)
    for key in RATE_PREFERENCE.get(offer.instrument_type, ()):
        if fields.get(key) is not None:
            f = fmap[key]
            return {"rate_type": f.rate, "rate_label": f.label, "value_pct": str(fields[key])}
    return None


def _point(offer: HubOffer, today: date) -> dict | None:
    tenor = service.effective_tenor_days(offer)
    rate = _rate_for_chart(offer)
    if tenor is None or tenor <= 0 or rate is None:
        return None
    itype = ins.get_type(offer.instrument_type)
    return {
        "slug": offer.slug,
        "title": " ".join(p for p in (offer.name, offer.series, offer.tranche) if p),
        "instrument_type": offer.instrument_type,
        "instrument_label": itype.label,
        "tenor_days": tenor,
        **rate,
        "date": (offer.source_checked_on.isoformat() if offer.source_checked_on else None),
        "is_test_data": offer.is_test_data,
    }


def offer_month_key(offer: HubOffer) -> str | None:
    """'YYYY-MM' for an FGN Savings Bond row: from its offer month as
    published ("January 2027" or "2027-01"), else its opening date."""
    text = str((offer.fields or {}).get("offer_month") or "").strip().lower()
    m = re.fullmatch(r"(\d{4})-(\d{1,2})", text)
    if m:
        return f"{int(m.group(1)):04d}-{int(m.group(2)):02d}"
    m = re.fullmatch(r"([a-z]+)\.?,?\s+(\d{4})", text)
    if m:
        month = next((n for name, n in _MONTHS.items() if name.startswith(m.group(1)[:3])), None)
        if month:
            return f"{int(m.group(2)):04d}-{month:02d}"
    if offer.opening_date:
        return offer.opening_date.strftime("%Y-%m")
    return None


def headline(current: list[HubOffer], all_public: list[HubOffer], today: date) -> list[dict]:
    """Three or four big figures, each with its date. Empty when nothing is approved."""
    if not all_public:
        return []
    tiles = []
    open_rows = [o for o in current if service.display_status(o, today) == "Open"]
    tiles.append({"key": "open_offers", "label": "Open offers", "value": len(open_rows),
                  "is_test_data": any(o.is_test_data for o in open_rows),
                  "date_label": "As of", "date": today.isoformat()})
    week_end = today + timedelta(days=6)
    closing = [o for o in open_rows if o.closing_date and today <= o.closing_date <= week_end]
    tiles.append({"key": "closing_this_week", "label": "Closing this week", "value": len(closing),
                  "is_test_data": any(o.is_test_data for o in closing),
                  "date_label": "To", "date": week_end.isoformat()})
    mins = [o for o in current if (o.fields or {}).get("minimum_subscription_ngn") is not None]
    if mins:
        low = min(mins, key=lambda o: (o.fields["minimum_subscription_ngn"], o.name))
        tiles.append({"key": "lowest_minimum", "label": "Lowest minimum", "value_ngn": low.fields["minimum_subscription_ngn"],
                      "slug": low.slug, "is_test_data": low.is_test_data,
                      "date_label": "Checked", "date": low.source_checked_on.isoformat() if low.source_checked_on else None})
    tb = _latest_tbill(all_public)
    if tb:
        tiles.append({"key": "tbill_stop_rate", "label": f"T-bill stop rate, {tb.fields['tenor_days']} days",
                      "value_pct": str(tb.fields["stop_rate_pct"]), "rate_type": ins.RATE_DISCOUNT,
                      "slug": tb.slug, "is_test_data": tb.is_test_data,
                      "date_label": "Auction", "date": tb.fields["auction_date"]})
    return tiles


def _tbills(rows: list[HubOffer]) -> list[HubOffer]:
    return [o for o in rows if o.instrument_type == "treasury_bill" and o.status != "Withdrawn"
            and (o.fields or {}).get("auction_date") and (o.fields or {}).get("stop_rate_pct") is not None
            and (o.fields or {}).get("tenor_days") is not None]


def _latest_tbill(rows: list[HubOffer]) -> HubOffer | None:
    tb = _tbills(rows)
    if not tb:
        return None
    latest = max(o.fields["auction_date"] for o in tb)
    return max((o for o in tb if o.fields["auction_date"] == latest), key=lambda o: int(o.fields["tenor_days"]))


def latest_results_only(rows: list[HubOffer]) -> list[HubOffer]:
    """Auction results (T-bills, FGN bonds) keep only their latest auction
    for each tenor or bond; every other row is kept. History is on Trends."""
    def key(o):
        return (o.instrument_type, str((o.fields or {}).get("tenor_days") if o.instrument_type == "treasury_bill" else o.series))

    auctions = [o for o in rows if o.instrument_type in ("treasury_bill", "fgn_bond") and (o.fields or {}).get("auction_date")]
    latest: dict[tuple, str] = {}
    for o in auctions:
        latest[key(o)] = max(latest.get(key(o), ""), o.fields["auction_date"])
    return [o for o in rows if o not in auctions or o.fields["auction_date"] == latest[key(o)]]


def yield_by_tenor(current: list[HubOffer], today: date) -> list[dict]:
    """One dot per open row (latest auction only for auction results)."""
    pts = [_point(o, today) for o in latest_results_only(current) if o.instrument_type in TENOR_CHART_TYPES]
    return sorted([p for p in pts if p], key=lambda p: (p["tenor_days"], p["title"]))


def instrument_mix(current: list[HubOffer]) -> list[dict]:
    out = []
    current = latest_results_only(current)
    for key, label, types in MIX_GROUPS:
        rows = [o for o in current if o.instrument_type in types]
        if rows:
            out.append({"key": key, "label": label, "count": len(rows), "is_test_data": any(o.is_test_data for o in rows)})
    return out


def tbill_stop_rates(all_public: list[HubOffer]) -> list[dict]:
    """One series per tenor (91, 182, 364 days): stop rate by auction date."""
    by_tenor: dict[int, dict[str, HubOffer]] = {}
    for o in _tbills(all_public):
        by_tenor.setdefault(int(o.fields["tenor_days"]), {})[o.fields["auction_date"]] = o
    series = []
    for tenor in sorted(by_tenor):
        pts = [{"date": d, "value_pct": str(o.fields["stop_rate_pct"]), "slug": o.slug, "is_test_data": o.is_test_data}
               for d, o in sorted(by_tenor[tenor].items())]
        series.append({"key": f"{tenor}d", "label": f"{tenor} days", "tenor_days": tenor,
                       "rate_type": ins.RATE_DISCOUNT, "points": pts})
    return series


def savings_bond_coupons(all_public: list[HubOffer]) -> list[dict]:
    """Coupon by offer month, one column per tenor (2 and 3 years)."""
    months: dict[str, dict] = {}
    for o in all_public:
        f = o.fields or {}
        if o.instrument_type != "fgn_savings_bond" or o.status == "Withdrawn" or f.get("coupon_pct") is None:
            continue
        key = offer_month_key(o)
        if not key or f.get("tenor_years") is None:
            continue
        m = months.setdefault(key, {"month": key, "values": {}, "is_test_data": False})
        m["values"][f"{int(f['tenor_years'])}y"] = str(f["coupon_pct"])
        m["is_test_data"] = m["is_test_data"] or o.is_test_data
    return [months[k] for k in sorted(months)][-12:]


def fund_yields(all_public: list[HubOffer]) -> dict | None:
    """Money market fund yields for the latest SEC week: ranked bars of the
    published figure, with the period it covers. No ranking words."""
    funds = [o for o in all_public if o.instrument_type == "fund" and o.status != "Withdrawn"
             and (o.fields or {}).get("valuation_date") and (o.fields or {}).get("published_return_pct") is not None
             and "money market" in str((o.fields or {}).get("fund_type") or "").lower()]
    if not funds:
        return None
    latest = max(o.fields["valuation_date"] for o in funds)
    week = [o for o in funds if o.fields["valuation_date"] == latest]
    rows = sorted(({"slug": o.slug, "name": o.name, "fund_manager": o.fields.get("fund_manager"),
                    "value_pct": str(o.fields["published_return_pct"]), "period": o.fields.get("return_period"),
                    "sec_nav_report_url": o.fields.get("sec_nav_report_url"), "is_test_data": o.is_test_data}
                   for o in week), key=lambda r: (-float(r["value_pct"]), r["name"].lower()))
    return {"valuation_date": latest, "rate_type": ins.RATE_RETURN, "rows": rows}


def build(db: Session, today: date) -> dict:
    all_public = service.public_offers(db)
    current = [o for o in all_public if not service.is_archived(o, today)]
    return {
        "today_lagos": today.isoformat(),
        "headline": headline(current, all_public, today),
        "yield_by_tenor": yield_by_tenor(current, today),
        "instrument_mix": instrument_mix(current),
        "tbill_stop_rates": tbill_stop_rates(all_public),
        "savings_bond_coupons": savings_bond_coupons(all_public),
        "fund_yields": fund_yields(all_public),
    }
