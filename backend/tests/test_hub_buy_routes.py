"""Buy routes, click tracking, "I want to buy this" and the homepage question (2 Jan 2027).

- "Where you can buy this": named routes per instrument type or per offer,
  alphabetically by firm, with the generic how-to-buy line only as a
  fallback when no active route covers the offer.
- Route links go through /go/<route_id>?offer=<slug>: a click is logged with
  no IP address, user agent or personal data, bots are not counted, and the
  redirect only ever goes to the stored route URL, with UTM parameters.
- "I want to buy this": three tap questions, an optional email with consent,
  never a BVN, bank or ID field; "Connect me with this firm" comes after,
  only when an active partner covers the offer's type.
- The homepage question "How do you invest today?", one answer per session.
- Admin: route management and import, clicks, demand and homepage tallies,
  each with a CSV export.

Uses the phase 1 `hub` client (Brevo mocked, network blocked, Lagos date
fixed at 20 Nov 2026). Sample routes here exist only inside each test's
rolled-back transaction; firm names and addresses are examples.
"""

import csv
import io
import json
import re
from datetime import timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import inspect, select

from tests.conftest import requires_db
from tests.test_hub import ADM, PUB, approve, create, hub  # noqa: F401  (hub is a fixture)
from tests.test_hub_how_to_buy import add, detail, mail_ok, partner, savings_bond  # noqa: F401  (mail_ok is a fixture)

pytestmark = requires_db

ROOT = Path(__file__).resolve().parents[2]
SEED = ROOT / "data" / "investment-hub" / "hub-routes-2027-01-02.json"
BROWSER = {"User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36"}
SESSION = "a1b2c3d4e5f60718293a4b5c6d7e8f90"
OTHER_SESSION = "ffeeddccbbaa99887766554433221100"


def route(hub, expect=200, **kw):
    body = {"firm": "Example Securities Ltd", "instrument_types": ["treasury_bill"], "offer_slug": None,
            "url": "https://www.example.com/open-account", "minimum": None,
            "source_url": "https://www.example.com/about", "checked_date": "2027-01-02", "active": True}
    body.update(kw)
    r = hub.post("/hub/admin/routes", json=body, headers=ADM)
    assert r.status_code == expect, r.text
    return r.json()


def tbill(hub):
    return add(hub, "treasury_bill", {"auction_date": "2026-11-18", "tenor_days": 364, "stop_rate_pct": "18"}, closing_date=None)


def fund(hub, name="Example Money Market Fund"):
    return add(hub, "fund", {"fund_manager": "Example Managers Ltd", "fund_type": "Money market fund", "valuation_date": "2026-11-19"},
               name=name, closing_date=None, opening_date=None)


def go(hub, route_id, offer=None, headers=None, **params):
    q = {"offer": offer, "s": SESSION, **params} if offer else {"s": SESSION, **params}
    return hub.get(f"/go/{route_id}", params={k: v for k, v in q.items() if v is not None},
                   headers={**BROWSER, **(headers or {})}, follow_redirects=False)


def clicks(hub):
    from app.hub.models import HubRouteClick

    return hub.db.scalars(select(HubRouteClick)).all()


# --- where you can buy this -----------------------------------------------------

def test_routes_are_listed_alphabetically_by_firm_with_their_details(hub):
    slug = tbill(hub)
    route(hub, firm="Zeta Brokers Ltd", url="https://zeta.example.com/signup")
    route(hub, firm="alpha Capital", url="https://alpha.example.com/", minimum="₦5,000")
    route(hub, firm="Midway Bank", instrument_types=["treasury_bill", "fgn_bond"], url="https://midway.example.com/tbills")
    route(hub, firm="Not Shown Ltd", instrument_types=["reit"], url="https://reit.example.com/")
    route(hub, firm="Switched Off Ltd", url="https://off.example.com/", active=False)
    d = detail(hub, slug)
    assert [r["firm"] for r in d["routes"]] == ["alpha Capital", "Midway Bank", "Zeta Brokers Ltd"]
    a = d["routes"][0]
    assert a["what"] == "Treasury bills" and a["minimum"] == "₦5,000"
    assert a["go"] == f"/go/{a['id']}?offer={slug}" and "alpha.example.com" not in a["go"]  # the link goes through /go/
    assert a["source_url"] == "https://www.example.com/about" and a["source_host"] == "example.com"
    assert a["checked_date"] == "2027-01-02" and a["host"] == "alpha.example.com"
    assert d["routes"][1]["what"] == "Treasury bills, FGN bonds" and d["routes"][1]["minimum"] is None
    assert d["how_to_buy"] is None and d["route_firms"] == 3  # routes replace the generic line
    assert not any(k in json.dumps(d["routes"]).lower() for k in ("rank", "score", "best", "recommend"))
    listed = {o["slug"]: o for o in hub.get("/hub/public/offers", headers=PUB).json()["offers"]}
    assert listed[slug]["route_firms"] == 3 and listed[slug]["how_to_buy"] is None


def test_an_offer_specific_route_shows_on_that_offer_only(hub):
    mine, other = fund(hub, "Example Money Market Fund"), fund(hub, "Another Money Market Fund")
    route(hub, firm="Example Managers Ltd", instrument_types=["fund"], offer_slug=mine, url="https://managers.example.com/mmf",
          minimum="₦1,000")
    d = detail(hub, mine)
    assert [r["firm"] for r in d["routes"]] == ["Example Managers Ltd"]
    assert d["routes"][0]["what"] == "Example Money Market Fund"
    assert detail(hub, other)["routes"] == []


def test_the_generic_line_is_only_a_fallback_when_no_active_route_covers_the_type(hub):
    slug = tbill(hub)
    d = detail(hub, slug)
    assert d["routes"] == [] and d["route_firms"] == 0
    assert "through your bank or a stockbroker" in d["how_to_buy"]["text"]  # the fallback
    r = route(hub)
    assert detail(hub, slug)["how_to_buy"] is None
    body = {**r, "active": False}
    assert hub.put(f"/hub/admin/routes/{r['id']}", json=body, headers=ADM).status_code == 200
    d = detail(hub, slug)
    assert d["routes"] == [] and "through your bank or a stockbroker" in d["how_to_buy"]["text"]


def test_archived_offers_list_no_routes(hub):
    slug = add(hub, "fgn_savings_bond", {"offer_month": "October 2026", "tenor_years": 2, "coupon_pct": "17"},
               opening_date="2026-10-01", closing_date="2026-10-15")
    route(hub, instrument_types=["fgn_savings_bond"])
    assert detail(hub, slug)["is_archived"] and detail(hub, slug)["routes"] == []


# --- admin route management --------------------------------------------------------

def test_admin_adds_edits_switches_off_and_deletes_routes(hub):
    r = route(hub, firm="  Example   Securities Ltd ", instrument_types=["fgn_bond", "treasury_bill", "fgn_bond"])
    assert r["firm"] == "Example Securities Ltd" and r["instrument_types"] == ["treasury_bill", "fgn_bond"] and r["active"]
    got = hub.get("/hub/admin/routes", headers=ADM).json()
    assert got["label"] == "Where you can buy this" and [x["id"] for x in got["routes"]] == [r["id"]]
    up = hub.put(f"/hub/admin/routes/{r['id']}", json={**r, "minimum": "₦10,000", "active": False}, headers=ADM)
    assert up.status_code == 200 and up.json()["minimum"] == "₦10,000" and up.json()["active"] is False
    assert hub.delete(f"/hub/admin/routes/{r['id']}", headers=ADM).json() == {"deleted": r["id"]}
    assert hub.get("/hub/admin/routes", headers=ADM).json()["routes"] == []
    assert hub.put("/hub/admin/routes/missing", json=r, headers=ADM).status_code == 404


@pytest.mark.parametrize("change, message", [
    ({"firm": ""}, "firm"),
    ({"instrument_types": []}, "instrument type"),
    ({"instrument_types": ["private_deal"]}, "Unknown instrument type"),
    ({"url": "javascript:alert(1)"}, "web address"),
    ({"url": "https://www.example.com/?ref=waterline"}, "tracking"),
    ({"source_url": ""}, "source"),
    ({"checked_date": "02/01/2027"}, "YYYY-MM-DD"),
    ({"offer_slug": "https://evil.example.com/"}, "offer"),
])
def test_admin_route_checks(hub, change, message):
    r = route(hub, expect=422, **change)
    assert message.lower() in r["detail"].lower()


def test_route_admin_needs_the_admin_credentials(hub):
    for path in ("/hub/admin/routes", "/hub/admin/clicks", "/hub/admin/clicks.csv", "/hub/admin/demand",
                 "/hub/admin/demand.csv", "/hub/admin/invest-question", "/hub/admin/invest-question.csv"):
        assert hub.get(path, headers=PUB).status_code == 401, path
    assert hub.post("/hub/admin/routes/import", json=[], headers=PUB).status_code == 401


# --- seed file and import -----------------------------------------------------------

def test_seed_file_is_checked_data_with_no_private_fields():
    rows = json.loads(SEED.read_text(encoding="utf-8"))
    assert len(rows) == 53
    from app.hub import buy_routes

    for r in rows:
        assert set(r) == {"firm", "instrument_types", "offer_slug", "url", "minimum", "source_url", "checked_date", "active"}, r
        clean = buy_routes.clean_route(r)
        assert clean["url"].startswith("https://") and clean["source_url"].startswith("https://")
        assert r["checked_date"] == "2027-01-02" and r["active"] is True
    assert [r["firm"].casefold() for r in rows] == sorted(r["firm"].casefold() for r in rows)
    types = {t for r in rows for t in r["instrument_types"]}
    assert types == {"treasury_bill", "fgn_bond", "fgn_savings_bond", "fund", "reit"}
    assert all(r["offer_slug"] for r in rows if r["instrument_types"] == ["fund"])  # fund routes are per fund
    private = "|".join(("notes", "pass" + "word", "tok" + "en", "api" + "_key"))
    assert not re.search(private, SEED.read_text(encoding="utf-8"), re.I)


def test_importing_the_seed_checks_then_loads_and_a_second_import_updates(hub):
    records = json.loads(SEED.read_text(encoding="utf-8"))
    dry = hub.post("/hub/admin/routes/import?dry_run=true", json=records, headers=ADM).json()
    assert dry["dry_run"] and len(dry["created"]) == 53 and not dry["rejected"]
    assert hub.get("/hub/admin/routes", headers=ADM).json()["routes"] == []  # nothing saved
    first = hub.post("/hub/admin/routes/import", json=records, headers=ADM).json()
    assert len(first["created"]) == 53 and len(first["no_matching_offer"]) > 0  # no live offers in the test database
    again = hub.post("/hub/admin/routes/import", json=records, headers=ADM).json()
    assert len(again["created"]) == 0 and len(again["updated"]) == 53
    assert len(hub.get("/hub/admin/routes", headers=ADM).json()["routes"]) == 53


def test_import_rejects_bad_records_and_keeps_the_good_ones(hub):
    good = {"firm": "Example Securities Ltd", "instrument_types": ["reit"], "url": "https://www.example.com/",
            "source_url": "https://www.example.com/about", "checked_date": "2027-01-02"}
    rep = hub.post("/hub/admin/routes/import", json=[good, {**good, "url": "ftp://x"}, "not an object"], headers=ADM).json()
    assert [x["index"] for x in rep["rejected"]] == [2, 3] and len(rep["created"]) == 1
    assert hub.post("/hub/admin/routes/import", json={"not": "a list"}, headers=ADM).status_code == 422


def test_migration_adds_tables_only_and_inserts_no_data():
    text = (ROOT / "backend" / "alembic" / "versions" / "e6a2c9d4f1b7_hub_routes_clicks_demand.py").read_text()
    assert "down_revision: Union[str, None] = 'd4b8f1a6c2e9'" in text
    assert not re.search(r"bulk_insert|op\.execute|INSERT", text)


# --- /go/: redirect, UTM parameters, click log --------------------------------------

def test_go_redirects_to_the_firm_with_utm_parameters_and_logs_the_click(hub):
    slug = tbill(hub)
    r = route(hub, url="https://www.example.com/open-account?lang=en&product=tbills")
    res = go(hub, r["id"], offer=slug, headers={"Referer": f"http://localhost:5500/offer/?o={slug}"})
    assert res.status_code == 302 and "no-store" in res.headers["cache-control"]
    loc = urlparse(res.headers["location"])
    assert (loc.scheme, loc.netloc, loc.path) == ("https", "www.example.com", "/open-account")
    assert parse_qs(loc.query) == {"lang": ["en"], "product": ["tbills"], "utm_source": ["waterline"], "utm_medium": ["referral"],
                                   "utm_campaign": ["treasury_bill"]}  # the route's own query string is kept
    (c,) = clicks(hub)
    assert (c.route_id, c.offer_slug, c.firm, c.instrument_type) == (r["id"], slug, "Example Securities Ltd", "treasury_bill")
    assert c.referrer == f"/offer/?o={slug}" and c.created_at is not None
    assert c.session_hash and c.session_hash != SESSION and len(c.session_hash) == 64


def test_go_campaign_is_the_offer_type_for_a_multi_type_route(hub):
    slug = add(hub, "fgn_bond", {"auction_date": "2026-11-18", "coupon_pct": "19", "latest_price_date": "2026-11-19"},
               series="FGN 2034", closing_date=None)
    r = route(hub, instrument_types=["treasury_bill", "fgn_bond"])
    assert "utm_campaign=fgn_bond" in go(hub, r["id"], offer=slug).headers["location"]
    assert "utm_campaign=treasury_bill" in go(hub, r["id"]).headers["location"]  # no offer: the route's first type


def test_click_log_holds_no_ip_user_agent_or_personal_data(hub):
    from app.hub.models import HubRouteClick

    cols = {c["name"] for c in inspect(hub.db.get_bind()).get_columns("hub_route_click")}
    assert cols == {"id", "route_id", "offer_id", "offer_slug", "firm", "instrument_type", "referrer", "session_hash", "created_at"}
    assert set(HubRouteClick.__table__.columns.keys()) == cols
    slug = tbill(hub)
    r = route(hub)
    go(hub, r["id"], offer=slug, headers={"Referer": "https://chat.example.net/some/private/thread?x=1", "X-Forwarded-For": "203.0.113.9"})
    (c,) = clicks(hub)
    stored = json.dumps({k: str(getattr(c, k)) for k in cols})
    for leaked in ("203.0.113.9", "testclient", "Mozilla", "Android", SESSION, "/some/private/thread"):
        assert leaked not in stored, leaked
    assert c.referrer == "chat.example.net"  # another site: its host only


@pytest.mark.parametrize("ua", ["Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)",
                                "facebookexternalhit/1.1", "WhatsApp/2.23.20.0", "curl/8.5.0", "python-requests/2.32",
                                "Mozilla/5.0 (X11; Linux x86_64) HeadlessChrome/131.0", ""])
def test_bots_are_redirected_but_not_counted(hub, ua):
    r = route(hub)
    res = go(hub, r["id"], headers={"User-Agent": ua})
    assert res.status_code == 302 and res.headers["location"].startswith("https://www.example.com/open-account?utm_source=waterline")
    assert clicks(hub) == []


def test_no_open_redirect(hub):
    slug = tbill(hub)
    r = route(hub)
    for params in ({"url": "https://evil.example.net/"}, {"next": "//evil.example.net"}, {"to": "https://evil.example.net"},
                   {"offer": "https://evil.example.net/"}, {"s": "https://evil.example.net/"}):
        res = go(hub, r["id"], offer=params.pop("offer", slug), **params)
        assert res.status_code == 302
        assert urlparse(res.headers["location"]).netloc == "www.example.com", params
    for bad in ("does-not-exist", "https:%2F%2Fevil.example.net", "..%2F..%2Fadmin", "x" * 80):
        assert hub.get(f"/go/{bad}", headers=BROWSER, follow_redirects=False).status_code == 404, bad
    off = route(hub, firm="Off Ltd", url="https://off.example.com/", active=False)
    assert go(hub, off["id"]).status_code == 404  # a switched-off route is not a way out either
    assert len(clicks(hub)) == 5


# --- admin: clicks dashboard -----------------------------------------------------------

def test_clicks_dashboard_by_offer_firm_and_instrument_with_periods_and_csv(hub):
    from app.hub import service
    from app.hub.models import HubRouteClick

    slug = tbill(hub)
    a = route(hub, firm="Alpha Capital", url="https://alpha.example.com/")
    b = route(hub, firm="Beta Brokers", url="https://beta.example.com/")
    go(hub, a["id"], offer=slug)
    go(hub, a["id"], offer=slug)
    go(hub, b["id"], offer=slug, s=OTHER_SESSION)
    now = service.now()
    for days in (10, 45):  # older clicks: in 30 days / all time only
        hub.db.add(HubRouteClick(route_id=b["id"], offer_slug=slug, firm="Beta Brokers", instrument_type="treasury_bill",
                                 created_at=now - timedelta(days=days)))
    hub.db.flush()
    d = hub.get("/hub/admin/clicks", headers=ADM).json()
    assert d["totals"] == {"last_7_days": 3, "last_30_days": 4, "all_time": 5}
    firms = {g["label"]: g for g in d["firm"]}
    assert (firms["Alpha Capital"]["last_7_days"], firms["Alpha Capital"]["all_time"], firms["Alpha Capital"]["all_time_sessions"]) == (2, 2, 1)
    assert (firms["Beta Brokers"]["last_7_days"], firms["Beta Brokers"]["last_30_days"], firms["Beta Brokers"]["all_time"]) == (1, 2, 3)
    (offer_row,) = d["offer"]
    assert offer_row["key"] == slug and offer_row["label"] == "Test treasury_bill" and offer_row["all_time"] == 5
    assert d["instrument"] == [{**d["instrument"][0], "key": "treasury_bill", "label": "Treasury bills", "all_time": 5}]
    res = hub.get("/hub/admin/clicks.csv", headers=ADM)
    assert res.status_code == 200 and res.headers["content-type"].startswith("text/csv")
    assert "attachment" in res.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(res.text)))
    assert rows[0] == ["by", "key", "label", "last_7_days", "last_30_days", "all_time",
                       "last_7_days_sessions", "last_30_days_sessions", "all_time_sessions"]
    assert ["firm", "Beta Brokers", "Beta Brokers", "1", "2", "3", "1", "1", "1"] in rows
    assert {r[0] for r in rows[1:]} == {"offer", "firm", "instrument"}


# --- "I want to buy this" ---------------------------------------------------------------

def demand(hub, slug, expect=200, **kw):
    body = {"offer_slug": slug, "amount_range": "100k_1m", "timing": "this_month", "preferred_route": "broker_app", "session": SESSION}
    body.update(kw)
    r = hub.post("/hub/public/demand", json=body, headers=PUB)
    assert r.status_code == expect, r.text
    return r.json()


def demand_rows(hub):
    from app.hub.models import HubDemand

    return hub.db.scalars(select(HubDemand)).all()


def test_every_offer_page_has_the_three_tap_questions(hub):
    for slug in (tbill(hub), fund(hub), add(hub, "reit", {"ticker": "TREIT", "price_date": "2026-11-19"}, closing_date=None, opening_date=None),
                 add(hub, "commercial_paper", {"yield_pct": "20", "tenor_days": 180}, series="S1", tranche="A")):
        dm = detail(hub, slug)["demand"]
        assert [q["key"] for q in dm["questions"]] == ["amount_range", "timing", "preferred_route"], slug
        opts = {q["key"]: q["options"] for q in dm["questions"]}
        assert list(opts["timing"].values()) == ["This week", "This month", "Just looking"]
        assert list(opts["preferred_route"].values()) == ["Bank", "Broker app", "Fund manager", "Not sure"]
        assert len(opts["amount_range"]) == 5
        assert "pass their details" not in dm["consent_text"] and "licensed firm only if I agree" in dm["consent_text"]


def test_answers_without_an_email_are_stored_with_no_contact_details(hub):
    slug = tbill(hub)
    assert demand(hub, slug) == {"message": "Thank you. Your answers are saved.", "connect": False}
    (row,) = demand_rows(hub)
    assert (row.offer_slug, row.instrument_type, row.amount_range, row.timing, row.preferred_route) == (
        slug, "treasury_bill", "100k_1m", "this_month", "broker_app")
    assert row.email is None and row.consent_text is None and row.consent_at is None
    assert row.session_hash != SESSION and len(row.session_hash) == 64
    assert hub.brevo.send_email.call_count == 0  # nothing is sent


def test_an_email_needs_the_consent_box_and_is_stored_with_its_text(hub, mail_ok):
    from app.hub import demand as demand_mod

    slug = tbill(hub)
    r = demand(hub, slug, expect=422, email="reader@example.com")
    assert "Tick the box" in r["detail"]
    assert demand_rows(hub) == []
    demand(hub, slug, email=" Reader@Example.com ", consent=True)
    (row,) = demand_rows(hub)
    assert row.email == "reader@example.com" and row.consent_text == demand_mod.CONSENT_TEXT and row.consent_at is not None
    assert demand(hub, slug, expect=422, email="not-an-email", consent=True, session=OTHER_SESSION)["detail"].startswith("Enter a valid email")


@pytest.mark.parametrize("field", ["amount_range", "timing", "preferred_route"])
def test_each_question_needs_one_of_its_answers(hub, field):
    slug = tbill(hub)
    demand(hub, slug, expect=422, **{field: "something_else"})
    assert demand_rows(hub) == []


@pytest.mark.parametrize("field", ["bvn", "bank_account", "account_number", "nin", "id_number", "phone", "name"])
def test_no_bvn_bank_or_id_field_is_accepted(hub, field):
    slug = tbill(hub)
    demand(hub, slug, expect=422, **{field: "12345678901"})
    assert demand_rows(hub) == []
    from app.hub.models import HubDemand

    cols = set(HubDemand.__table__.columns.keys())
    assert not cols & {"bvn", "nin", "bank_account", "account_number", "id_number", "phone", "name", "ip", "user_agent"}


def test_one_set_of_answers_per_session_and_offer_and_the_honeypot(hub):
    slug = tbill(hub)
    demand(hub, slug)
    demand(hub, slug, timing="this_week")
    assert len(demand_rows(hub)) == 1
    demand(hub, slug, session=OTHER_SESSION)
    assert len(demand_rows(hub)) == 2
    demand(hub, slug, session="c" * 32, website="filled by a bot")
    assert len(demand_rows(hub)) == 2
    assert demand(hub, slug, expect=422, session="short")  # the page always sends its random id


def test_connect_is_offered_after_answering_only_with_an_active_covering_partner(hub):
    covered, other = savings_bond(hub), add(hub, "reit", {"ticker": "TREIT", "price_date": "2026-11-19"}, closing_date=None, opening_date=None)
    assert demand(hub, covered)["connect"] is False  # no partner yet
    assert detail(hub, covered)["demand"]["connect_after"] is False
    partner(hub, active=False)
    assert demand(hub, covered, session=OTHER_SESSION)["connect"] is False  # a partner that is not active
    partner(hub, name="Active Sample Ltd", sec_licence_number="SAMPLE-0002")
    assert demand(hub, covered, session="d" * 32)["connect"] is True
    d = detail(hub, covered)
    assert d["demand"]["connect_after"] is True and d["connect"]["partner"]["name"] == "Active Sample Ltd"
    assert demand(hub, other, session="e" * 32)["connect"] is False  # the partner does not cover REITs


def test_demand_summary_by_offer_and_instrument_and_a_csv_with_no_emails(hub, mail_ok):
    a, b = tbill(hub), fund(hub)
    demand(hub, a)
    demand(hub, a, session=OTHER_SESSION, amount_range="over_25m", timing="this_week", email="reader@example.com", consent=True)
    demand(hub, b, session="f" * 32, preferred_route="fund_manager")
    d = hub.get("/hub/admin/demand", headers=ADM).json()
    assert d["total"]["answers"] == 3 and d["total"]["with_email"] == 1
    offers = {g["key"]: g for g in d["by_offer"]}
    assert offers[a]["answers"] == 2 and offers[a]["amount_range"] == {"100k_1m": 1, "over_25m": 1}
    assert offers[a]["timing"] == {"this_month": 1, "this_week": 1} and offers[b]["preferred_route"] == {"fund_manager": 1}
    types = {g["key"]: g for g in d["by_instrument"]}
    assert types["treasury_bill"]["answers"] == 2 and types["fund"]["answers"] == 1
    assert types["fund"]["label"] == "Money market and mutual funds"
    assert [r["email"] for r in d["recent"] if r["email"]] == ["reader@example.com"]  # admin sees it, with its consent
    res = hub.get("/hub/admin/demand.csv", headers=ADM)
    assert res.status_code == 200 and "reader@example.com" not in res.text
    rows = list(csv.reader(io.StringIO(res.text)))
    assert rows[0][:6] == ["by", "key", "label", "instrument_type", "answers", "with_email"]
    assert "amount_range:over_25m" in rows[0] and "preferred_route:not_sure" in rows[0]
    row = [r for r in rows if r[0] == "offer" and r[1] == a][0]
    assert row[4:6] == ["2", "1"]


# --- homepage question ---------------------------------------------------------------------

def test_homepage_question_one_answer_per_session_with_a_tally_and_csv(hub):
    q = hub.get("/hub/public/invest-question", headers=PUB).json()
    assert q["question"] == "How do you invest today?"
    assert list(q["answers"].values()) == ["Bank", "Broker app", "Fund manager app", "A friend or adviser", "I don't yet"]
    post = lambda **kw: hub.post("/hub/public/invest-question", json={"answer": "bank", "session": SESSION, **kw}, headers=PUB)  # noqa: E731
    assert post().json() == {"message": "Thank you for answering."}
    assert post(answer="not_yet").status_code == 200  # a second answer in the same session is not stored
    assert post(answer="broker_app", session=OTHER_SESSION).status_code == 200
    assert post(answer="fund_manager_app", session="b" * 32, website="bot").status_code == 200  # honeypot
    assert post(answer="crypto", session="c" * 32).status_code == 422
    assert post(answer="bank", session="c" * 32, email="x@example.com").status_code == 422  # no other fields
    t = hub.get("/hub/admin/invest-question", headers=ADM).json()
    counts = {a["key"]: a["all_time"] for a in t["answers"]}
    assert counts == {"bank": 1, "broker_app": 1, "fund_manager_app": 0, "friend_or_adviser": 0, "not_yet": 0}
    assert t["totals"] == {"last_7_days": 2, "last_30_days": 2, "all_time": 2}
    rows = list(csv.reader(io.StringIO(hub.get("/hub/admin/invest-question.csv", headers=ADM).text)))
    assert rows[0] == ["answer", "label", "last_7_days", "last_30_days", "all_time"] and ["bank", "Bank", "1", "1", "1"] in rows
    from app.hub.models import HubInvestAnswer

    assert set(HubInvestAnswer.__table__.columns.keys()) == {"id", "answer", "session_hash", "created_at"}


# --- pages ------------------------------------------------------------------------------------

def test_homepage_shows_the_question_with_tap_answers_and_no_notice_box():
    html = (ROOT / "hub" / "index.html").read_text(encoding="utf-8")
    assert '<h2 id="invest-q-title">How do you invest today?</h2>' in html
    answers = re.findall(r'data-answer="([a-z_]+)"[^>]*>([^<]+)<', html)
    assert answers == [("bank", "Bank"), ("broker_app", "Broker app"), ("fund_manager_app", "Fund manager app"),
                       ("friend_or_adviser", "A friend or adviser"), ("not_yet", "I don't yet")]
    for page in (ROOT / "hub").rglob("index.html"):
        if page.parent.name in ("about", "terms", "design-system", "admin"):
            continue
        text = page.read_text(encoding="utf-8")
        assert "hub-notice" not in text and "<strong>Notice.</strong>" not in text and "Information only</" not in text, page


def test_privacy_page_covers_answers_and_click_counts():
    html = (ROOT / "hub" / "privacy" / "index.html").read_text(encoding="utf-8")
    assert "I want to buy this" in html and "How do you invest today?" in html
    assert "Where you can buy this" in html and "never store your IP address" in html
    assert "optional answers and click counts" in html


def test_offer_script_sends_route_links_through_go_and_never_the_raw_url():
    js = (ROOT / "assets" / "hub.js").read_text(encoding="utf-8")
    panel = js[js.index("function routesPanel"):js.index("function buyPanel")]
    assert "goHref(r, apiBase, session)" in panel and "r.url" not in panel
    assert 'referrerpolicy="no-referrer-when-downgrade"' in panel and 'rel="nofollow noopener"' in panel
