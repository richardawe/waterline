"""Investment hub (phase 1 preview): the brief's acceptance tests, API side.

Real HTTP through the app on a rolled-back transaction (like the
Collections tests). Brevo is a mock; any live network call fails the test.
"""

import base64
import json
import re
import urllib.request
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from tests.conftest import requires_db

pytestmark = requires_db

PREVIEW_PW = "test-preview-password"
ADMIN = ("hub-admin", "hub-admin-pass")
REPO = Path(__file__).resolve().parents[2]


def _basic(user, pw):
    return "Basic " + base64.b64encode(f"{user}:{pw}".encode()).decode()


PUB = {"X-Hub-Preview": PREVIEW_PW}
ADM = {"Authorization": _basic(*ADMIN)}  # admin API credentials alone, no preview password
SOURCE = "https://www.example.org/offer-notice"


@pytest.fixture()
def hub(cl_db, monkeypatch, tmp_path):
    """Client with the preview password and admin credentials configured,
    Brevo mocked, the network blocked and the Lagos date fixed."""
    from fastapi.testclient import TestClient

    from app.config import get_settings
    from app.db import get_db
    from app.hub import api_public, brevo, preview_auth, release, timeutil
    from app.main import app

    # Not released unless a test says so (the deploy writes this file).
    monkeypatch.setattr(release, "RELEASE_FILE", tmp_path / "hub_release.json")
    auth = tmp_path / "hub_preview_auth.json"
    auth.write_text(json.dumps(preview_auth.make_record("preview", PREVIEW_PW, b"0123456789abcdef", 1000)))
    monkeypatch.setattr(preview_auth, "AUTH_FILE", auth)
    monkeypatch.setenv("ADMIN_API_USERNAME", ADMIN[0])
    monkeypatch.setenv("ADMIN_API_PASSWORD", ADMIN[1])
    get_settings.cache_clear()
    api_public.reset_rate_limits()

    def no_network(*a, **k):
        raise AssertionError("a live network call was attempted")

    monkeypatch.setattr(urllib.request, "urlopen", no_network)
    state = {"today": date(2026, 11, 20)}
    monkeypatch.setattr(timeutil, "lagos_today", lambda now=None: state["today"])

    mock = MagicMock(spec=["upsert_contact", "send_email", "unsubscribe_contact"])
    app.dependency_overrides[get_db] = lambda: cl_db
    app.dependency_overrides[brevo.get_brevo_client] = lambda: mock
    client = TestClient(app)
    client.brevo = mock
    client.state = state
    client.db = cl_db
    try:
        yield client
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(brevo.get_brevo_client, None)


def features(hub, **on):
    r = hub.put("/hub/admin/settings", json={"features": on}, headers=ADM)
    assert r.status_code == 200, r.text


def create(hub, **kw):
    body = {"instrument_type": "commercial_paper", "name": "Test Issuer", "series": "Series 1", "tranche": "A",
            "closing_date": "2026-11-27", "source_url": SOURCE, "source_checked_on": "2026-11-20", "fields": {}}
    body.update(kw)
    r = hub.post("/hub/admin/offers", json=body, headers=ADM)
    assert r.status_code == 200, r.text
    return r.json()


def approve(hub, offer_id, expect=200):
    r = hub.post(f"/hub/admin/offers/{offer_id}/approve", headers=ADM)
    assert r.status_code == expect, r.text
    return r.json()


def load_test_rows(hub):
    assert hub.post("/hub/admin/test-data/load", headers=ADM).json()["created"] == 4
    rows = hub.get("/hub/admin/offers", headers=ADM).json()["offers"]
    return {(o["name"], o["tranche"]): o for o in rows}


def add_source(hub, row):
    body = {k: row[k] for k in ("instrument_type", "name", "series", "tranche", "opening_date", "closing_date", "fields")}
    body.update(source_url=SOURCE, source_checked_on="2026-11-25", notes=row["notes"])
    r = hub.put(f"/hub/admin/offers/{row['id']}", json=body, headers=ADM)
    assert r.status_code == 200, r.text
    return r.json()


# --- preview password ---------------------------------------------------------

def test_preview_asks_for_the_password(hub):
    assert hub.get("/hub/public/offers").status_code == 401
    assert hub.get("/hub/public/offers", headers={"X-Hub-Preview": "wrong"}).status_code == 401
    assert hub.get("/hub/public/offers", headers=PUB).status_code == 200
    # Admin needs the admin credentials; the preview password is neither needed nor enough.
    assert hub.get("/hub/admin/offers", headers=PUB).status_code == 401
    assert hub.get("/hub/admin/offers", headers={"Authorization": _basic(*ADMIN)}).status_code == 200


def test_preview_is_closed_in_production_without_the_password_file(hub, monkeypatch, tmp_path):
    from app.config import get_settings
    from app.hub import preview_auth

    monkeypatch.setattr(preview_auth, "AUTH_FILE", tmp_path / "missing.json")
    monkeypatch.setenv("ENVIRONMENT", "production")
    get_settings.cache_clear()
    assert hub.get("/hub/public/offers", headers=PUB).status_code == 503


def test_deploy_script_writes_a_hash_the_api_accepts(tmp_path, monkeypatch):
    import subprocess
    import sys

    from app.hub import preview_auth

    out = tmp_path / "auth.json"
    env = {"PATH": "/usr/bin:/bin", "PREVIEW_USER": "richard", "PREVIEW_PASS": "s3cret pass"}
    subprocess.run([sys.executable, str(REPO / "scripts" / "hub_preview_auth.py"), str(out)], check=True, env=env)
    record = json.loads(out.read_text())
    assert "s3cret" not in out.read_text()
    assert preview_auth.check_password(record, "s3cret pass")
    assert not preview_auth.check_password(record, "wrong")


def test_attention_engine_is_off_by_default_and_needs_the_password(hub):
    settings = hub.get("/hub/admin/settings", headers=ADM).json()
    assert settings["features"] == {k: False for k in settings["feature_labels"]}
    assert settings["public_release"] is False and settings["sending_enabled"] is False
    engine = [
        ("get", "/hub/pages/sitemap.xml"), ("get", "/hub/pages/offers/x/"),
        ("post", "/hub/public/forward/abc/visit"), ("post", "/hub/public/submissions"),
        ("get", "/hub/admin/export.json"), ("get", "/hub/admin/export.csv"),
        ("post", "/hub/admin/drafts/alerts"), ("get", "/hub/admin/forwarding"),
    ]
    for method, path in engine:
        assert getattr(hub, method)(path).status_code == 401, path
    for method, path in engine:
        headers = ADM if "/admin/" in path else PUB
        kwargs = {"json": {}} if method == "post" else {}
        r = getattr(hub, method)(path, headers=headers, **kwargs)
        assert r.status_code == 404 and "switched off" in r.text, (path, r.status_code, r.text)
    # Even after a public release, attention engine routes keep the password.
    hub.put("/hub/admin/settings", json={"public_release": True}, headers=ADM)
    features(hub, search_pages=True, submissions=True)
    assert hub.get("/hub/public/offers").status_code == 200
    assert hub.get("/hub/pages/sitemap.xml").status_code == 401
    assert hub.post("/hub/public/submissions", json={}).status_code == 401


# --- public release (deploy/site-release.json), no preview password ----------

def release_hub(monkeypatch, tmp_path, production=True):
    """The deployed state after a release: the release file says so, the
    admin "Public release" setting is off and there is no preview password file."""
    from app.config import get_settings
    from app.hub import preview_auth, release

    state = tmp_path / "deployed_hub_release.json"
    state.write_text(json.dumps({"hub_release": True}))
    monkeypatch.setattr(release, "RELEASE_FILE", state)
    monkeypatch.setattr(preview_auth, "AUTH_FILE", tmp_path / "no_preview_auth.json")
    if production:
        monkeypatch.setenv("ENVIRONMENT", "production")
        get_settings.cache_clear()


def test_released_public_api_needs_no_password_in_production(hub, monkeypatch, tmp_path):
    offer = create(hub, name="Open Plc", closing_date="2026-12-10", fields={"yield_pct": "20", "tenor_days": 90})
    approve(hub, offer["id"])
    draft = create(hub, name="Still Draft Plc", closing_date="2026-12-10")
    hub.post("/hub/admin/test-data/load", headers=ADM)
    release_hub(monkeypatch, tmp_path)
    assert hub.get("/hub/admin/settings", headers=ADM).json()["public_release"] is False
    for path in ("/hub/public/config", "/hub/public/schema", "/hub/public/offers", "/hub/public/closing-soon",
                 "/hub/public/trends", "/hub/public/archive", f"/hub/public/offers/{offer['slug']}"):
        r = hub.get(path)
        assert r.status_code == 200, (path, r.status_code, r.text)
    # Drafts and TEST DATA stay out of public view.
    public = hub.get("/hub/public/offers").json()["offers"]
    assert [o["slug"] for o in public] == [offer["slug"]]
    assert not any(o["is_test_data"] for o in public)
    assert hub.get(f"/hub/public/offers/{draft['slug']}").status_code == 404
    # Sign-up, confirm and preferences answer without a password (no real email: Brevo is mocked, sending off).
    body = {"name": "Ada", "email": "public.visitor@example.com", "investor_type": "individual",
            "investment_size": "5m_25m", "weekly_consent": True}
    assert hub.post("/hub/public/signup", json=body).status_code == 200
    token = confirm_token(hub)
    assert hub.post("/hub/public/confirm", json={"token": token}).status_code == 200
    assert hub.get("/hub/public/preferences", params={"t": "not-a-real-token"}).status_code == 404
    assert hub.post("/hub/public/unsubscribe", json={"token": "not-a-real-token"}).status_code == 404


def test_released_missing_offer_form_is_public_saves_a_draft_and_sends_nothing(hub, monkeypatch, tmp_path):
    settings = hub.get("/hub/admin/settings", headers=ADM).json()
    assert settings["features"]["submissions"] is False  # the switch stays off; the release opens the form
    release_hub(monkeypatch, tmp_path)
    body = {"instrument_type": "commercial_paper", "name": "Public Missing Plc", "series": "Series 9", "tranche": "A",
            "closing_date": "2026-12-05", "fields": {"yield_pct": "21"}}
    r = hub.post("/hub/public/submissions", json=body)
    assert r.status_code == 422 and "source" in r.text.lower()  # validation kept
    r = hub.post("/hub/public/submissions", json={**body, "source_url": SOURCE})
    assert r.status_code == 200, r.text
    rows = [o for o in hub.get("/hub/admin/offers", headers=ADM).json()["offers"] if o["origin"] == "issuer_submission"]
    assert len(rows) == 1 and rows[0]["stored_status"] == "Draft"
    assert hub.get("/hub/public/offers").json()["offers"] == []
    assert hub.post("/hub/public/submissions", json={**body, "name": "Bot Plc", "source_url": SOURCE, "website": "x"}).status_code == 200
    assert not any(o["name"] == "Bot Plc" for o in hub.get("/hub/admin/offers", headers=ADM).json()["offers"])  # honeypot
    assert hub.brevo.send_email.call_count == 0 and hub.brevo.upsert_contact.call_count == 0
    for i in range(10):
        hub.post("/hub/public/submissions", json={**body, "name": f"Rate {i} Plc", "source_url": SOURCE})
    assert hub.post("/hub/public/submissions", json={**body, "source_url": SOURCE}).status_code == 429  # rate limit kept
    assert hub.get("/hub/admin/settings", headers=ADM).json()["features"]["submissions"] is False


def test_released_other_attention_engine_routes_stay_closed(hub, monkeypatch, tmp_path):
    release_hub(monkeypatch, tmp_path)
    # No preview password file in production: closed (503), never open.
    for method, path in (("get", "/hub/pages/sitemap.xml"), ("get", "/hub/pages/offers/x/"), ("post", "/hub/public/forward/abc/visit")):
        assert getattr(hub, method)(path).status_code in (401, 503), path
    for method, path in (("get", "/hub/admin/export.json"), ("get", "/hub/admin/export.csv"),
                         ("post", "/hub/admin/drafts/alerts"), ("get", "/hub/admin/forwarding"), ("get", "/hub/admin/drafts")):
        assert getattr(hub, method)(path).status_code == 401, path


def test_admin_api_works_with_admin_credentials_alone_and_is_never_open(hub, monkeypatch, tmp_path):
    release_hub(monkeypatch, tmp_path)
    admin_paths = [("get", "/hub/admin/offers"), ("get", "/hub/admin/settings"), ("post", "/hub/admin/import"),
                   ("post", "/hub/admin/offers/x/approve"), ("get", "/hub/admin/outbox"), ("get", "/hub/admin/subscribers/summary")]
    wrong = {"Authorization": _basic(ADMIN[0], "wrong")}
    for method, path in admin_paths:
        kwargs = {"json": []} if method == "post" else {}
        assert getattr(hub, method)(path, **kwargs).status_code == 401, path
        assert getattr(hub, method)(path, headers=wrong, **kwargs).status_code == 401, path
        assert getattr(hub, method)(path, headers=PUB, **kwargs).status_code == 401, path
    assert hub.get("/hub/admin/offers", headers=ADM).status_code == 200
    assert hub.get("/hub/admin/settings", headers=ADM).status_code == 200
    r = hub.post("/hub/admin/import", params={"dry_run": "true"}, json=[], headers=ADM)
    assert r.status_code in (200, 422), r.text
    offer = create(hub, name="Admin Only Plc", closing_date="2026-12-10")
    assert approve(hub, offer["id"])["stored_status"] == "Approved"


def test_admin_fails_closed_in_production_without_admin_credentials(hub, monkeypatch, tmp_path):
    from app.config import get_settings

    release_hub(monkeypatch, tmp_path)
    monkeypatch.setenv("ADMIN_API_USERNAME", "")
    monkeypatch.setenv("ADMIN_API_PASSWORD", "")
    get_settings.cache_clear()
    for headers in ({}, ADM, PUB):
        assert hub.get("/hub/admin/offers", headers=headers).status_code == 503  # closed, never open
    assert hub.get("/hub/public/offers").status_code == 200


def test_release_file_other_than_true_keeps_the_hub_unreleased(hub, monkeypatch, tmp_path):
    from app.hub import release

    for content in ('{"hub_release": false}', '{"hub_release": "yes"}', "not json", "[]"):
        (tmp_path / "hub_release.json").write_text(content)
        assert release.released() is False
        assert hub.get("/hub/public/offers").status_code == 401
    (tmp_path / "hub_release.json").write_text('{"hub_release": true}')
    assert release.released() is True
    assert hub.get("/hub/public/offers").status_code == 200


def test_no_lawyer_draft_text_in_public_output(hub, monkeypatch, tmp_path):
    from app.hub import emails, exports, pages, service

    assert not hasattr(service, "NOTICE_STATUS")
    release_hub(monkeypatch, tmp_path)
    cfg = hub.get("/hub/public/config").json()
    assert "notice_status" not in cfg and cfg["notice"] == service.NOTICE
    subject, text, html = emails.confirmation("Ada", "t" * 20, "m" * 20)
    outputs = [json.dumps(cfg), text, html, json.dumps(exports.as_json([], date(2026, 11, 20))), pages._footer()]
    for out in outputs:
        assert "lawyer" not in out.lower() and "draft notice" not in out.lower()


# --- approval and publication -------------------------------------------------

def test_unapproved_offer_cannot_appear_publicly(hub):
    features(hub, search_pages=True, exports=True)
    draft = create(hub, name="Draft Only Plc", closing_date="2026-12-31")
    assert draft["stored_status"] == "Draft"
    assert hub.get("/hub/public/offers", headers=PUB).json()["offers"] == []
    assert hub.get("/hub/public/archive", headers=PUB).json()["offers"] == []
    assert hub.get("/hub/public/closing-soon", headers=PUB).json()["offers"] == []
    assert hub.get(f"/hub/public/offers/{draft['slug']}", headers=PUB).status_code == 404
    assert "draft-only" not in hub.get("/hub/pages/sitemap.xml", headers=PUB).text
    assert hub.get(f"/hub/pages/offers/{draft['slug']}/", headers=PUB).status_code == 404
    assert hub.get("/hub/admin/export.json", headers=ADM).json()["rows"] == []
    # A Draft cannot be pushed to a published status without approval.
    for status in ("Approved", "Open", "Closed"):
        r = hub.post(f"/hub/admin/offers/{draft['id']}/status", json={"status": status}, headers=ADM)
        assert r.status_code in (409, 422)
    approve(hub, draft["id"])
    assert [o["slug"] for o in hub.get("/hub/public/offers", headers=PUB).json()["offers"]] == [draft["slug"]]
    # Editing a published row takes it down until it is approved again.
    body = {k: draft[k] for k in ("instrument_type", "name", "series", "tranche", "closing_date", "fields", "source_url", "source_checked_on")}
    hub.put(f"/hub/admin/offers/{draft['id']}", json=body, headers=ADM)
    assert hub.get("/hub/public/offers", headers=PUB).json()["offers"] == []


def test_no_source_or_closing_date_blocks_approval(hub):
    no_source = create(hub, name="No Source Ltd", source_url=None)
    r = approve(hub, no_source["id"], expect=422)
    assert "source_missing" in [c["code"] for c in r["detail"]["checks"]]
    no_closing = create(hub, name="No Closing Ltd", closing_date=None)
    r = approve(hub, no_closing["id"], expect=422)
    assert "closing_missing" in [c["code"] for c in r["detail"]["checks"]]
    backwards = create(hub, name="Backwards Ltd", opening_date="2026-11-28", closing_date="2026-11-27")
    assert "dates_order" in [c["code"] for c in approve(hub, backwards["id"], expect=422)["detail"]["checks"]]


def test_not_time_limited_rows_approve_without_a_closing_date(hub):
    rows = [
        create(hub, instrument_type="fund", name="Test Money Market Fund", series=None, tranche=None, closing_date=None,
               fields={"fund_manager": "Test Managers", "valuation_date": "2026-11-19"}),
        create(hub, instrument_type="reit", name="Test REIT", series=None, tranche=None, closing_date=None,
               fields={"ticker": "TREIT", "price_date": "2026-11-19"}),
        create(hub, instrument_type="treasury_bill", name="FGN (test)", series=None, tranche=None, closing_date=None,
               fields={"auction_date": "2026-11-18", "tenor_days": 91}),
        create(hub, instrument_type="fgn_bond", name="FGN (test)", series="TEST 2035", tranche=None, closing_date=None,
               fields={"auction_date": "2026-11-18"}),
        create(hub, instrument_type="corporate_bond", name="Listed Test Plc", closing_date=None,
               fields={"is_listed": True, "latest_price_date": "2026-11-19"}),
        create(hub, instrument_type="crowdfunding", name="Test Crowd Portal Ltd", series=None, tranche=None, closing_date=None,
               fields={"portal_url": "https://portal.example.com/", "registration_checked_on": "2026-11-19"}),
    ]
    for row in rows:
        approve(hub, row["id"])
    public = hub.get("/hub/public/offers", headers=PUB).json()["offers"]
    assert len(public) == 6
    assert all(o["data_date"] and o["status"] == "Latest published data" for o in public)
    # A corporate bond that is a primary offer still needs a closing date.
    offer = create(hub, instrument_type="corporate_bond", name="Primary Test Plc", closing_date=None)
    assert "closing_missing" in [c["code"] for c in approve(hub, offer["id"], expect=422)["detail"]["checks"]]


def test_out_of_date_rows_are_flagged(hub):
    fund = create(hub, instrument_type="fund", name="Stale Fund", series=None, tranche=None, closing_date=None,
                  source_checked_on="2026-11-01", fields={"valuation_date": "2026-11-01"})
    approve(hub, fund["id"])
    assert hub.get(f"/hub/public/offers/{fund['slug']}", headers=PUB).json()["out_of_date"] is True


def test_duplicate_issuer_series_and_tranche_is_flagged(hub):
    first = create(hub, name="Dup Issuer", series="Series 2", tranche="A")
    approve(hub, first["id"])
    second = create(hub, name="dup issuer", series="series 2", tranche="a")
    assert "duplicate" in [c["code"] for c in approve(hub, second["id"], expect=422)["detail"]["checks"]]


def test_expired_rating_is_flagged(hub):
    row = create(hub, fields={"ratings": [{"agency": "Test Agency", "grade": "A", "expiry": "2026-06-30", "belongs_to": "issuer"}]})
    codes = {c["code"]: c["level"] for c in row["checks"]}
    assert codes["rating_expired"] == "warning"
    approve(hub, row["id"])
    assert hub.get(f"/hub/public/offers/{row['slug']}", headers=PUB).json()["expired_ratings"]


# --- the guide's test rows ----------------------------------------------------

def test_agro_eknor_tranches_pass_the_yield_check_and_fail_when_moved_by_one_point(hub):
    rows = load_test_rows(hub)
    for tranche in ("Tranche A", "Tranche B"):
        row = rows[("Agro-Eknor", tranche)]
        assert row["is_test_data"] is True and row["stored_status"] == "Draft"
        assert row["yield_check"]["passes"] is True, row["yield_check"]
        assert "yield_mismatch" not in [c["code"] for c in row["checks"]]
        for delta in (1, -1):
            fields = dict(row["fields"], yield_pct=str(float(row["fields"]["yield_pct"]) + delta))
            moved = add_source(hub, {**row, "fields": fields})
            assert moved["yield_check"]["passes"] is False
            assert "yield_mismatch" in [c["code"] for c in approve(hub, moved["id"], expect=422)["detail"]["checks"]]
        add_source(hub, row)  # restore the real figure


def test_check_helper_matches_the_guide_formula():
    from decimal import Decimal

    from app.hub import checks, instruments

    cp = instruments.TYPES["commercial_paper"]
    assert checks.yield_check(cp, {"yield_pct": "22.0001", "discount_rate_pct": "18.9209", "tenor_days": 270})["passes"]
    assert checks.yield_check(cp, {"yield_pct": "23.75", "discount_rate_pct": "19.2020", "tenor_days": 364})["passes"]
    assert not checks.yield_check(cp, {"yield_pct": "22.06", "discount_rate_pct": "18.9209", "tenor_days": 270})["passes"]
    assert checks.implied_yield_pct(Decimal("18.9209"), 270).quantize(Decimal("0.01")) == Decimal("22.00")
    # Only where the formula fits: nothing to check without all three figures.
    assert checks.yield_check(cp, {"yield_pct": "22", "tenor_days": 270}) is None
    assert checks.yield_check(instruments.TYPES["fund"], {"published_return_pct": "20"}) is None


def test_test_rows_are_marked_and_carry_the_proshare_source(hub):
    # Phase 1b: the guide's test rows cite Proshare's round-up (checked 2 Jan
    # 2027) and stay marked TEST DATA.
    rows = load_test_rows(hub)
    assert hub.post("/hub/admin/test-data/load", headers=ADM).json()["created"] == 0  # no duplicates
    for row in rows.values():
        assert row["is_test_data"] and row["stored_status"] == "Draft"
        assert row["source_url"] == "https://proshare.co/articles/nigerias-financial-market-offerings-this-week-from-november-25-2026"
        assert row["source_checked_on"] == "2027-01-02"
        assert "source_missing" not in [c["code"] for c in row["checks"]]
        assert "TEST DATA" in row["notes"]
    ojaja = rows[("Ojaja Pan Africa", None)]
    assert ojaja["fields"].get("yield_pct") is None and ojaja["tenor_days"] is None
    assert [r["agency"] for r in ojaja["fields"]["ratings"]] == ["DataPro", "GCR"]


def test_veritasi_profit_rate_is_not_a_yield_and_its_rating_is_the_originators(hub):
    features(hub, search_pages=True)
    row = load_test_rows(hub)[("Veritasi Non-Interest SPV", None)]
    row = add_source(hub, row)
    approve(hub, row["id"])
    hub.state["today"] = date(2026, 12, 1)
    public = hub.get(f"/hub/public/offers/{row['slug']}", headers=PUB).json()
    assert public["is_test_data"] is True
    assert public["rates"] == [{"type": "Profit rate", "label": "Profit rate (% a year)", "value_pct": "23.00"}]
    assert public["fields"]["ratings"][0]["belongs_to"] == "originator"
    page = hub.get(f"/hub/pages/offers/{row['slug']}/", headers=PUB).text
    assert "Profit rate (% a year)</dt><dd>23.00%" in page
    assert "Originator&#x27;s rating" in page or "Originator's rating" in page
    assert not re.search(r"Yield \(% a year\)</dt><dd>23", page)
    assert "Yield (% a year)" not in page  # a missing figure is left out, not shown as "Not published"
    # A non-interest offer cannot carry a yield.
    bad = create(hub, name="Non Interest Test", fields={"is_non_interest": True, "yield_pct": "20"})
    assert "non_interest_yield" in [c["code"] for c in approve(hub, bad["id"], expect=422)["detail"]["checks"]]


def test_missing_figures_are_left_out_of_pages_and_say_not_published_in_exports(hub):
    features(hub, search_pages=True, exports=True)
    row = create(hub, name="Sparse Facts Ltd", closing_date="2026-12-10")
    approve(hub, row["id"])
    page = hub.get(f"/hub/pages/offers/{row['slug']}/", headers=PUB).text
    for label in ("Yield (% a year)", "Discount rate (% a year)", "Tenor (days)", "Minimum subscription (₦)", "Offer size (₦)"):
        assert label not in page
    assert "Not published" not in page
    assert "Closing date (Lagos)</dt><dd>10 Dec 2026" in page
    export = hub.get("/hub/admin/export.json", headers=ADM).json()["rows"][0]
    assert export["published_rate_pct"] == "Not published" and export["minimum_subscription_ngn"] == "Not published"


def test_offer_moves_to_the_archive_the_day_after_closing_lagos_time(hub):
    row = create(hub, name="Closing Test Plc", closing_date="2026-11-27")
    approve(hub, row["id"])
    hub.state["today"] = date(2026, 11, 27)  # closing day: still listed
    assert [o["slug"] for o in hub.get("/hub/public/offers", headers=PUB).json()["offers"]] == [row["slug"]]
    assert hub.get("/hub/public/archive", headers=PUB).json()["offers"] == []
    hub.state["today"] = date(2026, 11, 28)  # the day after: archived, same address
    assert hub.get("/hub/public/offers", headers=PUB).json()["offers"] == []
    archived = hub.get("/hub/public/archive", headers=PUB).json()["offers"]
    assert [o["slug"] for o in archived] == [row["slug"]] and archived[0]["status"] == "Closed"
    assert hub.get(f"/hub/public/offers/{row['slug']}", headers=PUB).json()["status"] == "Closed"


def test_lagos_date_boundary():
    from datetime import datetime, timezone

    from app.hub.timeutil import lagos_today

    # 23:30 UTC on 27 Nov is 00:30 on 28 Nov in Lagos (UTC+1).
    assert lagos_today(datetime(2026, 11, 27, 23, 30, tzinfo=timezone.utc)) == date(2026, 11, 28)
    assert lagos_today(datetime(2026, 11, 27, 22, 30, tzinfo=timezone.utc)) == date(2026, 11, 27)


# --- every instrument type ----------------------------------------------------

SAMPLE_FIELDS = {
    "commercial_paper": {"yield_pct": "20", "tenor_days": 180, "minimum_subscription_ngn": 5000000, "arrangers": ["Test House"]},
    "treasury_bill": {"auction_date": "2026-11-18", "tenor_days": 364, "stop_rate_pct": "18", "amount_offered_ngn": 100},
    "fgn_bond": {"auction_date": "2026-11-18", "coupon_pct": "19", "marginal_rate_pct": "19.5", "latest_price_date": "2026-11-19"},
    "fgn_savings_bond": {"offer_month": "November 2026", "tenor_years": 2, "coupon_pct": "17"},
    "sukuk": {"sukuk_structure": "Ijarah", "profit_rate_pct": "15", "arrangers": ["Test Bank"]},
    "green_bond": {"coupon_pct": "16", "use_of_proceeds": "Test solar projects", "listing_venue": "FMDQ"},
    "corporate_bond": {"coupon_pct": "18", "rate_basis": "Fixed", "security_or_guarantee": "As published (test)"},
    "state_bond": {"coupon_pct": "17", "listing_venue": "NGX"},
    "fund": {"fund_manager": "Test Managers", "published_return_pct": "21", "return_period": "7-day", "valuation_date": "2026-11-19"},
    "reit": {"ticker": "TREIT", "closing_price_ngn": "45.10", "price_date": "2026-11-19", "distribution_yield_pct": "8"},
    "crowdfunding": {"portal_url": "https://portal.example.com/", "sec_register_url": "https://sec.gov.ng/register/test", "campaign_name": "Test campaign"},
}
OWN_LABEL = {
    "commercial_paper": "Arrangers and dealers", "treasury_bill": "Stop rate (discount rate, % a year)",
    "fgn_bond": "Marginal rate (% a year)", "fgn_savings_bond": "Offer month", "sukuk": "Sukuk structure (for example Ijarah)",
    "green_bond": "Use of proceeds (as stated)", "corporate_bond": "Fixed or floating", "state_bond": "Listing venue",
    "fund": "Period the yield or return covers", "reit": "Ticker", "crowdfunding": "Intermediary&#x27;s own portal",
}


def test_every_instrument_type_can_be_entered_approved_and_displayed(hub):
    from app.hub import instruments

    features(hub, search_pages=True)
    assert set(SAMPLE_FIELDS) == set(instruments.TYPES)
    slugs = {}
    for key, fields in SAMPLE_FIELDS.items():
        row = create(hub, instrument_type=key, name=f"Test {key}", series="S1", tranche="T1",
                     opening_date="2026-11-10", closing_date="2026-12-15", fields=fields)
        approve(hub, row["id"])
        slugs[key] = row["slug"]
    for key, slug in slugs.items():
        detail = hub.get(f"/hub/public/offers/{slug}", headers=PUB).json()
        assert detail["instrument_type"] == key
        page = hub.get(f"/hub/pages/offers/{slug}/", headers=PUB).text
        assert OWN_LABEL[key] in page, key
    # Sukuk has no yield field at all; its profit rate is never a yield.
    sukuk = hub.get(f"/hub/public/offers/{slugs['sukuk']}", headers=PUB).json()
    assert [r["type"] for r in sukuk["rates"]] == ["Profit rate"]


def test_private_deals_and_unknown_fields_cannot_be_added(hub):
    for t in ("private_deal", "private_placement", "loan"):
        r = hub.post("/hub/admin/offers", json={"instrument_type": t, "name": "X"}, headers=ADM)
        assert r.status_code == 422 and "Private deals cannot be added" in r.text
    r = hub.post("/hub/admin/offers", json={"instrument_type": "fund", "name": "X", "fields": {"yield_pct": "9"}}, headers=ADM)
    assert r.status_code == 422
    r = hub.post("/hub/admin/offers", json={"instrument_type": "commercial_paper", "name": "X",
                                             "fields": {"offer_size_ngn": "5m"}}, headers=ADM)
    assert r.status_code == 422 and "full amount" in r.text


def test_crowdfunding_links_only_to_the_intermediarys_own_portal(hub):
    ok = create(hub, instrument_type="crowdfunding", name="Registered Portal Ltd", series=None, tranche=None, closing_date=None,
                fields={"portal_url": "https://portal.example.com/", "sec_register_url": "https://sec.gov.ng/cf/register"})
    approve(hub, ok["id"])
    # The campaign is a name only: there is no campaign link field.
    r = hub.post("/hub/admin/offers", headers=ADM, json={
        "instrument_type": "crowdfunding", "name": "X", "fields": {"campaign_url": "https://x.example.com/"}})
    assert r.status_code == 422
    # Tracking or referral codes are refused on any link.
    for url in ("https://portal.example.com/?ref=waterline", "https://portal.example.com/?utm_source=wl"):
        r = hub.post("/hub/admin/offers", headers=ADM, json={
            "instrument_type": "crowdfunding", "name": "Y", "fields": {"portal_url": url}})
        assert r.status_code == 422 and "tracking or referral" in r.text
    r = hub.post("/hub/admin/offers", headers=ADM, json={
        "instrument_type": "commercial_paper", "name": "Z", "source_url": "https://news.example.com/a?aff_id=1"})
    assert r.status_code == 422
    # The register entry must be on the SEC website, and a portal link is required.
    bad = create(hub, instrument_type="crowdfunding", name="Unregistered Ltd", series=None, tranche=None, closing_date=None,
                 fields={"portal_url": "https://p.example.com/", "sec_register_url": "https://sec-gov-ng.example.com/x"})
    assert "register_not_sec" in [c["code"] for c in approve(hub, bad["id"], expect=422)["detail"]["checks"]]
    none = create(hub, instrument_type="crowdfunding", name="No Portal Ltd", series=None, tranche=None, closing_date=None,
                  fields={"registration_checked_on": "2026-11-19"})
    assert "portal_missing" in [c["code"] for c in approve(hub, none["id"], expect=422)["detail"]["checks"]]


# --- sign-up, Brevo (mocked), unsubscribe -------------------------------------

def signup(hub, email="ada@example.com", **kw):
    body = {"name": "Ada", "email": email, "investor_type": "individual", "investment_size": "5m_25m",
            "preferred_tenor": "181_270", "weekly_consent": True}
    body.update(kw)
    return hub.post("/hub/public/signup", json=body, headers=PUB)


def confirm_token(hub):
    text = hub.brevo.send_email.call_args.kwargs["text"]
    return re.search(r"confirm/\?t=([\w-]+)", text).group(1)


def test_signup_uses_the_mocked_brevo_client_and_sends_nothing(hub):
    r = signup(hub)
    assert r.status_code == 200 and "preview_note" in r.json()
    hub.brevo.upsert_contact.assert_called_once()
    call = hub.brevo.send_email.call_args.kwargs
    assert call["kind"] == "confirmation" and "confirm/?t=" in call["text"]
    assert "Waterline publishes information only" in call["text"] and "unsubscribe" in call["text"].lower()
    from app.hub import brevo

    assert brevo.SENDING_ENABLED is False
    with pytest.raises(brevo.SendingDisabled):
        brevo.BrevoHttpClient()


def test_recording_client_never_sends_and_keeps_no_address(hub):
    from app.hub.brevo import RecordingBrevoClient
    from app.hub.models import HubEmailOutbox

    client = RecordingBrevoClient(hub.db)
    client.send_email(subscriber_id="s1", to_email="who@example.com", to_name="Who", kind="weekly",
                      subject="S", html="<p>x</p>", text="x", sender={})
    client.upsert_contact(subscriber_id="s1", email="who@example.com", attributes={}, list_ids=[])
    hub.db.flush()
    rows = hub.db.query(HubEmailOutbox).all()
    assert {r.status for r in rows} == {"not_sent"}
    assert all("who@example.com" not in (r.body_text or "") for r in rows)


def test_signup_validation_and_consent(hub):
    assert signup(hub, weekly_consent=False).status_code == 422
    assert signup(hub, email="not-an-email").status_code == 422
    assert signup(hub, investor_type="bvn_holder").status_code == 422
    assert signup(hub, investment_size="1bn").status_code == 422
    r = signup(hub, email="corp@example.com", investor_type="company_treasury", organisation_role="Treasurer, Test Co")
    assert r.status_code == 200
    from app.hub.models import HubSubscriber

    sub = hub.db.query(HubSubscriber).filter_by(email="corp@example.com").one()
    assert sub.weekly_consent and sub.weekly_consent_at is not None and sub.consent_method
    assert sub.status == "pending" and sub.organisation_role == "Treasurer, Test Co"
    for banned in ("bvn", "nin", "account_number", "id_document"):
        assert banned not in {c.name for c in HubSubscriber.__table__.columns}


def test_confirm_then_unsubscribe(hub):
    from app.hub.models import HubSubscriber

    signup(hub)
    token = confirm_token(hub)
    r = hub.post("/hub/public/confirm", json={"token": token}, headers=PUB)
    assert r.status_code == 200
    manage = r.json()["manage_token"]
    sub = hub.db.query(HubSubscriber).filter_by(email="ada@example.com").one()
    assert sub.status == "confirmed" and sub.confirmed_at
    assert hub.post("/hub/public/confirm", json={"token": token}, headers=PUB).status_code == 404
    prefs = hub.get(f"/hub/public/preferences?t={manage}", headers=PUB).json()
    assert prefs["email"] != "ada@example.com"  # masked
    assert hub.post("/hub/public/unsubscribe", json={"token": manage}, headers=PUB).status_code == 200
    hub.brevo.unsubscribe_contact.assert_called_once()
    hub.db.refresh(sub)
    assert sub.status == "unsubscribed" and not sub.weekly_consent and sub.unsubscribed_at


def test_signing_up_again_reveals_nothing(hub):
    signup(hub)
    hub.post("/hub/public/confirm", json={"token": confirm_token(hub)}, headers=PUB)
    hub.brevo.reset_mock()
    r = signup(hub)
    assert r.status_code == 200 and r.json()["message"].startswith("Thank you")
    hub.brevo.send_email.assert_not_called()


def test_honeypot_and_rate_limit(hub):
    assert signup(hub, website="spam").status_code == 200
    hub.brevo.send_email.assert_not_called()
    for i in range(9):
        signup(hub, email=f"p{i}@example.com")
    assert signup(hub, email="p99@example.com").status_code == 429


# --- alerts -------------------------------------------------------------------

def test_alert_preferences_are_saved_and_need_separate_consent(hub):
    from app.hub.models import HubSubscriber

    features(hub, alerts=True)
    signup(hub, email="alerts@example.com", alert_consent=True, alert_instruments=["commercial_paper"],
           alert_tenor_bands=["181_270"])
    hub.post("/hub/public/confirm", json={"token": confirm_token(hub)}, headers=PUB)
    signup(hub, email="noconsent@example.com", alert_consent=False, alert_instruments=["commercial_paper"])
    hub.post("/hub/public/confirm", json={"token": confirm_token(hub)}, headers=PUB)
    sub = hub.db.query(HubSubscriber).filter_by(email="alerts@example.com").one()
    assert sub.alert_consent and sub.alert_consent_at and sub.alert_instruments == ["commercial_paper"]
    assert sub.alert_tenor_bands == ["181_270"]
    assert signup(hub, email="x@example.com", alert_instruments=["private_deal"]).status_code == 422

    row = create(hub, name="Alert Test Plc", closing_date="2026-12-10", fields={"tenor_days": 200})
    approve(hub, row["id"])
    drafts = hub.post("/hub/admin/drafts/alerts", headers=ADM).json()
    assert drafts["sent"] is False
    assert [d["recipient_count"] for d in drafts["created"]] == [1]  # the one with separate alert consent
    hub.brevo.send_email.reset_mock()
    hub.post("/hub/admin/drafts/alerts", headers=ADM)
    hub.brevo.send_email.assert_not_called()

    # Subscribers can change or stop alerts.
    manage = sub.manage_token
    r = hub.post("/hub/public/preferences", json={"token": manage, "alert_consent": False}, headers=PUB)
    assert r.status_code == 200
    hub.db.refresh(sub)
    assert not sub.alert_consent and sub.alert_consent_at is None


def test_alert_choices_are_ignored_while_alerts_are_off(hub):
    from app.hub.models import HubSubscriber

    signup(hub, email="off@example.com", alert_consent=True, alert_instruments=["fund"])
    sub = hub.db.query(HubSubscriber).filter_by(email="off@example.com").one()
    assert not sub.alert_consent and sub.alert_instruments == []


# --- forwarding -----------------------------------------------------------------

def test_forwarded_visit_and_confirmed_signup_are_counted_without_an_email(hub):
    from app.hub.models import HubSubscriber

    features(hub, forwarding=True)
    signup(hub, email="sharer@example.com")
    hub.post("/hub/public/confirm", json={"token": confirm_token(hub)}, headers=PUB)
    code = hub.db.query(HubSubscriber).filter_by(email="sharer@example.com").one().forward_code
    assert "@" not in code and "sharer" not in code
    preview = hub.get("/hub/admin/edition/email-preview", headers=ADM).json()
    assert "?f=" in preview["text"] and "@" not in preview["text"].split("?f=")[1].split()[0]
    assert hub.post(f"/hub/public/forward/{code}/visit", headers=PUB).status_code == 204
    hub.post("/hub/public/forward/unknown-code/visit", headers=PUB)  # not counted
    signup(hub, email="friend@example.com", forward_code=code)
    hub.post("/hub/public/confirm", json={"token": confirm_token(hub)}, headers=PUB)
    stats = hub.get("/hub/admin/forwarding", headers=ADM).json()
    assert stats == {"visits": 1, "confirmed_signups": 1}
    assert "@" not in json.dumps(stats)


# --- issuer submissions -------------------------------------------------------

def test_issuer_submission_needs_a_source_and_lands_as_a_draft(hub):
    features(hub, submissions=True)
    body = {"instrument_type": "commercial_paper", "name": "Missing Offer Plc", "series": "Series 3", "tranche": "A",
            "closing_date": "2026-12-05", "fields": {"yield_pct": "21"}}
    r = hub.post("/hub/public/submissions", json=body, headers=PUB)
    assert r.status_code == 422 and "source" in r.text.lower()
    r = hub.post("/hub/public/submissions", json={**body, "source_url": SOURCE}, headers=PUB)
    assert r.status_code == 200
    rows = [o for o in hub.get("/hub/admin/offers", headers=ADM).json()["offers"] if o["origin"] == "issuer_submission"]
    assert len(rows) == 1 and rows[0]["stored_status"] == "Draft" and rows[0]["duplicate_of"] is None
    assert hub.get("/hub/public/offers", headers=PUB).json()["offers"] == []
    # A second submission of the same offer is flagged as a duplicate.
    hub.post("/hub/public/submissions", json={**body, "source_url": SOURCE}, headers=PUB)
    rows = [o for o in hub.get("/hub/admin/offers", headers=ADM).json()["offers"] if o["origin"] == "issuer_submission"]
    assert sum(1 for o in rows if o["duplicate_of"]) == 1
    # No payment and no contact fields: extra keys are ignored or refused.
    r = hub.post("/hub/public/submissions", headers=PUB, json={
        **body, "name": "Fee Plc", "source_url": SOURCE, "fields": {"listing_fee": "1000"}})
    assert r.status_code == 422


# --- exports, search pages, weekly edition, measures --------------------------

def test_admin_export_has_approved_rows_only_and_no_subscriber_data(hub):
    features(hub, exports=True)
    signup(hub, email="private.person@example.com")
    approved = create(hub, name="Export Plc", closing_date="2026-12-10",
                      fields={"yield_pct": "20", "tenor_days": 180, "minimum_subscription_ngn": 10000000})
    approve(hub, approved["id"])
    create(hub, name="Draft Export Plc", closing_date="2026-12-10")
    data = hub.get("/hub/admin/export.json", headers=ADM).json()
    assert [r["issuer"] for r in data["rows"]] == ["Export Plc"]
    row = data["rows"][0]
    assert row["rate_type"] == "Yield (% a year)" and row["published_rate_pct"] == "20"
    assert row["notice"].startswith("Waterline publishes information only")
    assert data["contains_test_data"] is False and row["test_data"] == ""
    csv_text = hub.get("/hub/admin/export.csv", headers=ADM).text
    for text in (json.dumps(data), csv_text):
        assert "private.person" not in text and "Draft Export" not in text and "@" not in text
    events = hub.get("/hub/admin/events", headers=ADM).json()["events"]
    assert sum(1 for e in events if e["action"] == "export") == 2  # every export is logged


def test_export_made_from_test_data_is_marked(hub):
    features(hub, exports=True)
    row = add_source(hub, load_test_rows(hub)[("Agro-Eknor", "Tranche A")])
    approve(hub, row["id"])
    data = hub.get("/hub/admin/export.json", headers=ADM).json()
    assert data["contains_test_data"] is True and data["rows"][0]["test_data"] == "TEST DATA"
    r = hub.get("/hub/admin/export.csv", headers=ADM)
    assert r.text.startswith("# TEST DATA") and "TEST-DATA" in r.headers["content-disposition"]


def test_search_pages_and_sitemap_cover_approved_rows_only(hub):
    features(hub, search_pages=True)
    a = create(hub, name="Search Issuer Plc", series="Series 1", tranche="A", closing_date="2026-11-25")
    approve(hub, a["id"])
    d = create(hub, name="Hidden Draft Plc", closing_date="2026-12-10")
    sitemap = hub.get("/hub/pages/sitemap.xml", headers=PUB).text
    assert f"https://waterline.ng/offers/{a['slug']}/" in sitemap
    assert "https://waterline.ng/issuers/search-issuer-plc/" in sitemap
    assert "https://waterline.ng/instruments/commercial-paper/" in sitemap
    assert d["slug"] not in sitemap and "hidden-draft" not in sitemap
    titles = set()
    for path in re.findall(r"<loc>https://waterline.ng(/[^<]+)</loc>", sitemap):
        r = hub.get(f"/hub/pages{path}", headers=PUB)
        assert r.status_code == 200 and r.headers["x-robots-tag"].startswith("noindex")
        html = r.text
        ld = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', html).group(1))
        assert ld["@context"] == "https://schema.org"
        assert f'<link rel="canonical" href="https://waterline.ng{path}">' in html
        assert '<meta name="robots" content="noindex,nofollow,noarchive">' in html
        assert "Notice." not in html and "Waterline publishes information only" not in html  # on About and Terms
        for p in ("about", "terms", "privacy"):
            assert f'<a href="https://waterline.ng/{p}/">' in html
        titles.add(re.search(r"<title>(.*?)</title>", html).group(1))
    assert len(titles) == 3  # each title is unique
    # Basic auth prompt for browsers, and closed offers keep their address.
    assert hub.get(f"/hub/pages/offers/{a['slug']}/").headers["www-authenticate"].startswith("Basic")
    hub.state["today"] = date(2026, 12, 1)
    page = hub.get(f"/hub/pages/offers/{a['slug']}/", headers=PUB).text
    assert '<span class="badge">Closed</span>' in page


def test_weekly_edition_defaults_to_wednesday_lagos_time(hub):
    from app.hub.timeutil import next_edition_date

    assert next_edition_date(date(2026, 11, 20)) == date(2026, 11, 25)  # Friday -> Wednesday
    assert next_edition_date(date(2026, 11, 25)) == date(2026, 11, 25)  # Wednesday itself
    ed = hub.get("/hub/admin/edition", headers=ADM).json()
    assert ed["weekday"] == "Wednesday" and date.fromisoformat(ed["edition_date"]).weekday() == 2
    assert "Treasury bill auction" in ed["timing"] and "Lagos" in ed["timing"]
    assert ed["edition_date"] == "2026-11-25"
    r = hub.post("/hub/admin/edition/approve", headers=ADM).json()
    assert r["sent"] is False and r["status"] == "approved"
    hub.brevo.send_email.assert_not_called()
    cfg = hub.get("/hub/public/config", headers=PUB).json()
    assert cfg["edition"]["weekday"] == "Wednesday" and cfg["sending_enabled"] is False


def test_weekly_measures_combine_small_groups(hub):
    for i in range(6):
        signup(hub, email=f"ind{i}@example.com", investor_type="individual", investment_size="under_5m")
        hub.post("/hub/public/confirm", json={"token": confirm_token(hub)}, headers=PUB)
    for i, t in enumerate(("cooperative", "company_treasury")):
        signup(hub, email=f"org{i}@example.com", investor_type=t, investment_size="25m_100m")
        hub.post("/hub/public/confirm", json={"token": confirm_token(hub)}, headers=PUB)
    m = hub.get("/hub/admin/measures", headers=ADM).json()
    assert m["confirmed_subscribers"] == 8
    assert {"group": "Individual", "count": 6} in m["by_investor_type"]
    assert {"group": "Other groups combined (each under 5)", "count": "Fewer than 5"} in m["by_investor_type"]
    assert all(isinstance(g["count"], str) or g["count"] >= 5 for g in m["by_investor_type"] + m["by_size_band"])
    assert m["confirmed_5m_plus"] == "Fewer than 5"
    assert m["week"]["timezone"] == "Africa/Lagos"
    assert "@" not in json.dumps(m)


def test_sender_address_must_be_on_waterline_ng(hub):
    assert hub.put("/hub/admin/settings", json={"sender_email": "list@gmail.com"}, headers=ADM).status_code == 422
    r = hub.put("/hub/admin/settings", json={"sender_email": "weekly@waterline.ng"}, headers=ADM)
    assert r.status_code == 200 and r.json()["sender_email"] == "weekly@waterline.ng"


def test_no_brevo_key_in_the_repo():
    pattern = re.compile(r"xkeysib-[0-9a-f]{20,}|xsmtpsib-[0-9a-f]{20,}")
    skip = {".git", "node_modules", ".venv", "__pycache__"}
    for path in REPO.rglob("*"):
        if path.is_file() and not (skip & set(path.parts)) and path.suffix in {".py", ".js", ".html", ".md", ".json", ".yml", ".txt", ".example"}:
            assert not pattern.search(path.read_text(errors="ignore")), path
