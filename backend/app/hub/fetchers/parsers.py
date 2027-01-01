"""Parsers for the four optional sources. Each turns a saved page into
Draft records in the import shape (see app/hub/importer.py), with the page
as `source_url` and the fetch date as `date_checked`.

Only figures printed on the page are taken. A column that is not there
stays empty (the site then shows "Not published"). Nothing is estimated.
Facts are recorded as fields, in Waterline's own labels; no article text
or table is copied onto a page.
"""

import re

from app.hub.fetchers import htmltable as ht

FGN = "Federal Government of Nigeria"


def _draft(source_url: str, checked: str, **rec) -> dict:
    rec = {k: v for k, v in rec.items() if v not in (None, "", [])}
    return {**rec, "source_url": source_url, "date_checked": checked, "status": "Draft"}


def _page_date(text: str, *labels: str) -> str | None:
    for label in labels:
        m = re.search(label + r"\s*[:\-–]?\s*([^.;|]{6,40})", text, re.I)
        if m:
            d = ht.parse_date(m.group(1))
            if d:
                return d
    return None


def cbn_tbills(html: str, source_url: str, checked: str) -> list[dict]:
    """CBN Treasury bill primary auction results: one record per tenor."""
    out = []
    for _, rows, before in ht.tables_with_context(html):
        head = rows[0] if rows else []
        tenor_i = ht.column(head, r"tenor")
        stop_i = ht.column(head, r"stop\s*rate")
        if tenor_i is None or stop_i is None:
            continue
        page_auction = _page_date(before, r"auction\s+date", r"auction\s+held\s+on", r"auction\s+of")
        idx = {k: ht.column(head, *p) for k, p in {
            "auction": (r"auction\s*date",), "maturity": (r"maturity",),
            "offered": (r"offer",), "subscribed": (r"subscri",), "allotted": (r"allot",),
            "true_yield": (r"true\s*yield",), "range": (r"range|bid",),
        }.items()}
        for r in rows[1:]:
            cell = lambda k: (r[idx[k]] if idx[k] is not None and idx[k] < len(r) else None)  # noqa: E731
            tenor = ht.parse_number(r[tenor_i] if tenor_i < len(r) else None)
            if tenor is None or int(tenor) not in (91, 182, 364):
                continue
            auction = ht.parse_date(cell("auction")) or page_auction
            out.append(_draft(
                source_url, checked, instrument_type="treasury_bill", name=FGN,
                auction_date=auction, tenor_days=int(tenor), maturity_date=ht.parse_date(cell("maturity")),
                amount_offered_ngn=ht.naira(cell("offered"), head[idx["offered"]]) if idx["offered"] is not None else None,
                amount_subscribed_ngn=ht.naira(cell("subscribed"), head[idx["subscribed"]]) if idx["subscribed"] is not None else None,
                amount_allotted_ngn=ht.naira(cell("allotted"), head[idx["allotted"]]) if idx["allotted"] is not None else None,
                stop_rate_pct=ht.percent(r[stop_i] if stop_i < len(r) else None),
                true_yield_pct=ht.percent(cell("true_yield")),
                bid_range=cell("range"),
            ))
    return out


def dmo_fgn_bonds(html: str, source_url: str, checked: str) -> list[dict]:
    """DMO FGN bond auction results: one record per bond."""
    out = []
    for _, rows, before in ht.tables_with_context(html):
        head = rows[0] if rows else []
        bond_i = ht.column(head, r"^bond|security|description|series")
        marginal_i = ht.column(head, r"marginal")
        if bond_i is None or marginal_i is None:
            continue
        page_auction = _page_date(before, r"auction\s+date", r"auction\s+held\s+on", r"auction\s+of")
        idx = {k: ht.column(head, *p) for k, p in {
            "auction": (r"auction\s*date",), "coupon": (r"coupon",), "tenor": (r"tenor",), "maturity": (r"maturity",),
            "offered": (r"offer",), "subscribed": (r"subscri",), "allotted": (r"allot",),
        }.items()}
        for r in rows[1:]:
            cell = lambda k: (r[idx[k]] if idx[k] is not None and idx[k] < len(r) else None)  # noqa: E731
            series = r[bond_i].strip() if bond_i < len(r) else ""
            if not series or re.match(r"total", series, re.I):
                continue
            out.append(_draft(
                source_url, checked, instrument_type="fgn_bond", name=FGN, series=series,
                auction_date=ht.parse_date(cell("auction")) or page_auction,
                coupon_pct=ht.percent(cell("coupon")), tenor=cell("tenor"),
                maturity_date=ht.parse_date(cell("maturity")),
                amount_offered_ngn=ht.naira(cell("offered"), head[idx["offered"]]) if idx["offered"] is not None else None,
                amount_subscribed_ngn=ht.naira(cell("subscribed"), head[idx["subscribed"]]) if idx["subscribed"] is not None else None,
                amount_allotted_ngn=ht.naira(cell("allotted"), head[idx["allotted"]]) if idx["allotted"] is not None else None,
                marginal_rate_pct=ht.percent(r[marginal_i] if marginal_i < len(r) else None),
            ))
    return out


def dmo_savings_bonds(html: str, source_url: str, checked: str) -> list[dict]:
    """DMO FGN Savings Bond offer: one record per tenor (two and three years)."""
    text = ht.page_text(html)
    m = re.search(r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{4})", text)
    offer_month = f"{m.group(1)} {m.group(2)}" if m else None
    terms: dict[str, str] = {}
    coupons: list[tuple[int, str]] = []
    for _, rows, _ in ht.tables_with_context(html):
        head = rows[0] if rows else []
        coupon_i = ht.column(head, r"coupon")
        tenor_i = ht.column(head, r"tenor|bond|description")
        if coupon_i is not None and tenor_i is not None and len(head) > 1:
            for r in rows[1:]:
                tm = re.search(r"(\d)\s*-?\s*year|(two|three)\s*-?\s*year", " ".join(r), re.I)
                if not tm:
                    continue
                years = int(tm.group(1)) if tm.group(1) else {"two": 2, "three": 3}[tm.group(2).lower()]
                value = ht.percent(r[coupon_i] if coupon_i < len(r) else None)
                if years in (2, 3) and value:
                    coupons.append((years, value))
        else:
            terms.update(ht.key_values(rows))

    def term(*names):
        for k, v in terms.items():
            if any(re.search(n, k) for n in names):
                return v
        return None

    opening, closing = ht.parse_date(term(r"open")), ht.parse_date(term(r"clos"))
    out = []
    for years, value in coupons:
        out.append(_draft(
            source_url, checked, instrument_type="fgn_savings_bond", name=FGN,
            opening_date=opening, closing_date=closing, offer_month=offer_month, tenor_years=years, coupon_pct=value,
            settlement_date=ht.parse_date(term(r"settle")),
            minimum_subscription_ngn=ht.naira(term(r"minimum")),
            maximum_subscription_ngn=ht.naira(term(r"maximum")),
            coupon_payment_dates=term(r"coupon payment"),
        ))
    return out


def sec_weekly_nav(html: str, source_url: str, checked: str) -> list[dict]:
    """SEC weekly net asset value report: one record per fund, with the
    fund type from the section heading and the week's valuation date."""
    text = ht.page_text(html)
    week = _page_date(text, r"week\s+end(?:ed|ing)", r"valuation\s+date", r"as\s+at")
    out = []
    for heading, rows, _ in ht.tables_with_context(html):
        head = rows[0] if rows else []
        name_i = ht.column(head, r"fund\s*name|scheme|^fund$")
        if name_i is None:
            continue
        idx = {k: ht.column(head, *p) for k, p in {
            "manager": (r"manager",), "nav": (r"net\s*asset\s*value|^nav",), "price": (r"unit\s*price", r"bid"),
            "yield": (r"yield|return",),
        }.items()}
        fund_type = re.sub(r"\s*\(.*\)$", "", heading).strip() or None
        for r in rows[1:]:
            cell = lambda k: (r[idx[k]] if idx[k] is not None and idx[k] < len(r) else None)  # noqa: E731
            name = r[name_i].strip() if name_i < len(r) else ""
            if not name or re.match(r"total", name, re.I):
                continue
            yield_header = head[idx["yield"]] if idx["yield"] is not None else ""
            out.append(_draft(
                source_url, checked, instrument_type="fund", name=name, fund_manager=cell("manager"), fund_type=fund_type,
                nav_ngn=ht.naira(cell("nav"), head[idx["nav"]]) if idx["nav"] is not None else None,
                unit_price_ngn=ht.percent(cell("price")),
                published_return_pct=ht.percent(cell("yield")),
                return_period=(f"{yield_header}, as published in the SEC weekly report" if cell("yield") else None),
                valuation_date=week, sec_nav_report_url=source_url,
            ))
    return out
