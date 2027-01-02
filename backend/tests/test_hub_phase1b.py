"""Investment hub phase 1b: daily data import, optional fetchers (off by
default) and chart data built from approved rows only.

Uses the phase 1 `hub` client (Brevo mocked, urlopen blocked so any live
network call fails the test, Lagos date fixed at 20 Nov 2026).
"""

import json
from datetime import date
from pathlib import Path

import pytest

from tests.conftest import requires_db
from tests.test_hub import ADM, PUB, approve, create, hub  # noqa: F401  (hub is a fixture)

FIXTURES = Path(__file__).parent / "fixtures" / "hub"
PROSHARE = "https://proshare.co/articles/nigerias-financial-market-offerings-this-week-from-november-25-2026"
SOURCE = "https://www.example.org/offer-notice"


def fixture_records(name="offers-test-rows.json"):
    return json.loads((FIXTURES / name).read_text())


def do_import(hub, records, dry_run=False):
    r = hub.post("/hub/admin/import" + ("?dry_run=true" if dry_run else ""), json=records, headers=ADM)
    assert r.status_code == 200, r.text
    return r.json()


def admin_rows(hub):
    return hub.get("/hub/admin/offers", headers=ADM).json()["offers"]


def public_everything(hub):
    offers = hub.get("/hub/public/offers", headers=PUB).json()["offers"]
    archive = hub.get("/hub/public/archive", headers=PUB).json()["offers"]
    trends = hub.get("/hub/public/trends", headers=PUB).json()
    return offers, archive, trends


def tbill(auction="2026-11-18", tenor=91, stop="15.00", **kw):
    rec = {"instrument_type": "treasury_bill", "name": "Federal Government of Nigeria", "auction_date": auction,
           "tenor_days": tenor, "stop_rate_pct": stop, "source_url": SOURCE, "date_checked": "2026-11-19", "status": "Draft"}
    rec.update(kw)
    return rec


# --- import -------------------------------------------------------------------

@requires_db
def test_valid_file_creates_drafts_only_and_nothing_is_public(hub):
    report = do_import(hub, fixture_records())
    assert [len(report[k]) for k in ("created", "updated", "drafts_for_approved", "rejected")] == [4, 0, 0, 0]
    rows = admin_rows(hub)
    assert len(rows) == 4
    for row in rows:
        assert row["stored_status"] == "Draft" and row["approved_at"] is None
        assert row["is_test_data"] is True and row["origin"] == "import"
        assert row["source_url"] == PROSHARE and row["source_checked_on"] == "2027-01-02"
    # Every imported record ran the phase 1 checks: both Agro-Eknor tranches pass the yield check.
    agro = [c for c in report["created"] if c["title"].startswith("Agro-Eknor")]
    assert len(agro) == 2 and all("yield_mismatch" not in [i["code"] for i in c["checks"]] for c in agro)
    # Nothing imported appears publicly before approval.
    offers, archive, trends = public_everything(hub)
    assert offers == [] and archive == []
    assert trends["headline"] == [] and trends["yield_by_tenor"] == [] and trends["instrument_mix"] == []
    for row in rows:
        assert hub.get(f"/hub/public/offers/{row['slug']}", headers=PUB).status_code == 404


@requires_db
def test_record_without_a_source_is_rejected_and_listed(hub):
    records = fixture_records()
    del records[0]["source_url"]
    records[1]["source_url"] = "   "
    report = do_import(hub, records)
    assert len(report["created"]) == 2
    assert [(r["index"], r["title"]) for r in report["rejected"]] == [(1, "Agro-Eknor Series 1 Tranche A"), (2, "Agro-Eknor Series 1 Tranche B")]
    assert all("No source link" in r["reason"] for r in report["rejected"])
    assert len(admin_rows(hub)) == 2


@requires_db
def test_bad_records_are_rejected_with_a_reason_and_the_rest_import(hub):
    report = do_import(hub, [
        {"instrument_type": "private_deal", "name": "X", "source_url": SOURCE},
        {"instrument_type": "commercial_paper", "name": "Y", "source_url": SOURCE + "?utm_source=x"},
        {"instrument_type": "commercial_paper", "name": "Z", "source_url": SOURCE, "made_up_field": 1},
        {"instrument_type": "commercial_paper", "name": "W", "source_url": SOURCE, "yield_pct": "lots"},
        "not a record",
        tbill(),
    ])
    reasons = [r["reason"] for r in report["rejected"]]
    assert len(reasons) == 5 and len(report["created"]) == 1
    assert "Private deals cannot be added" in reasons[0]
    assert "tracking or referral codes" in reasons[1]
    assert "made_up_field" in reasons[2]
    assert "enter a number" in reasons[3]


@requires_db
def test_a_status_other_than_draft_in_the_file_is_ignored(hub):
    report = do_import(hub, [tbill(status="Approved")])
    assert report["created"][0]["status"] == "Draft"
    assert "imported as Draft" in report["status_notes"][0]["note"]
    assert admin_rows(hub)[0]["approved_at"] is None
    assert hub.get("/hub/public/offers", headers=PUB).json()["offers"] == []


@requires_db
def test_duplicate_updates_the_draft_and_shows_what_changed(hub):
    do_import(hub, fixture_records())
    records = fixture_records()
    records[1]["minimum_subscription_ngn"] = 10000000
    records[1]["date_checked"] = "2027-01-03"
    report = do_import(hub, records)
    assert len(report["created"]) == 0 and len(report["unchanged"]) == 3
    [upd] = report["updated"]
    assert upd["title"] == "Agro-Eknor Series 1 Tranche B" and upd["status"] == "Draft"
    changed = {c["field"]: (c["before"], c["after"]) for c in upd["changes"]}
    assert changed == {"Minimum subscription (₦)": (5000000, 10000000), "Date checked": ("2027-01-02", "2027-01-03")}
    rows = admin_rows(hub)
    assert len(rows) == 4
    b = [r for r in rows if r["tranche"] == "Tranche B"][0]
    assert b["fields"]["minimum_subscription_ngn"] == 10000000 and b["is_test_data"] is True


@requires_db
def test_duplicate_never_touches_an_approved_row(hub):
    first = do_import(hub, [tbill(stop="15.00")])
    row = [r for r in admin_rows(hub) if r["slug"] == first["created"][0]["slug"]][0]
    approved_at = approve(hub, row["id"])["approved_at"]
    before = hub.get(f"/hub/public/offers/{row['slug']}", headers=PUB).json()

    # The same record again: nothing to do, and the approved row is left as it is.
    same = do_import(hub, [tbill(stop="15.00")])
    assert len(same["unchanged"]) == 1 and "approved row" in same["unchanged"][0]["note"]

    # A changed figure (and a different issuer name; T-bills match on auction
    # date and tenor) lands as a new Draft flagged against the approved row.
    changed = do_import(hub, [tbill(stop="15.25", name="Central Bank of Nigeria (for FGN)")])
    [new] = changed["drafts_for_approved"]
    assert new["approved_slug"] == row["slug"] and new["status"] == "Draft"
    assert {"field": "Stop rate (discount rate, % a year)", "before": "15.00", "after": "15.25"} in new["changes"]
    assert "duplicate" in [c["code"] for c in new["checks"]]  # cannot be approved while the approved row is live

    # Importing again updates that Draft, still never the approved row.
    again = do_import(hub, [tbill(stop="15.50")])
    assert len(again["updated"]) == 1 and again["updated"][0]["slug"] == new["slug"]
    after = hub.get(f"/hub/public/offers/{row['slug']}", headers=PUB).json()
    assert after == before and after["fields"]["stop_rate_pct"] == "15.00"
    stored = [r for r in admin_rows(hub) if r["id"] == row["id"]][0]
    assert stored["stored_status"] == "Approved" and stored["approved_at"] == approved_at
    # Only the approved figure is public.
    assert [o["fields"]["stop_rate_pct"] for o in hub.get("/hub/public/offers", headers=PUB).json()["offers"]] == ["15.00"]


@requires_db
def test_dry_run_checks_the_file_and_saves_nothing(hub):
    report = do_import(hub, fixture_records(), dry_run=True)
    assert report["dry_run"] is True and len(report["created"]) == 4
    assert admin_rows(hub) == []
    events = hub.get("/hub/admin/events", headers=ADM).json()["events"]
    assert "offers_imported" not in [e["action"] for e in events]


@requires_db
def test_import_needs_the_preview_password_and_admin_credentials(hub):
    assert hub.post("/hub/admin/import", json=[], headers=PUB).status_code == 401
    assert hub.post("/hub/admin/import", json={"not": "a list"}, headers=ADM).status_code == 422


# --- chart data: approved rows only --------------------------------------------

@requires_db
def test_trends_use_approved_rows_only_and_are_empty_without_them(hub):
    do_import(hub, [tbill(tenor=91, stop="15.00"), tbill(tenor=364, stop="18.00", true_yield_pct="21.94"),
                    tbill(auction="2026-11-04", tenor=364, stop="17.50")])
    create(hub, name="Draft Issuer", fields={"yield_pct": "20", "tenor_days": 180})  # never approved
    _, _, t = public_everything(hub)
    assert t["headline"] == [] and t["tbill_stop_rates"] == [] and t["yield_by_tenor"] == []

    for row in admin_rows(hub):
        if row["instrument_type"] == "treasury_bill":
            approve(hub, row["id"])
    cp = create(hub, name="Approved Issuer", closing_date="2026-11-24",
                fields={"yield_pct": "22.0001", "discount_rate_pct": "18.9209", "tenor_days": 270, "minimum_subscription_ngn": 5000000})
    approve(hub, cp["id"])
    _, _, t = public_everything(hub)

    tiles = {x["key"]: x for x in t["headline"]}
    assert tiles["open_offers"]["value"] == 1 and tiles["open_offers"]["date"] == "2026-11-20"
    assert tiles["closing_this_week"]["value"] == 1 and tiles["closing_this_week"]["date"] == "2026-11-26"
    assert tiles["lowest_minimum"]["value_ngn"] == 5000000 and tiles["lowest_minimum"]["date"] == "2026-11-20"
    assert tiles["tbill_stop_rate"] == {**tiles["tbill_stop_rate"], "value_pct": "18.00", "date": "2026-11-18",
                                        "rate_type": "Discount rate", "label": "T-bill stop rate, 364 days"}
    pts = {(p["title"], p["tenor_days"]): p for p in t["yield_by_tenor"]}
    assert pts[("Approved Issuer Series 1 A", 270)]["rate_type"] == "Yield"
    assert pts[("Federal Government of Nigeria", 364)]["rate_type"] == "Yield"  # true yield is published
    # Only the latest auction per tenor is plotted; older auctions are on Trends.
    assert sorted(p["tenor_days"] for p in t["yield_by_tenor"] if p["instrument_type"] == "treasury_bill") == [91, 364]
    assert pts[("Federal Government of Nigeria", 91)]["rate_type"] == "Discount rate"  # no true yield published
    assert all("Draft Issuer" not in p["title"] for p in t["yield_by_tenor"])
    assert {m["key"]: m["count"] for m in t["instrument_mix"]} == {"commercial_paper": 1, "treasury_bill": 2}
    series = {s["tenor_days"]: [(p["date"], p["value_pct"]) for p in s["points"]] for s in t["tbill_stop_rates"]}
    assert series == {91: [("2026-11-18", "15.00")], 364: [("2026-11-04", "17.50"), ("2026-11-18", "18.00")]}
    assert t["savings_bond_coupons"] == [] and t["fund_yields"] is None


@requires_db
def test_profit_rate_is_plotted_as_a_profit_rate_never_a_yield(hub):
    cp = create(hub, name="Non-Interest SPV", fields={"is_non_interest": True, "profit_rate_pct": "23.00", "tenor_days": 364})
    approve(hub, cp["id"])
    [pt] = hub.get("/hub/public/trends", headers=PUB).json()["yield_by_tenor"]
    assert pt["rate_type"] == "Profit rate" and pt["rate_label"] == "Profit rate (% a year)"


@requires_db
def test_savings_bond_and_fund_charts_from_fetched_fixtures_after_approval(hub):
    from app.hub.fetchers import parsers

    sb = parsers.dmo_savings_bonds((FIXTURES / "dmo_savings_bonds.html").read_text(), "https://www.dmo.gov.ng/x", "2026-11-20")
    nav = parsers.sec_weekly_nav((FIXTURES / "sec_weekly_nav.html").read_text(), "https://sec.gov.ng/x", "2026-11-20")
    do_import(hub, sb + nav)
    for row in admin_rows(hub):
        approve(hub, row["id"])
    t = hub.get("/hub/public/trends", headers=PUB).json()
    assert t["savings_bond_coupons"] == [{"month": "2026-12", "values": {"2y": "14.50", "3y": "15.50"}, "is_test_data": False}]
    fy = t["fund_yields"]
    assert fy["valuation_date"] == "2026-11-20" and fy["rate_type"] == "Fund return"
    assert [r["value_pct"] for r in fy["rows"]] == ["21.35", "19.10", "17.80"]  # ranked by the published figure
    assert all(r["period"] for r in fy["rows"])


# --- fetchers (off by default; no live calls) --------------------------------

def _no_call(url):
    raise AssertionError(f"a fetch was attempted: {url}")


@requires_db
def test_fetchers_are_off_by_default_and_make_no_call(hub):
    from app.hub import fetchers

    st = hub.get("/hub/admin/fetchers", headers=ADM).json()
    assert st["enabled"] is False and not any(st["switches"].values())
    assert st["cron_installed"] is False and st["cron_command"] == "cd ~/waterline_backend && python -m app.hub.fetchers"
    assert all(r["result"] == "off" for r in fetchers.run_all(hub.db, date(2026, 11, 20), get=_no_call))
    # The admin "run now" button uses the real fetch path; urlopen is blocked in this fixture.
    results = hub.post("/hub/admin/fetchers/run", headers=ADM).json()["results"]
    assert [r["result"] for r in results] == ["off"] * 4
    assert admin_rows(hub) == []
    # Switched on for one source, but no address or terms check yet: still no call.
    hub.put("/hub/admin/settings", json={"fetchers_enabled": True, "fetchers": {"cbn_tbills": True}}, headers=ADM)
    r = fetchers.run_one(hub.db, "cbn_tbills", date(2026, 11, 20), get=_no_call)
    assert r["result"] == "skipped" and "address" in r["reason"]
    # The last-run record is the system's, not an admin setting.
    assert hub.put("/hub/admin/settings", json={"fetcher_last_run": {}}, headers=ADM).status_code == 422


def _switch_on(hub, key, url):
    r = hub.put("/hub/admin/settings", json={"fetchers_enabled": True, "fetchers": {key: True}, "fetcher_urls": {key: url},
                                              "fetcher_terms_checked_on": {key: "2027-01-02"}}, headers=ADM)
    assert r.status_code == 200, r.text


class FakeWeb:
    """Serves saved fixtures; records every URL asked for."""

    def __init__(self, pages):
        self.pages, self.calls = pages, []

    def __call__(self, url):
        from app.hub.fetchers import FetchError

        self.calls.append(url)
        if url not in self.pages:
            raise FetchError("HTTP 404")
        page = self.pages[url]
        if isinstance(page, Exception):
            raise page
        return page.encode()


@requires_db
def test_switched_on_fetcher_parses_into_drafts_once_a_day(hub):
    from app.hub import fetchers

    url = "https://www.cbn.gov.ng/rates/tbills-results.html"
    _switch_on(hub, "cbn_tbills", url)
    web = FakeWeb({url: (FIXTURES / "cbn_tbills.html").read_text(), "https://www.cbn.gov.ng/robots.txt": "User-agent: *\nAllow: /\n"})
    day = date(2026, 11, 20)
    r = fetchers.run_one(hub.db, "cbn_tbills", day, get=web)
    assert r == {**r, "result": "ok", "created": 3, "rejected": 0}
    rows = admin_rows(hub)
    assert sorted(x["fields"]["tenor_days"] for x in rows) == [91, 182, 364]
    for x in rows:
        assert x["stored_status"] == "Draft" and x["approved_at"] is None and x["origin"] == "fetcher:cbn_tbills"
        assert x["source_url"] == url and x["source_checked_on"] == "2026-11-20"
        assert x["yield_check"]["passes"] is True  # true yield agrees with the stop rate and tenor
    assert hub.get("/hub/public/offers", headers=PUB).json()["offers"] == []
    # At most once a day: a second run the same day makes no request.
    before = len(web.calls)
    assert fetchers.run_one(hub.db, "cbn_tbills", day, get=web)["result"] == "skipped"
    assert len(web.calls) == before
    # Next day: same figures, so nothing changes.
    r2 = fetchers.run_one(hub.db, "cbn_tbills", date(2026, 11, 21), get=web)
    assert r2["result"] == "ok" and r2["created"] == 0 and r2["updated"] == 3  # only the date checked moved


@requires_db
def test_fetcher_respects_robots_txt(hub):
    from app.hub import fetchers

    url = "https://sec.gov.ng/weekly-nav/"
    _switch_on(hub, "sec_weekly_nav", url)
    web = FakeWeb({"https://sec.gov.ng/robots.txt": "User-agent: *\nDisallow: /weekly-nav/\n", url: "<p>never fetched</p>"})
    r = fetchers.run_one(hub.db, "sec_weekly_nav", date(2026, 11, 20), get=web)
    assert r["result"] == "failed" and "robots.txt" in r["reason"]
    assert web.calls == ["https://sec.gov.ng/robots.txt"]
    assert admin_rows(hub) == []


@requires_db
def test_fetcher_failure_is_logged_and_nothing_else_happens(hub):
    from app.hub import fetchers
    from app.hub.fetchers import FetchError

    url = "https://www.dmo.gov.ng/fgn-bonds/auction-results"
    _switch_on(hub, "dmo_fgn_bonds", url)
    for page in (FetchError("HTTP 503"), "<html><p>A page with no table</p></html>"):
        web = FakeWeb({url: page})  # no robots.txt (404) is treated as allowed
        r = fetchers.run_one(hub.db, "dmo_fgn_bonds", date(2026, 11, 20) if isinstance(page, Exception) else date(2026, 11, 21), get=web)
        assert r["result"] == "failed"
    assert admin_rows(hub) == []
    events = [e for e in hub.get("/hub/admin/events", headers=ADM).json()["events"] if e["action"] == "fetch_failed"]
    assert {e["detail"]["reason"] for e in events} == {"HTTP 503", "No records found on the page (its layout may have changed)"}


@requires_db
def test_fetcher_refuses_an_address_off_its_own_site(hub):
    from app.hub import fetchers

    _switch_on(hub, "dmo_savings_bonds", "https://www.example.com/dmo-copy.html")
    r = fetchers.run_one(hub.db, "dmo_savings_bonds", date(2026, 11, 20), get=_no_call)
    assert r["result"] == "skipped" and "dmo.gov.ng" in r["reason"]
    assert hub.put("/hub/admin/settings", json={"fetcher_urls": {"dmo_savings_bonds": "http://dmo.gov.ng/x"}},
                   headers=ADM).status_code == 422


# --- parsers on saved fixtures (no database, no network) ------------------------

def test_cbn_fixture_parses_into_the_expected_drafts():
    from app.hub.fetchers import parsers

    recs = parsers.cbn_tbills((FIXTURES / "cbn_tbills.html").read_text(), "https://www.cbn.gov.ng/x", "2026-11-20")
    assert [r["tenor_days"] for r in recs] == [91, 182, 364]
    assert recs[0] == {
        "instrument_type": "treasury_bill", "name": "Federal Government of Nigeria", "auction_date": "2026-11-18",
        "tenor_days": 91, "maturity_date": "2027-02-19", "amount_offered_ngn": 10_000_000_000,
        "amount_subscribed_ngn": 25_000_500_000, "amount_allotted_ngn": 9_500_000_000, "stop_rate_pct": "15.00",
        "true_yield_pct": "15.58", "bid_range": "14.00 - 20.00", "source_url": "https://www.cbn.gov.ng/x",
        "date_checked": "2026-11-20", "status": "Draft"}


def test_dmo_bond_fixture_parses_into_the_expected_drafts():
    from app.hub.fetchers import parsers

    recs = parsers.dmo_fgn_bonds((FIXTURES / "dmo_fgn_bonds.html").read_text(), "https://www.dmo.gov.ng/x", "2026-11-20")
    assert [(r["series"], r["coupon_pct"], r["marginal_rate_pct"], r["maturity_date"]) for r in recs] == [
        ("TEST FGN JUN 2031", "18.50", "19.00", "2031-06-21"), ("TEST FGN MAR 2036", "19.00", "19.75", "2036-03-15")]
    assert recs[0]["amount_allotted_ngn"] == 80_250_000_000 and recs[0]["auction_date"] == "2026-11-25"


def test_dmo_savings_bond_fixture_parses_into_the_expected_drafts():
    from app.hub.fetchers import parsers

    recs = parsers.dmo_savings_bonds((FIXTURES / "dmo_savings_bonds.html").read_text(), "https://www.dmo.gov.ng/x", "2026-11-20")
    assert [(r["tenor_years"], r["coupon_pct"]) for r in recs] == [(2, "14.50"), (3, "15.50")]
    for r in recs:
        assert (r["opening_date"], r["closing_date"], r["settlement_date"]) == ("2026-12-01", "2026-12-05", "2026-12-10")
        assert (r["minimum_subscription_ngn"], r["maximum_subscription_ngn"], r["offer_month"]) == (5000, 50_000_000, "December 2026")


def test_sec_nav_fixture_parses_into_the_expected_drafts():
    from app.hub.fetchers import parsers

    recs = parsers.sec_weekly_nav((FIXTURES / "sec_weekly_nav.html").read_text(), "https://sec.gov.ng/x", "2026-11-20")
    assert [r["name"] for r in recs] == ["Test Money Market Fund A", "Test Money Market Fund B", "Test Money Market Fund C"]
    assert recs[1]["published_return_pct"] == "21.35" and recs[1]["fund_type"] == "Money Market Funds"
    assert all(r["valuation_date"] == "2026-11-20" and r["sec_nav_report_url"] == "https://sec.gov.ng/x" for r in recs)


def test_fixture_records_pass_the_import_cleaning():
    from app.hub import importer
    from app.hub.fetchers import parsers

    for name in ("cbn_tbills", "dmo_fgn_bonds", "dmo_savings_bonds", "sec_weekly_nav"):
        html = (FIXTURES / f"{name}.html").read_text()
        for rec in getattr(parsers, name)(html, "https://sec.gov.ng/x", "2026-11-20"):
            importer.normalise(rec)  # raises if the import would reject it
    for rec in fixture_records():
        assert importer.normalise(rec)["_test_data"] is True


@pytest.mark.parametrize("text,expected", [
    ("18-Nov-2026", "2026-11-18"), ("1st December 2026", "2026-12-01"), ("November 18, 2026", "2026-11-18"),
    ("21/06/2031", "2031-06-21"), ("2026-11-18", "2026-11-18"), ("soon", None), ("31-Feb-2026", None)])
def test_dates_are_read_as_published(text, expected):
    from app.hub.fetchers import htmltable

    assert htmltable.parse_date(text) == expected


def test_no_fetcher_code_path_runs_at_import_time():
    """Importing the package makes no request and installs nothing."""
    import importlib

    import app.hub.fetchers as f

    importlib.reload(f)
    assert f.CRON_COMMAND and "python -m app.hub.fetchers" in f.CRON_COMMAND
