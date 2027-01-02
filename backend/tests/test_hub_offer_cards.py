"""Investment hub offer cards fix (2 Jan 2027): fund offers with a closing
date count as open, fund labels come from the fund type, money market funds
have no tenor, a public summary is shown while private notes stay private,
empty fields are left out of offer pages, and the importer takes every fund
field.

Uses the phase 1 `hub` client (Brevo mocked, network blocked, Lagos date
fixed per test).
"""

from datetime import date

import pytest

from tests.conftest import requires_db
from tests.test_hub import ADM, PUB, approve, features, hub  # noqa: F401  (hub is a fixture)

pytestmark = requires_db

PROSHARE = "https://www.proshare.co/articles/nigeria-s-financial-market-offerings-this-week-from-december-30-2026"
SEC = "https://sec.gov.ng/documents/1552/Net_Asset_Value_and_Unit_Price_as_at_18th_December_2026.XLSX"
PRIVATE_NOTE = "Collected by phone from the arranger desk"


def fsdh_record(**kw):
    """The corrected FSDH record, as saved for later use (Draft)."""
    rec = {
        "instrument_type": "fund", "fund_name": "FSDH Infrastructure Debt Fund Series 1",
        "opening_date": "2026-07-20", "closing_date": "2027-01-07",
        "fund_manager": "FSDH Asset Management Limited",
        "fund_type": "Infrastructure fund (closed-ended collective investment scheme)",
        "unit_price_ngn": "100", "tenor_years": 10, "maximum_offer_size_ngn": 20000000000,
        "target_return": "300–500 bps over the FGN 10-year bond benchmark",
        "public_summary": "Closed-ended infrastructure debt fund. Target return is a target, not a published yield.",
        "nav_ngn": None, "published_return_pct": None, "minimum_subscription_ngn": None, "fees": None,
        "redemption_terms": None, "source_url": PROSHARE, "notes": PRIVATE_NOTE, "date_checked": "2027-01-02",
        "status": "Draft",
    }
    rec.update(kw)
    return rec


def mmf_record(name="Coral Money Market Fund", **kw):
    rec = {"instrument_type": "fund", "fund_name": name, "fund_manager": "FSDH Asset Management Ltd",
           "fund_type": "Money market fund", "nav_ngn": 126219915760, "unit_price_ngn": "100",
           "published_return_pct": "20.1454", "return_period": "SEC weekly yield", "valuation_date": "2026-12-18",
           "source_url": SEC, "notes": "Latest data, not an open offer.", "date_checked": "2027-01-02", "status": "Draft"}
    rec.update(kw)
    return rec


def do_import(hub, records):
    r = hub.post("/hub/admin/import", json=records, headers=ADM)
    assert r.status_code == 200, r.text
    return r.json()


def import_and_approve(hub, records):
    report = do_import(hub, records)
    assert report["rejected"] == [], report["rejected"]
    rows = {o["name"]: o for o in hub.get("/hub/admin/offers", headers=ADM).json()["offers"]}
    for row in rows.values():
        approve(hub, row["id"])
    return rows


def tiles(hub):
    return {t["key"]: t for t in hub.get("/hub/public/trends", headers=PUB).json()["headline"]}


def test_importer_takes_every_fund_field(hub):
    hub.state["today"] = date(2027, 1, 2)
    rec = fsdh_record(minimum_subscription_ngn="5,000,000", fees="1% management fee a year",
                      redemption_terms="Closed-ended: no redemption before maturity",
                      rating={"agency": "Agusto", "grade": "A", "expiry": "2027-06-30", "belongs_to": "issuer"})
    report = do_import(hub, [rec])
    assert report["rejected"] == [] and len(report["created"]) == 1
    row = hub.get("/hub/admin/offers", headers=ADM).json()["offers"][0]
    assert row["stored_status"] == "Draft" and row["approved_at"] is None
    f = row["fields"]
    assert f["minimum_subscription_ngn"] == 5000000
    assert f["fees"] == "1% management fee a year"
    assert f["redemption_terms"].startswith("Closed-ended")
    assert f["ratings"] == [{"agency": "Agusto", "grade": "A", "expiry": "2027-06-30", "belongs_to": "issuer", "expired": False}]
    assert f["tenor_years"] == 10 and f["maximum_offer_size_ngn"] == 20000000000
    assert f["target_return"] == "300–500 bps over the FGN 10-year bond benchmark"
    assert f["public_summary"].startswith("Closed-ended infrastructure debt fund")
    assert row["notes"] == PRIVATE_NOTE  # admin sees the private notes
    # A list of ratings under the usual key also works, and bad figures are rejected with a reason.
    ok = do_import(hub, [mmf_record("Other Fund", ratings=[{"agency": "GCR", "grade": "AA", "belongs_to": "parent"}])])
    assert ok["rejected"] == []
    bad = do_import(hub, [fsdh_record(fund_name="Bad Size Fund", maximum_offer_size_ngn="N20bn")])
    assert "Maximum offer size" in bad["rejected"][0]["reason"]


def test_fsdh_fund_offer_is_open_labelled_by_fund_type_and_counted(hub):
    hub.state["today"] = date(2027, 1, 2)
    import_and_approve(hub, [fsdh_record(), mmf_record()])
    offers = {o["name"]: o for o in hub.get("/hub/public/offers", headers=PUB).json()["offers"]}
    fsdh = offers["FSDH Infrastructure Debt Fund Series 1"]
    assert fsdh["status"] == "Open" and fsdh["time_limited"] is True and fsdh["is_archived"] is False
    assert fsdh["instrument_label"] == "Infrastructure fund (closed-ended)"
    assert fsdh["instrument_type_label"] == "Money market or mutual fund"
    assert fsdh["closing_date"] == "2027-01-07"
    assert fsdh["tenor_years"] == 10 and fsdh["tenor_days"] == 3650 and fsdh["tenor_band"] == "over_3_years"
    assert fsdh["fields"]["unit_price_ngn"] == "100"
    assert fsdh["fields"]["maximum_offer_size_ngn"] == 20000000000
    # The target is its own labelled field: never a published rate or yield.
    assert fsdh["rates"] == []
    assert fsdh["fields"]["target_return"] == "300–500 bps over the FGN 10-year bond benchmark"
    assert "out_of_date" not in fsdh  # an offer, not a latest-data row
    # Sorted first (nearest closing date) and on the homepage's closing-soon list.
    assert list(offers)[0] == "FSDH Infrastructure Debt Fund Series 1"
    soon = hub.get("/hub/public/closing-soon", headers=PUB).json()["offers"]
    assert [o["name"] for o in soon] == ["FSDH Infrastructure Debt Fund Series 1"]
    t = tiles(hub)
    assert t["open_offers"]["value"] == 1
    assert t["closing_this_week"]["value"] == 1
    # The money market fund keeps its label and its latest-data behaviour.
    coral = offers["Coral Money Market Fund"]
    assert coral["instrument_label"] == "Money market fund"
    assert coral["status"] == "Latest published data" and coral["time_limited"] is False


def test_fund_offer_closes_after_its_closing_date_lagos_time(hub):
    hub.state["today"] = date(2027, 1, 2)
    rows = import_and_approve(hub, [fsdh_record()])
    slug = rows["FSDH Infrastructure Debt Fund Series 1"]["slug"]
    hub.state["today"] = date(2027, 1, 7)  # closing day: still open and counted
    assert hub.get(f"/hub/public/offers/{slug}", headers=PUB).json()["status"] == "Open"
    assert tiles(hub)["open_offers"]["value"] == 1
    hub.state["today"] = date(2027, 1, 8)  # the day after: closed and archived, like any offer
    assert hub.get("/hub/public/offers", headers=PUB).json()["offers"] == []
    assert hub.get("/hub/public/closing-soon", headers=PUB).json()["offers"] == []
    archived = hub.get("/hub/public/archive", headers=PUB).json()["offers"]
    assert [o["slug"] for o in archived] == [slug] and archived[0]["status"] == "Closed"
    assert tiles(hub)["open_offers"]["value"] == 0
    # Before its opening date a fund offer is "Not yet open" and is not counted.
    hub.state["today"] = date(2026, 7, 1)
    assert hub.get(f"/hub/public/offers/{slug}", headers=PUB).json()["status"] == "Not yet open"
    assert tiles(hub)["open_offers"]["value"] == 0


def test_fund_without_closing_date_still_shows_latest_data_and_needs_none(hub):
    hub.state["today"] = date(2027, 1, 2)
    rows = import_and_approve(hub, [mmf_record()])
    row = rows["Coral Money Market Fund"]
    assert "closing_missing" not in [c["code"] for c in row["checks"]]
    public = hub.get(f"/hub/public/offers/{row['slug']}", headers=PUB).json()
    assert public["status"] == "Latest published data" and public["data_date"] == "2026-12-18"
    assert tiles(hub)["open_offers"]["value"] == 0


def test_fund_label_falls_back_to_the_type_label_without_a_fund_type(hub):
    hub.state["today"] = date(2027, 1, 2)
    rows = import_and_approve(hub, [mmf_record("Nameless Type Fund", fund_type=None)])
    public = hub.get(f"/hub/public/offers/{rows['Nameless Type Fund']['slug']}", headers=PUB).json()
    assert public["instrument_label"] == "Money market or mutual fund"


def test_money_market_funds_never_have_a_tenor(hub):
    hub.state["today"] = date(2027, 1, 2)
    report = do_import(hub, [mmf_record(tenor_years=1)])
    row = hub.get("/hub/admin/offers", headers=ADM).json()["offers"][0]
    assert "money_market_tenor" in [c["code"] for c in row["checks"] if c["level"] == "warning"]
    approve(hub, row["id"])
    public = hub.get(f"/hub/public/offers/{report['created'][0]['slug']}", headers=PUB).json()
    assert public["tenor_days"] is None and public["tenor_years"] is None and public["tenor_band"] is None
    assert "tenor_years" not in public["fields"]
    filtered = hub.get("/hub/public/offers?tenor=271_364", headers=PUB).json()["offers"]
    assert filtered == []


def test_public_summary_is_public_and_private_notes_stay_private(hub):
    hub.state["today"] = date(2027, 1, 2)
    features(hub, search_pages=True)
    rows = import_and_approve(hub, [fsdh_record()])
    slug = rows["FSDH Infrastructure Debt Fund Series 1"]["slug"]
    public = hub.get(f"/hub/public/offers/{slug}", headers=PUB).json()
    assert public["public_summary"].startswith("Closed-ended infrastructure debt fund")
    assert "notes" not in public
    bodies = [
        hub.get("/hub/public/offers", headers=PUB).text,
        hub.get("/hub/public/closing-soon", headers=PUB).text,
        hub.get(f"/hub/public/offers/{slug}", headers=PUB).text,
        hub.get(f"/hub/pages/offers/{slug}/", headers=PUB).text,
    ]
    for body in bodies:
        assert PRIVATE_NOTE not in body
    assert "Closed-ended infrastructure debt fund" in bodies[3]
    # Admin still sees the private notes.
    admin = hub.get("/hub/admin/offers", headers=ADM).json()["offers"][0]
    assert admin["notes"] == PRIVATE_NOTE


def test_public_summary_is_kept_short(hub):
    hub.state["today"] = date(2027, 1, 2)
    report = do_import(hub, [fsdh_record(public_summary="x" * 401)])
    assert report["created"] == [] and "Summary: too long" in report["rejected"][0]["reason"]
    assert do_import(hub, [fsdh_record(public_summary="x" * 400)])["rejected"] == []


def test_offer_page_leaves_out_empty_fields(hub):
    hub.state["today"] = date(2027, 1, 2)
    features(hub, search_pages=True)
    rows = import_and_approve(hub, [fsdh_record()])
    page = hub.get(f"/hub/pages/offers/{rows['FSDH Infrastructure Debt Fund Series 1']['slug']}/", headers=PUB).text
    assert "Not published" not in page
    assert "Closing date (Lagos)</dt><dd>7 Jan 2027" in page
    assert "Tenor (years)</dt><dd>10" in page
    assert "Maximum offer size (₦)</dt><dd>₦20,000,000,000" in page
    assert "Target return (as stated)</dt><dd>300–500 bps over the FGN 10-year bond benchmark" in page
    assert "Minimum subscription" not in page and "Net asset value" not in page
    assert "Infrastructure fund (closed-ended)" in page


@pytest.mark.parametrize("fund_type,label", [
    ("Infrastructure fund (closed-ended collective investment scheme)", "Infrastructure fund (closed-ended)"),
    ("Money market fund", "Money market fund"),
    ("collective investment scheme", "Money market or mutual fund"),
    ("real estate fund", "Real estate fund"),
    ("", "Money market or mutual fund"),
])
def test_type_label_from_fund_type(fund_type, label):
    from app.hub import instruments as ins
    assert ins.type_label(ins.FUND, {"fund_type": fund_type}) == label
    assert ins.type_label(ins.COMMERCIAL_PAPER, {"fund_type": fund_type}) == "Commercial paper"


# --- fund factsheets (addendum) ----------------------------------------------

FACTSHEET_PRIVATE = "Search excerpt only; page did not load"


def factsheet(name, **kw):
    """One record shaped like 2027-01-02-factsheets.json (no instrument_type,
    source_url or date_checked)."""
    rec = {"fund_name": name, "fund_manager": None, "minimum_subscription_ngn": None, "minimum_additional_ngn": None,
           "fees": None, "redemption_terms": None, "rating": None, "rating_agency": None,
           "sources": {}, "source_dates": {}, "notes": None}
    rec.update(kw)
    return rec


FACTSHEETS = [
    factsheet("FSDH Infrastructure Debt Fund Series 1", fund_manager="FSDH Asset Management Limited",
              minimum_subscription_ngn=10000000, minimum_additional_ngn=5000000,
              fees="Annual management charge of not more than 2.0% of NAV",
              redemption_terms="Closed-ended, 10-year tenor",
              sources={"minimum_subscription_ngn": "https://www.fsdhaml.com/commitment-form.pdf",
                       "fees": "https://www.fsdhaml.com/prospectus.pdf"},
              source_dates={"minimum_subscription_ngn": "January 2025", "fees": "January 2025"},
              notes="The 2.0% management fee is a cap."),
    factsheet("Coral Money Market Fund", minimum_subscription_ngn=5000, rating="Aa-(f)", rating_agency="Agusto & Co",
              redemption_terms="30-day minimum holding period",
              sources={"rating": "https://www.agusto.com/ratings/coral"},
              source_dates={"rating": "Agusto release of 22 Jul 2026, expires 25 Jun 2027"}),
    factsheet("Stanbic IBTC Money Market Fund", fund_manager="Stanbic IBTC Asset Mgt. Limited", minimum_subscription_ngn=5000,
              rating="Aa-(f)", rating_agency="Agusto & Co",
              source_dates={"rating": "Agusto release of 4 Feb 2026, expired 31 Dec 2026"}, notes=FACTSHEET_PRIVATE),
    factsheet("Meristem Money Market Fund", minimum_subscription_ngn=10000, rating="A+(f)", rating_agency="Agusto & Co",
              source_dates={"rating": "Agusto release, expires 21 Nov 2026"}),
    factsheet("Lapsed Note Money Market Fund", rating="A(f)", rating_agency="GCR",
              source_dates={"rating": "GCR note says the rating has expired"}),
    factsheet("Empty Money Market Fund"),
    factsheet("Not In The Tracker Fund", minimum_subscription_ngn=1000),
]


def base_rows():
    return [fsdh_record(), mmf_record(), mmf_record("Stanbic IBTC Money Market Fund"), mmf_record("Meristem Money Market Fund"),
            mmf_record("Lapsed Note Money Market Fund"), mmf_record("Empty Money Market Fund")]


def public_by_name(hub):
    return {o["name"]: o for o in hub.get("/hub/public/offers", headers=PUB).json()["offers"]}


def test_factsheet_file_merges_onto_draft_funds_without_erasing(hub):
    hub.state["today"] = date(2027, 1, 2)
    do_import(hub, base_rows())
    report = do_import(hub, FACTSHEETS)
    assert [x["title"] for x in report["factsheets_unmatched"]] == ["Not In The Tracker Fund"]
    assert [x["title"] for x in report["rejected"]] == ["Not In The Tracker Fund"]
    assert len(report["updated"]) == 5 and report["created"] == [] and report["drafts_for_approved"] == []
    assert [x["title"] for x in report["unchanged"]] == ["Empty Money Market Fund"]
    rows = {o["name"]: o for o in hub.get("/hub/admin/offers", headers=ADM).json()["offers"]}
    assert len(rows) == 6  # merged, not added
    fsdh = rows["FSDH Infrastructure Debt Fund Series 1"]
    assert fsdh["closing_date"] == "2027-01-07" and fsdh["opening_date"] == "2026-07-20"
    f = fsdh["fields"]
    assert f["tenor_years"] == 10 and f["maximum_offer_size_ngn"] == 20000000000 and f["unit_price_ngn"] == "100"
    assert f["minimum_subscription_ngn"] == 10000000 and f["minimum_additional_ngn"] == 5000000
    assert f["fees"].startswith("Annual management charge")
    assert f["field_sources"]["minimum_subscription_ngn"] == {"url": "https://www.fsdhaml.com/commitment-form.pdf", "as_of": "January 2025"}
    assert fsdh["source_url"] == PROSHARE and fsdh["source_checked_on"] == "2027-01-02"
    assert PRIVATE_NOTE in fsdh["notes"] and "The 2.0% management fee is a cap." in fsdh["notes"]
    coral = rows["Coral Money Market Fund"]["fields"]
    # NAV, return and its date survive: nulls in the factsheet erase nothing.
    assert coral["nav_ngn"] == 126219915760 and coral["published_return_pct"] == "20.1454"
    assert coral["valuation_date"] == "2026-12-18" and coral["fund_manager"] == "FSDH Asset Management Ltd"
    assert coral["ratings"] == [{"agency": "Agusto & Co", "grade": "Aa-(f)", "expiry": "2027-06-25", "belongs_to": "issuer", "expired": False}]
    stanbic = rows["Stanbic IBTC Money Market Fund"]
    assert stanbic["fields"]["fund_manager"] == "Stanbic IBTC Asset Mgt. Limited"
    assert stanbic["fields"]["ratings"][0]["expiry"] == "2026-12-31"
    assert rows["Meristem Money Market Fund"]["fields"]["ratings"][0]["expiry"] == "2026-11-21"
    # Importing the same file again changes nothing.
    again = do_import(hub, FACTSHEETS)
    assert again["updated"] == [] and len(again["unchanged"]) == 6


def test_factsheet_changes_to_approved_funds_land_as_drafts_and_are_applied_as_updates(hub):
    hub.state["today"] = date(2027, 1, 2)
    import_and_approve(hub, base_rows())
    before = public_by_name(hub)
    report = do_import(hub, FACTSHEETS)
    assert len(report["drafts_for_approved"]) == 5 and report["updated"] == []
    # Nothing public changed yet: the Drafts are not public and the approved rows are untouched.
    assert public_by_name(hub) == before
    drafts = [o for o in hub.get("/hub/admin/offers", headers=ADM).json()["offers"] if o["stored_status"] == "Draft"]
    assert len(drafts) == 5 and all(d["duplicate_of"] for d in drafts)
    assert all("duplicate" in [c["code"] for c in d["checks"]] for d in drafts)  # plain Approve stays blocked
    # Approve one as an update, then the rest in one step.
    stanbic = next(d for d in drafts if d["name"] == "Stanbic IBTC Money Market Fund")
    r = hub.post(f"/hub/admin/offers/{stanbic['id']}/approve-update", headers=ADM)
    assert r.status_code == 200, r.text
    assert r.json()["slug"] == before["Stanbic IBTC Money Market Fund"]["slug"]
    bulk = hub.post("/hub/admin/offers/approve-updates", json={}, headers=ADM).json()
    assert len(bulk["applied"]) == 4 and bulk["refused"] == []
    rows = hub.get("/hub/admin/offers", headers=ADM).json()["offers"]
    assert len(rows) == 6 and all(o["stored_status"] == "Approved" for o in rows)  # no duplicate rows left
    after = public_by_name(hub)
    assert sorted(after) == sorted(before)
    assert {n: o["slug"] for n, o in after.items()} == {n: o["slug"] for n, o in before.items()}
    assert after["Coral Money Market Fund"]["minimum_subscription_ngn"] == 5000
    assert after["Coral Money Market Fund"]["fields"]["published_return_pct"] == "20.1454"
    fsdh = after["FSDH Infrastructure Debt Fund Series 1"]
    assert fsdh["status"] == "Open" and fsdh["tenor_years"] == 10 and fsdh["minimum_subscription_ngn"] == 10000000
    assert tiles(hub)["open_offers"]["value"] == 1
    for o in after.values():
        assert "notes" not in o
    assert FACTSHEET_PRIVATE not in hub.get("/hub/public/offers", headers=PUB).text
    events = [e for e in hub.get("/hub/admin/events", headers=ADM).json()["events"] if e["action"] == "offer_update_approved"]
    assert len(events) == 5 and all(e["detail"]["changed"] for e in events)


def test_approve_update_keeps_the_approval_rules(hub):
    hub.state["today"] = date(2027, 1, 2)
    rows = import_and_approve(hub, [mmf_record()])
    plain = hub.post(f"/hub/admin/offers/{rows['Coral Money Market Fund']['id']}/approve-update", headers=ADM)
    assert plain.status_code == 409  # a published row is not a Draft update
    lonely = do_import(hub, [mmf_record("Brand New Fund")])
    new_id = next(o["id"] for o in hub.get("/hub/admin/offers", headers=ADM).json()["offers"] if o["name"] == "Brand New Fund")
    assert lonely["created"] and hub.post(f"/hub/admin/offers/{new_id}/approve-update", headers=ADM).status_code == 409
    # An update that fails a check stays a Draft (here: closing before opening).
    do_import(hub, [mmf_record(opening_date="2027-01-10", closing_date="2027-01-05")])
    draft = next(o for o in hub.get("/hub/admin/offers", headers=ADM).json()["offers"] if o["duplicate_of"])
    r = hub.post(f"/hub/admin/offers/{draft['id']}/approve-update", headers=ADM)
    assert r.status_code == 422 and "dates_order" in [c["code"] for c in r.json()["detail"]["checks"]]
    bulk = hub.post("/hub/admin/offers/approve-updates", json={}, headers=ADM).json()
    assert bulk["applied"] == [] and len(bulk["refused"]) == 1
    # Admin credentials are required.
    assert hub.post("/hub/admin/offers/approve-updates", json={}).status_code == 401


def test_expired_ratings_never_show_as_current(hub):
    hub.state["today"] = date(2027, 1, 2)
    features(hub, search_pages=True)
    import_and_approve(hub, base_rows())
    do_import(hub, FACTSHEETS)
    assert len(hub.post("/hub/admin/offers/approve-updates", json={}, headers=ADM).json()["applied"]) == 5
    pub = public_by_name(hub)
    for name in ("Stanbic IBTC Money Market Fund", "Meristem Money Market Fund", "Lapsed Note Money Market Fund"):
        o = pub[name]
        assert o["fields"]["ratings"][0]["expired"] is True, name
        assert len(o["expired_ratings"]) == 1, name
        page = hub.get(f"/hub/pages/offers/{o['slug']}/", headers=PUB).text
        assert "expired" in page and "expiry " not in page, name
    coral = pub["Coral Money Market Fund"]
    assert coral["fields"]["ratings"][0]["expired"] is False and coral["expired_ratings"] == []
    page = hub.get(f"/hub/pages/offers/{coral['slug']}/", headers=PUB).text
    assert "Agusto &amp; Co Aa-(f) (Issuer&#x27;s rating; expiry 25 Jun 2027)" in page
    assert "Source: Rating</dt><dd><a href=\"https://www.agusto.com/ratings/coral\"" in page
    # The approval check warns about the expired ones, from the data alone.
    rows = {o["name"]: o for o in hub.get("/hub/admin/offers", headers=ADM).json()["offers"]}
    assert "rating_expired" in [c["code"] for c in rows["Meristem Money Market Fund"]["checks"]]
    assert "rating_expired" not in [c["code"] for c in rows["Coral Money Market Fund"]["checks"]]
    # A rating still current today expires by date: the same row turns expired later.
    hub.state["today"] = date(2027, 6, 26)
    assert hub.get(f"/hub/public/offers/{coral['slug']}", headers=PUB).json()["fields"]["ratings"][0]["expired"] is True


@pytest.mark.parametrize("text,iso", [
    ("Agusto release, expires 21 Nov 2026", "2026-11-21"),
    ("Agusto release of 4 Feb 2026, expired 31 Dec 2026", "2026-12-31"),
    ("Agusto release of 18 Sep 2026, expires 20 Aug 2027", "2027-08-20"),
    ("expires on 3 September 2027", "2027-09-03"),
    ("September 2026", None),
    ("3 Dec 2026 (GCR action of 2 Dec 2026)", None),
    (None, None),
])
def test_rating_expiry_read_from_the_source_date(text, iso):
    from app.hub import checks
    assert checks.expiry_from_text(text) == iso


def test_factsheet_record_with_an_unknown_field_is_rejected(hub):
    hub.state["today"] = date(2027, 1, 2)
    do_import(hub, [mmf_record()])
    report = do_import(hub, [factsheet("Coral Money Market Fund", nav_ngn=1)])
    assert "Fields not used in a fund factsheet: nav_ngn" in report["rejected"][0]["reason"]


# --- rates rounded for display (2 Jan 2027) ----------------------------------

@pytest.mark.parametrize("value,shown", [
    ("13.905", "13.91%"), ("13.90500", "13.91%"), ("13.9049", "13.90%"), ("17.7200", "17.72%"),
    ("22", "22.00%"), ("22.0001", "22.00%"), ("1.005", "1.01%"), ("99.995", "100.00%"),
    ("-1.005", "-1.01%"), ("-0.004", "0.00%"), (17.72, "17.72%"),
])
def test_rate_text_rounds_half_up_to_2_decimals(value, shown):
    from app.hub import service
    assert service.rate_text(value) == shown


def test_a_13_905_rate_shows_13_91_while_the_stored_and_api_value_stays_13_905(hub):
    from app.hub import emails
    hub.state["today"] = date(2027, 1, 2)
    features(hub, search_pages=True)
    rows = import_and_approve(hub, [mmf_record(published_return_pct="13.905")])
    row = rows["Coral Money Market Fund"]
    assert row["fields"]["published_return_pct"] == "13.905"
    api = hub.get(f"/hub/public/offers/{row['slug']}", headers=PUB).json()
    offer = api.get("offer", api)
    assert [r["value_pct"] for r in offer["rates"]] == ["13.905"]
    page = hub.get(f"/hub/pages/offers/{row['slug']}/", headers=PUB).text
    assert "13.91%" in page and "13.905" not in page
    assert emails._rate_line(offer).endswith(": 13.91%")
    again = {o["name"]: o for o in hub.get("/hub/admin/offers", headers=ADM).json()["offers"]}
    assert again["Coral Money Market Fund"]["fields"]["published_return_pct"] == "13.905"
