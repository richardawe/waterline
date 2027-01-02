"""How to buy and "Connect me with this firm" (2 Jan 2027).

- A how-to-buy panel on offer pages and a short line on cards, worded per
  instrument type in one config (app/hub/how_to_buy.py) that admin can edit.
- No minimum is shown unless the record has one.
- Funds take an optional manager_url (admin and importer).
- The connect button appears only when an active partner covers the
  offer's type; requests are stored, shown in admin with a status, and
  nothing is sent while sending is off.

Uses the phase 1 `hub` client (Brevo mocked, network blocked, Lagos date
fixed at 20 Nov 2026). Sample partners here exist only inside each test's
rolled-back transaction.
"""

import re
from pathlib import Path

import pytest

from tests.conftest import requires_db
from tests.test_hub import ADM, PUB, approve, create, hub  # noqa: F401  (hub is a fixture)

pytestmark = requires_db

ROOT = Path(__file__).resolve().parents[2]
SOURCE = "https://www.example.org/offer-notice"


@pytest.fixture()
def mail_ok(monkeypatch):
    """No live DNS: every domain has a mail server unless a test says otherwise."""
    from app.collections import email_check, form_guard

    form_guard.reset_state()
    monkeypatch.setattr(email_check, "has_mail_server", lambda domain: True)


def add(hub, key, fields, **kw):
    body = dict(instrument_type=key, name=f"Test {key}", series=None, tranche=None, opening_date="2026-11-10",
                closing_date="2026-12-15", fields=fields)
    body.update(kw)
    row = create(hub, **body)
    approve(hub, row["id"])
    return row["slug"]


def detail(hub, slug):
    r = hub.get(f"/hub/public/offers/{slug}", headers=PUB)
    assert r.status_code == 200, r.text
    return r.json()


def partner(hub, **kw):
    body = {"name": "Sample Securities Limited", "sec_licence_type": "Broker/Dealer", "sec_licence_number": "SAMPLE-0001",
            "instrument_types": ["fgn_savings_bond", "treasury_bill"], "intro_email": "intros@example.com", "active": True}
    body.update(kw)
    r = hub.post("/hub/admin/partners", json=body, headers=ADM)
    assert r.status_code == 200, r.text
    return r.json()


def savings_bond(hub, minimum=None, month="November 2026", **kw):
    fields = {"offer_month": month, "tenor_years": 2, "coupon_pct": "17"}
    if minimum is not None:
        fields["minimum_subscription_ngn"] = minimum
    return add(hub, "fgn_savings_bond", fields, **kw)


# --- how to buy: wording per type ----------------------------------------------

def test_panel_wording_per_instrument_type(hub):
    slugs = {
        "treasury_bill": add(hub, "treasury_bill", {"auction_date": "2026-11-18", "tenor_days": 364, "stop_rate_pct": "18"}, closing_date=None),
        "fgn_bond": add(hub, "fgn_bond", {"auction_date": "2026-11-18", "coupon_pct": "19", "latest_price_date": "2026-11-19"}, series="FGN 2034", closing_date=None),
        "fgn_savings_bond": savings_bond(hub),
        "fund": add(hub, "fund", {"fund_manager": "Test Managers Ltd", "fund_type": "Money market fund", "valuation_date": "2026-11-19"}, closing_date=None, opening_date=None),
        "reit": add(hub, "reit", {"ticker": "TREIT", "price_date": "2026-11-19"}, closing_date=None, opening_date=None),
    }
    want = {
        "treasury_bill": "through your bank or a stockbroker",
        "fgn_bond": "primary dealer appointed by the DMO",
        "fgn_savings_bond": "stockbroker approved by the DMO",
        "fund": "directly from the fund manager",
        "reit": "through a stockbroker on NGX",
    }
    for key, slug in slugs.items():
        b = detail(hub, slug)["how_to_buy"]
        assert b and want[key] in b["text"], (key, b)
        assert b["short"] and "note" not in b, key  # the notice is on About and Terms, not in every panel
    bond = detail(hub, slugs["fgn_bond"])["how_to_buy"]["text"]
    assert "auction minimum is high" in bond and "secondary market" in bond and "₦" not in bond
    assert "The manager is Test Managers Ltd." in detail(hub, slugs["fund"])["how_to_buy"]["text"]
    # The offers list and cards carry the short line too.
    listed = {o["slug"]: o for o in hub.get("/hub/public/offers", headers=PUB).json()["offers"]}
    assert listed[slugs["reit"]]["how_to_buy"]["short"] == "Through a stockbroker on NGX."


def test_fsdh_type_fund_offer_keeps_its_fund_type_and_gets_the_fund_offer_wording(hub):
    slug = add(hub, "fund", {"fund_manager": "FSDH Asset Management Limited",
                             "fund_type": "Infrastructure fund (closed-ended collective investment scheme)", "unit_price_ngn": "100"},
               name="FSDH Infrastructure Debt Fund Series 1", opening_date="2026-11-01", closing_date="2027-01-07")
    d = detail(hub, slug)
    assert d["instrument_type"] == "fund" and d["instrument_label"] == "Infrastructure fund (closed-ended)"
    assert d["how_to_buy"]["key"] == "fund_offer"
    assert "fund manager or the receiving agents named in the offer documents" in d["how_to_buy"]["text"]


def test_other_types_have_no_panel_unless_admin_sets_wording(hub):
    slug = add(hub, "commercial_paper", {"yield_pct": "20", "tenor_days": 180}, series="S1", tranche="A")
    assert detail(hub, slug)["how_to_buy"] is None
    r = hub.put("/hub/admin/how-to-buy", json={"commercial_paper": {"text": "Buy through the issuing house named in the notice.",
                                                                    "short": "Through the issuing house."}}, headers=ADM)
    assert r.status_code == 200, r.text
    assert detail(hub, slug)["how_to_buy"]["text"] == "Buy through the issuing house named in the notice."


def test_admin_edits_resets_and_hides_the_wording_without_code(hub):
    slug = add(hub, "reit", {"ticker": "TREIT", "price_date": "2026-11-19"}, closing_date=None, opening_date=None)
    got = hub.get("/hub/admin/how-to-buy", headers=ADM).json()
    assert "fund_offer" in got["keys"] and set(got["defaults"]) <= set(got["keys"]) and got["saved"] == {}
    hub.put("/hub/admin/how-to-buy", json={"reit": {"text": "Buy units through any stockbroker on NGX.", "short": "Any NGX stockbroker."}}, headers=ADM)
    assert detail(hub, slug)["how_to_buy"]["short"] == "Any NGX stockbroker."
    hub.put("/hub/admin/how-to-buy", json={"reit": {"text": "", "short": ""}}, headers=ADM)
    assert detail(hub, slug)["how_to_buy"] is None  # empty text hides the panel
    hub.put("/hub/admin/how-to-buy", json={"reit": None}, headers=ADM)
    assert "stockbroker on NGX (Nigerian Exchange)" in detail(hub, slug)["how_to_buy"]["text"]  # back to the default
    # Bad input is refused; the general settings route cannot write it.
    assert hub.put("/hub/admin/how-to-buy", json={"private_deal": {"text": "x"}}, headers=ADM).status_code == 422
    assert hub.put("/hub/admin/how-to-buy", json={"reit": {"text": "From {bvn}."}}, headers=ADM).status_code == 422
    assert hub.put("/hub/admin/settings", json={"how_to_buy": {}}, headers=ADM).status_code == 422
    assert "how_to_buy" not in hub.get("/hub/admin/settings", headers=ADM).json()
    assert hub.get("/hub/admin/how-to-buy").status_code == 401


# --- how to buy: the minimum rule ---------------------------------------------

def test_no_minimum_is_stated_unless_the_record_has_one(hub):
    from app.hub import how_to_buy

    # The defaults never carry a figure of their own.
    for entry in how_to_buy.DEFAULTS.values():
        assert "₦" not in entry["text"] + entry["short"] and not re.search(r"\d", entry["text"] + entry["short"])
    none = detail(hub, savings_bond(hub))["how_to_buy"]
    assert "₦" not in none["text"] and "₦" not in none["short"] and "minimum" not in none["text"].lower()
    five = detail(hub, savings_bond(hub, minimum=5000, month="December 2026"))["how_to_buy"]
    assert "The minimum for this offer is ₦5,000." in five["text"] and five["short"].endswith("From ₦5,000.")
    ten = detail(hub, savings_bond(hub, minimum=10000, month="January 2027"))["how_to_buy"]
    assert "₦10,000" in ten["text"] and "₦5,000" not in ten["text"] + ten["short"]


def test_fill_leaves_out_sentences_without_a_value():
    from app.hub.how_to_buy import fill

    assert fill("Buy here. From {minimum}. Ask {fund_manager}.", {"minimum": None, "fund_manager": "Acme"}) == "Buy here. Ask Acme."
    assert fill("From {minimum}.", {"minimum": None}) == ""


# --- manager_url -----------------------------------------------------------------

def test_manager_url_is_set_by_admin_and_the_importer_and_linked_from_the_panel(hub):
    slug = add(hub, "fund", {"fund_manager": "Test Managers Ltd", "fund_type": "Money market fund", "valuation_date": "2026-11-19",
                             "manager_url": "https://www.testmanagers.example.com/"}, closing_date=None, opening_date=None)
    b = detail(hub, slug)["how_to_buy"]
    assert b["manager_url"] == "https://www.testmanagers.example.com/" and b["manager_name"] == "Test Managers Ltd"
    # Tracking codes are refused, as for every link.
    r = hub.post("/hub/admin/offers", json={"instrument_type": "fund", "name": "Tracked Fund", "source_url": SOURCE,
                                            "fields": {"manager_url": "https://m.example.com/?utm_source=x"}}, headers=ADM)
    assert r.status_code == 422
    # Import: a fund record and a factsheet record can both set it.
    rec = {"instrument_type": "fund", "fund_name": "Imported Money Market Fund", "fund_manager": "Imp Managers",
           "fund_type": "Money market fund", "valuation_date": "2026-11-19", "manager_url": "https://imp.example.com/",
           "source_url": SOURCE, "date_checked": "2026-11-20", "status": "Draft"}
    rep = hub.post("/hub/admin/import", json=[rec], headers=ADM).json()
    assert rep["rejected"] == [] and len(rep["created"]) == 1
    sheet = {"fund_name": "Imported Money Market Fund", "manager_url": "https://imp.example.com/funds/mmf"}
    rep = hub.post("/hub/admin/import", json=[sheet], headers=ADM).json()
    assert rep["rejected"] == [], rep
    rows = [o for o in hub.get("/hub/admin/offers", headers=ADM).json()["offers"] if o["name"] == "Imported Money Market Fund"]
    assert rows[-1]["fields"]["manager_url"] == "https://imp.example.com/funds/mmf"


# --- connect me with this firm: button visibility ------------------------------

def test_button_is_hidden_with_no_partners_and_with_inactive_or_non_covering_ones(hub):
    slug = savings_bond(hub)
    assert detail(hub, slug)["connect"] is None
    partner(hub, active=False)
    assert detail(hub, slug)["connect"] is None
    partner(hub, name="Bond Only Ltd", instrument_types=["fgn_bond"])
    assert detail(hub, slug)["connect"] is None


def test_button_appears_with_an_active_covering_partner_and_names_it_in_the_consent(hub):
    slug = savings_bond(hub)
    p = partner(hub)
    c = detail(hub, slug)["connect"]
    assert c["partner"] == {"id": p["id"], "name": "Sample Securities Limited", "sec_licence_type": "Broker/Dealer",
                            "sec_licence_number": "SAMPLE-0001"}
    assert "intro_email" not in c["partner"] and "intros@example.com" not in str(c)
    assert c["consent_text"] == ("I agree Waterline can pass my details to Sample Securities Limited, a firm licensed by the SEC, "
                                 "who will contact me. Waterline does not hold money or give advice")
    # Switching the partner off hides the button again.
    body = {k: p[k] for k in ("name", "sec_licence_type", "sec_licence_number", "instrument_types", "intro_email")}
    assert hub.put(f"/hub/admin/partners/{p['id']}", json={**body, "active": False}, headers=ADM).status_code == 200
    assert detail(hub, slug)["connect"] is None


def test_partner_validation_and_admin_only(hub):
    assert hub.post("/hub/admin/partners", json={"name": "X"}).status_code == 401
    for bad in ({"name": ""}, {"sec_licence_number": ""}, {"intro_email": "nope"}, {"instrument_types": []},
                {"instrument_types": ["private_deal"]}):
        body = {"name": "Firm", "sec_licence_type": "Broker/Dealer", "sec_licence_number": "N1",
                "instrument_types": ["reit"], "intro_email": "a@example.com", "active": True}
        body.update(bad)
        assert hub.post("/hub/admin/partners", json=body, headers=ADM).status_code == 422, bad
    listed = hub.get("/hub/admin/partners", headers=ADM).json()
    assert listed["partners"] == [] and "reit" in listed["instrument_types"]


# --- connect me with this firm: the form ----------------------------------------

def ask(hub, slug, **kw):
    body = {"offer_slug": slug, "name": "Ada Obi", "email": "ada@example.com", "phone": "+234 801 234 5678",
            "amount_range": "under_5m", "consent": True}
    body.update(kw)
    return hub.post("/hub/public/intro-requests", json=body, headers=PUB)


def stored(hub):
    from app.hub.models import HubIntroRequest

    return hub.db.query(HubIntroRequest).all()


def test_request_is_stored_with_the_consent_and_sends_nothing(hub, mail_ok):
    slug = savings_bond(hub)
    p = partner(hub)
    r = ask(hub, slug, partner_id=p["id"])
    assert r.status_code == 200, r.text
    assert "Sample Securities Limited" in r.json()["message"] and "by hand" in r.json()["preview_note"]
    [req] = stored(hub)
    assert (req.name, req.email, req.phone, req.amount_range, req.status) == ("Ada Obi", "ada@example.com", "+234 801 234 5678", "under_5m", "new")
    assert req.partner_id == p["id"] and req.partner_name == "Sample Securities Limited" and req.offer_slug == slug
    assert req.consent_text.startswith("I agree Waterline can pass my details to Sample Securities Limited,") and req.consent_at
    hub.brevo.send_email.assert_not_called()
    hub.brevo.upsert_contact.assert_not_called()


def test_form_validation_and_consent_required(hub, mail_ok):
    slug = savings_bond(hub)
    partner(hub)
    assert ask(hub, slug, consent=False).status_code == 422
    assert ask(hub, slug, name="  ").status_code == 422
    assert ask(hub, slug, email="not-an-email").status_code == 422
    assert ask(hub, slug, phone="call me").status_code == 422
    assert ask(hub, slug, amount_range="1bn").status_code == 422
    assert ask(hub, "no-such-offer").status_code == 404
    assert ask(hub, slug, partner_id="00000000-0000-0000-0000-000000000000").status_code == 409  # the named firm changed
    assert stored(hub) == []
    # Phone and amount range are optional.
    assert ask(hub, slug, phone=None, amount_range=None).status_code == 200
    assert len(stored(hub)) == 1


def test_no_request_without_a_covering_partner(hub, mail_ok):
    slug = savings_bond(hub)
    assert ask(hub, slug).status_code == 404
    partner(hub, instrument_types=["reit"])
    assert ask(hub, slug).status_code == 404
    assert stored(hub) == []


def test_bvn_bank_and_id_fields_are_refused_and_never_stored(hub, mail_ok):
    from app.hub.models import HubIntroRequest, HubPartner

    slug = savings_bond(hub)
    partner(hub)
    for extra in ({"bvn": "12345678901"}, {"nin": "12345678901"}, {"account_number": "0123456789"},
                  {"bank_name": "Test Bank"}, {"id_document": "passport"}):
        assert ask(hub, slug, **extra).status_code == 422, extra
    assert stored(hub) == []
    cols = {c.name for c in HubIntroRequest.__table__.columns} | {c.name for c in HubPartner.__table__.columns}
    for banned in ("bvn", "nin", "bank", "account", "id_document", "passport"):
        assert not any(banned in c for c in cols), banned


def test_abuse_protection_honeypot_turnstile_repeat_cap_email_and_ip_limit(hub, mail_ok, monkeypatch):
    from app.collections import email_check, form_guard
    from app.hub import api_public

    slug = savings_bond(hub)
    partner(hub)
    # Honeypot: same answer, nothing stored.
    assert ask(hub, slug, website="spam").status_code == 200 and stored(hub) == []
    # Turnstile (PR #112's check): a failed token stores nothing, same answer.
    monkeypatch.setattr(form_guard, "turnstile_ok", lambda token: False)
    assert ask(hub, slug).status_code == 200 and stored(hub) == []
    monkeypatch.setattr(form_guard, "turnstile_ok", lambda token: token == "good")
    assert ask(hub, slug, turnstile_token="good").status_code == 200 and len(stored(hub)) == 1
    # One request per address per offer a day.
    assert ask(hub, slug, turnstile_token="good").status_code == 200 and len(stored(hub)) == 1
    # Email check: no mail server or a throwaway domain is refused.
    monkeypatch.setattr(email_check, "has_mail_server", lambda domain: False)
    assert ask(hub, slug, email="b@nomail.example.com", turnstile_token="good").status_code == 422
    monkeypatch.setattr(email_check, "has_mail_server", lambda domain: True)
    assert ask(hub, slug, email="b@mailinator.com", turnstile_token="good").status_code == 422
    # Site-wide hourly cap (the Collections setting): over it, nothing stored.
    monkeypatch.setattr(form_guard, "hourly_cap", lambda: 1)
    assert ask(hub, slug, email="c@example.com", turnstile_token="good").status_code == 200 and len(stored(hub)) == 1
    # Per-IP limit on the hub's public forms.
    api_public.reset_rate_limits()
    for i in range(api_public.FORM_LIMIT_PER_HOUR):
        ask(hub, slug, email=f"p{i}@example.com")
    assert ask(hub, slug, email="last@example.com").status_code == 429


def test_turnstile_site_key_is_offered_only_when_both_keys_are_set(hub, monkeypatch):
    from app.config import get_settings

    slug = savings_bond(hub)
    partner(hub)
    assert detail(hub, slug)["connect"]["turnstile_site_key"] is None
    monkeypatch.setenv("TURNSTILE_SITE_KEY", "sample-site-key")
    monkeypatch.setenv("TURNSTILE_SECRET_KEY", "s")
    get_settings.cache_clear()
    assert detail(hub, slug)["connect"]["turnstile_site_key"] == "sample-site-key"
    get_settings.cache_clear()


# --- admin: requests and status --------------------------------------------------

def test_admin_sees_requests_for_manual_forwarding_and_changes_status(hub, mail_ok):
    slug = savings_bond(hub)
    partner(hub)
    ask(hub, slug)
    assert hub.get("/hub/admin/intro-requests").status_code == 401
    d = hub.get("/hub/admin/intro-requests", headers=ADM).json()
    assert d["sending_enabled"] is False and d["sending_possible"] is False and d["brevo_api_key_env"] == "BREVO_API_KEY"
    assert d["counts"] == {"new": 1, "sent_to_partner": 0, "closed": 0}
    [r] = d["requests"]
    assert r["status"] == "new" and r["status_label"] == "New" and r["amount_range_label"] == "Under ₦5m"
    assert "Ada Obi" in r["forward_text"] and "ada@example.com" in r["forward_text"] and r["consent_text"] in r["forward_text"]
    for status, label in (("sent_to_partner", "Sent to partner"), ("closed", "Closed"), ("new", "New")):
        out = hub.post(f"/hub/admin/intro-requests/{r['id']}/status", json={"status": status}, headers=ADM).json()
        assert out["status"] == status and out["status_label"] == label and out["status_changed_at"]
    assert hub.post(f"/hub/admin/intro-requests/{r['id']}/status", json={"status": "paid"}, headers=ADM).status_code == 422
    assert hub.get("/hub/admin/intro-requests?status=closed", headers=ADM).json()["requests"] == []
    hub.brevo.send_email.assert_not_called()


# --- sending stays off -------------------------------------------------------------

def test_sending_stays_off_even_with_the_key_set(hub, mail_ok, monkeypatch):
    from app.config import get_settings
    from app.hub import brevo, intros

    assert brevo.SENDING_ENABLED is False
    monkeypatch.setenv("BREVO_API_KEY", "x")
    get_settings.cache_clear()
    assert intros.sending_possible() is False  # the switch in code is off
    slug = savings_bond(hub)
    partner(hub)
    assert ask(hub, slug).status_code == 200
    hub.brevo.send_email.assert_not_called()
    assert stored(hub)[0].status == "new"
    # With the switch on but no key, still nothing.
    monkeypatch.delenv("BREVO_API_KEY")
    get_settings.cache_clear()
    monkeypatch.setattr(brevo, "SENDING_ENABLED", True)
    assert intros.sending_possible() is False
    get_settings.cache_clear()
    src = (ROOT / "backend" / "app" / "hub" / "brevo.py").read_text()
    assert re.search(r"^SENDING_ENABLED = False$", src, re.M)


# --- pages -------------------------------------------------------------------------

def test_privacy_page_covers_introductions_under_the_ndpa():
    html = (ROOT / "hub" / "privacy" / "index.html").read_text(encoding="utf-8")
    assert "<h2>Introductions to a licensed firm</h2>" in html
    assert "Nigeria Data Protection Act 2023" in html
    assert "Connect me with this firm" in html


def test_offer_page_script_renders_the_panel_and_form_without_identity_fields():
    js = (ROOT / "assets" / "hub.js").read_text(encoding="utf-8")
    assert "buyPanel(o, API, sessionId())" in js and "buyShort(o)" in js and '"/hub/public/intro-requests"' in js
    assert "hub-buy-note" not in js and "Information only." not in js  # no repeated notice in the panel or card
    for name in re.findall(r'name="([a-z_]+)"', js[js.index("function connectHtml"):js.index("var pure")]):
        assert name in ("name", "email", "phone", "amount_range", "consent", "website"), name
