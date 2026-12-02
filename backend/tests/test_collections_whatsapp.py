"""WhatsApp Cloud API: settings stay secret, templates are submitted with
named parameters (and a no-discount variant), a queued message goes out as
its approved template under the usual conduct checks, and webhooks (signed
with the app secret) bring in replies, STOP and delivery statuses."""

import hashlib
import hmac
import json
import time
from datetime import timedelta

import pytest
from sqlalchemy import select, text

from app.collections import outreach, templates, whatsapp
from app.collections.models import InboundMessage, OutreachItem, WaMessage, WaTemplate
from app.collections.timeutil import lagos_date, utcnow
from tests.collections_factory import make_account, make_client, make_ops
from tests.conftest import requires_db

pytestmark = requires_db

PHONE = "+2348031234567"


class FakeGraph:
    def __init__(self):
        self.calls = []
        self.n = 0

    def __call__(self, cfg, method, path, payload=None):
        self.calls.append((method, path, payload))
        if path.endswith("/messages"):
            self.n += 1
            return {"messages": [{"id": f"wamid.TEST{self.n}"}]}
        if "/message_templates" in path and method == "POST":
            return {"id": "tpl1", "status": "PENDING"}
        if "/message_templates" in path:
            return {"data": [{"name": n, "status": "APPROVED", "id": "x"} for n in self.names]}
        if "fields=display_phone_number" in path:
            return {"display_phone_number": "+1 555-058-4319", "verified_name": "Test Number", "quality_rating": "GREEN"}
        raise AssertionError(path)

    names: list = []


def _connect(db, monkeypatch) -> FakeGraph:
    fake = FakeGraph()
    monkeypatch.setattr(whatsapp, "_call", fake)
    whatsapp.save_settings(db, {"phone_number_id": "1335405489665397", "waba_id": "2151893508741594",
                                "access_token": "EAAG-secret-token", "app_secret": "appsecret123"}, "admin")
    db.flush()
    return fake


def _approve(db, segment: str, key: str = "INTRO", version: int = 2, variant: str = "", language: str | None = "en"):
    """An APPROVED row for one of our debtor templates, with its wording in place."""
    if not segment.startswith("prospect_"):
        templates.ensure_defaults(db, segment)
    row = WaTemplate(segment=segment, key=key, version=version, variant=variant, status="APPROVED", language=language,
                     meta_name=f"wl_{segment}_{key.lower()}_v{version}" + (f"_{variant}" if variant else ""))
    db.add(row)
    db.flush()
    return row


def _signed(payload: dict, secret="appsecret123") -> tuple[bytes, dict]:
    raw = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return raw, {"X-Hub-Signature-256": sig, "Content-Type": "application/json"}


def _incoming(frm: str, body: str, wamid: str, ts: int | None = None) -> dict:
    return {"object": "whatsapp_business_account", "entry": [{"changes": [{"field": "messages", "value": {
        "contacts": [{"wa_id": frm, "profile": {"name": "Adaeze"}}],
        "messages": [{"from": frm, "id": wamid, "timestamp": str(ts or int(time.time())), "type": "text",
                      "text": {"body": body}}]}}]}]}


def _queued(db, account, client, key="INTRO") -> OutreachItem:
    tpl = templates.active(db, key, client.segment)
    values = {"debtor_first_name": "Adaeze", "client_name": client.business_name, "description": account.description,
              "balance": "₦150,000.00", "link": "https://waterline.ng/collections/p/x"}  # INTRO's own placeholders
    item = OutreachItem(account_id=account.id, client_id=client.id, template_key=key, template_version=tpl.version,
                        rendered_text=templates.render(tpl.body, values), render_values=json.dumps(values),
                        queue_date=lagos_date(utcnow()), scheduled_for=utcnow(), status="Queued")
    db.add(item)
    db.flush()
    return item


def test_channel_settings_are_admin_only_and_secrets_never_returned(cl_api, cl_db, monkeypatch):
    fake = FakeGraph()
    monkeypatch.setattr(whatsapp, "_call", fake)
    _, ops_h = make_ops(cl_db, role="Ops")
    _, admin_h = make_ops(cl_db, role="Admin")
    assert cl_api.put("/collections/ops/channels/whatsapp", headers=ops_h, json={}).status_code == 403
    r = cl_api.put("/collections/ops/channels/whatsapp", headers=admin_h, json={
        "phone_number_id": "1335405489665397", "waba_id": "2151893508741594",
        "access_token": "EAAG-secret-token", "app_secret": "appsecret123"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["connected"] and out["has_token"] and out["has_app_secret"] and out["display_number"] == "+1 555-058-4319"
    assert len(out["verify_token"]) > 20 and out["webhook_url"].endswith("/collections/whatsapp/webhook")
    dumped = json.dumps(out) + json.dumps(cl_api.get("/collections/ops/channels", headers=admin_h).json())
    assert "EAAG-secret-token" not in dumped and "appsecret123" not in dumped
    raw = cl_db.execute(text("SELECT settings FROM cl_channel WHERE key = 'whatsapp'")).scalar_one()
    assert "EAAG" not in raw
    # saving again without secrets keeps them
    cl_api.put("/collections/ops/channels/whatsapp", headers=admin_h, json={"waba_id": "2151893508741594"})
    assert whatsapp.config(cl_db)["access_token"] == "EAAG-secret-token"

    _approve(cl_db, "estate")
    r = cl_api.post("/collections/ops/channels/whatsapp/test", headers=admin_h, json={"to": "08031234567"})
    assert r.status_code == 200, r.text
    assert r.json()["template"] == "wl_estate_intro_v2"
    method, path, payload = fake.calls[-1]
    assert path == "/1335405489665397/messages" and payload["template"]["name"] == "wl_estate_intro_v2"
    assert payload["to"] == "2348031234567"  # typed locally, sent with the country code


def test_templates_submitted_with_named_params_and_no_discount_variant(cl_api, cl_db, monkeypatch):
    fake = _connect(cl_db, monkeypatch)
    FakeGraph.names = []
    _, admin_h = make_ops(cl_db, role="Admin")
    r = cl_api.post("/collections/ops/channels/whatsapp/templates/submit", headers=admin_h)
    assert r.status_code == 200, r.text
    posts = [c[2] for c in fake.calls if c[0] == "POST" and "message_templates" in c[1]]
    names = {p["name"] for p in posts}
    # v1 names were deleted by Meta and are blocked; templates are on version 2
    assert "wl_school_intro_v2" in names and "wl_school_reminder_v2_nd" in names and "wl_estate_intro_v2" in names
    assert not any(n.startswith(("wl_school_", "wl_estate_")) and "_v1" in n for n in names)
    reminder = next(p for p in posts if p["name"] == "wl_school_reminder_v2")
    nd = next(p for p in posts if p["name"] == "wl_school_reminder_v2_nd")
    assert reminder["parameter_format"] == "NAMED" and reminder["category"] == "UTILITY"
    assert "{{discount_line}}" in reminder["components"][0]["text"] and "discount_line" not in nd["components"][0]["text"]
    assert {e["param_name"] for e in nd["components"][0]["example"]["body_text_named_params"]} >= {"client_name", "link"}
    categories = {p["name"]: p["category"] for p in posts}
    assert categories["wl_school_plan_offer_v2"] == categories["wl_estate_plan_offer_v2"] == "MARKETING"
    assert {c for n, c in categories.items() if "plan_offer" not in n and not n.startswith("wl_prospect_")} == {"UTILITY"}
    # a second submit doesn't resubmit pending ones
    n = len(fake.calls)
    cl_api.post("/collections/ops/channels/whatsapp/templates/submit", headers=admin_h)
    assert len(fake.calls) == n
    FakeGraph.names = ["wl_school_intro_v2"]
    rows = cl_api.post("/collections/ops/channels/whatsapp/templates/sync", headers=admin_h).json()["templates"]
    assert next(t for t in rows if t["name"] == "wl_school_intro_v2")["status"] == "APPROVED"
    # one Meta no longer lists (this fake only has intro) is marked as gone, not left PENDING
    assert next(t for t in rows if t["name"] == "wl_school_reminder_v2")["status"] == "NOT_ON_META"


def test_submit_links_templates_already_on_meta_instead_of_posting(cl_api, cl_db, monkeypatch):
    """The _v2 templates were created by hand in WhatsApp Manager: Submit links
    them (name, id, status) and only POSTs the ones Meta doesn't have."""
    fake = _connect(cl_db, monkeypatch)
    FakeGraph.names = ["wl_school_intro_v2", "wl_school_plan_offer_v2", "wl_school_reminder_v2_nd"]
    _, admin_h = make_ops(cl_db, role="Admin")
    r = cl_api.post("/collections/ops/channels/whatsapp/templates/submit", headers=admin_h)
    assert r.status_code == 200, r.text
    out = r.json()
    posted = {c[2]["name"] for c in fake.calls if c[0] == "POST" and "message_templates" in c[1]}
    assert not posted & set(FakeGraph.names) and "wl_school_reminder_v2" in posted
    assert out["linked"] == 3 and out["submitted"] == len(posted)
    rows = {t.meta_name: t for t in cl_db.execute(select(WaTemplate)).scalars()}
    for name in FakeGraph.names:
        assert rows[name].status == "APPROVED" and rows[name].meta_id == "x" and rows[name].version == 2
    # one lookup on Meta per submit, and nothing at all when everything is already known
    assert sum(1 for c in fake.calls if c[0] == "GET" and "message_templates" in c[1]) == 1
    n = len(fake.calls)
    cl_api.post("/collections/ops/channels/whatsapp/templates/submit", headers=admin_h)
    assert len(fake.calls) == n
    FakeGraph.names = []


def test_new_databases_start_templates_at_version_2(cl_db):
    templates.ensure_defaults(cl_db, "school")
    tpl = templates.active(cl_db, "INTRO", "school")
    assert tpl.version == 2
    assert whatsapp._meta_name("school", tpl.key, tpl.version, "") == "wl_school_intro_v2"
    assert whatsapp.leads_digest_name() == "wl_internal_leads_digest_v1"


def test_queue_item_sends_as_approved_template_and_counts_as_sent(cl_api, cl_db, monkeypatch):
    fake = _connect(cl_db, monkeypatch)
    _, h = make_ops(cl_db, role="Ops")
    client, _ = make_client(cl_db)
    account = make_account(cl_db, client, phone=PHONE)
    item = _queued(cl_db, account, client)

    q = cl_api.get("/collections/ops/queue", headers=h).json()
    row = next(i for i in q["items"] if i["id"] == item.id)
    assert q["whatsapp_connected"] and row["wa_ready"] is False
    # no wa.me fallback: the card says the template isn't approved yet
    assert "whatsapp" not in row["links"]
    assert row["wa_blocked"] == f"WhatsApp hasn't approved this message's template (wl_school_intro_v{item.template_version}) yet."
    r = cl_api.post(f"/collections/ops/queue/{item.id}/whatsapp", headers=h)
    assert r.status_code == 409 and "approved" in r.json()["detail"] and "Open WhatsApp" not in r.json()["detail"]

    cl_db.add(WaTemplate(segment="school", key="INTRO", version=item.template_version, variant="",
                         meta_name=f"wl_school_intro_v{item.template_version}", status="APPROVED"))
    cl_db.flush()
    row = next(i for i in cl_api.get("/collections/ops/queue", headers=h).json()["items"] if i["id"] == item.id)
    assert row["wa_ready"] and row["wa_blocked"] is None
    r = cl_api.post(f"/collections/ops/queue/{item.id}/whatsapp", headers=h)
    assert r.status_code == 200, r.text
    method, path, payload = fake.calls[-1]
    assert payload["to"] == "2348031234567" and payload["template"]["name"] == f"wl_school_intro_v{item.template_version}"
    params = {p["parameter_name"]: p["text"] for p in payload["template"]["components"][0]["parameters"]}
    assert params["client_name"] == client.business_name and params["debtor_first_name"] == "Adaeze"
    cl_db.refresh(item)
    assert item.status == "Sent" and item.channel == "WhatsApp"
    wa = cl_db.execute(select(WaMessage).where(WaMessage.outreach_item_id == item.id)).scalar_one()
    assert wa.wamid == "wamid.TEST1" and wa.status == "sent"
    # can't send twice
    assert cl_api.post(f"/collections/ops/queue/{item.id}/whatsapp", headers=h).status_code == 409
    out = cl_api.get("/collections/ops/outbox?channel=WhatsApp", headers=h).json()
    assert out[0]["status"] == "Sent" and out[0]["to"] == "Adaeze Okafor"


def test_webhook_verify_signature_inbound_stop_and_statuses(cl_api, cl_db, monkeypatch):
    _connect(cl_db, monkeypatch)
    token = whatsapp.stored(cl_db)["verify_token"]
    r = cl_api.get(f"/collections/whatsapp/webhook?hub.mode=subscribe&hub.verify_token={token}&hub.challenge=12345")
    assert r.status_code == 200 and r.text == "12345"
    assert cl_api.get("/collections/whatsapp/webhook?hub.mode=subscribe&hub.verify_token=nope&hub.challenge=1").status_code == 403

    client, _ = make_client(cl_db)
    account = make_account(cl_db, client, phone=PHONE, status="Unresponsive")
    wa = WaMessage(to_phone=PHONE, to_index=whatsapp.phone_index(PHONE), account_id=account.id, client_id=client.id,
                   kind="template", body="hello", status="sent", wamid="wamid.OUT1")
    cl_db.add(wa)
    cl_db.flush()

    raw, headers = _signed(_incoming("2348031234567", "Can I pay on Friday?", "wamid.IN1"))
    assert cl_api.post("/collections/whatsapp/webhook", content=raw, headers={**headers, "X-Hub-Signature-256": "sha256=bad"}).status_code == 403
    r = cl_api.post("/collections/whatsapp/webhook", content=raw, headers=headers)
    assert r.status_code == 200 and r.json()["messages"] == 1
    msg = cl_db.execute(select(InboundMessage).where(InboundMessage.message_id == "wamid.IN1")).scalar_one()
    assert msg.party_type == "account" and msg.party_id == account.id and msg.channel == "WhatsApp"
    cl_db.refresh(account)
    assert account.status == "Active"
    assert cl_api.post("/collections/whatsapp/webhook", content=raw, headers=headers).json()["messages"] == 0  # duplicate

    def status(s, **extra):
        return {"entry": [{"changes": [{"value": {"statuses": [{"id": "wamid.OUT1", "status": s, **extra}]}}]}]}
    for s in ("delivered", "read", "delivered"):  # out-of-order delivered must not downgrade read
        raw2, h2 = _signed(status(s))
        cl_api.post("/collections/whatsapp/webhook", content=raw2, headers=h2)
    cl_db.refresh(wa)
    assert wa.status == "read"

    raw3, h3 = _signed(_incoming("2348031234567", "STOP", "wamid.IN2"))
    cl_api.post("/collections/whatsapp/webhook", content=raw3, headers=h3)
    cl_db.refresh(account)
    assert account.opted_out_at is not None


def test_inbox_whatsapp_reply_only_inside_24_hours(cl_api, cl_db, monkeypatch):
    fake = _connect(cl_db, monkeypatch)
    _, h = make_ops(cl_db, role="Ops")
    client, _ = make_client(cl_db)
    account = make_account(cl_db, client, phone=PHONE)
    old = int((utcnow() - timedelta(hours=30)).timestamp())
    whatsapp.handle_webhook(cl_db, _incoming("2348031234567", "Hello?", "wamid.OLD", ts=old))
    cl_db.flush()
    t = cl_api.get(f"/collections/ops/inbox/thread?type=account&id={account.id}", headers=h).json()
    assert t["reply"]["whatsapp_number"] and t["reply"]["whatsapp_until"] is None
    r = cl_api.post("/collections/ops/inbox/reply", headers=h,
                    json={"type": "account", "id": account.id, "channel": "WhatsApp", "body": "Hi"})
    assert r.status_code == 409 and "24 hours" in r.json()["detail"]

    whatsapp.handle_webhook(cl_db, _incoming("2348031234567", "Can I pay half?", "wamid.NEW"))
    cl_db.flush()
    t = cl_api.get(f"/collections/ops/inbox/thread?type=account&id={account.id}", headers=h).json()
    assert t["reply"]["whatsapp_until"] is not None
    bad = cl_api.post("/collections/ops/inbox/reply", headers=h,
                      json={"type": "account", "id": account.id, "channel": "WhatsApp", "body": "We will call the police"})
    assert bad.status_code == 422
    r = cl_api.post("/collections/ops/inbox/reply", headers=h,
                    json={"type": "account", "id": account.id, "channel": "WhatsApp", "body": "Yes, half now is fine."})
    assert r.status_code == 200, r.text
    assert fake.calls[-1][2]["type"] == "text" and fake.calls[-1][2]["text"]["body"] == "Yes, half now is fine."
    t = cl_api.get(f"/collections/ops/inbox/thread?type=account&id={account.id}", headers=h).json()
    assert t["messages"][-1]["channel"] == "WhatsApp" and t["messages"][-1]["direction"] == "out"
    # replies are not outreach
    assert not cl_db.execute(select(OutreachItem).where(OutreachItem.account_id == account.id)).first()


def test_build_queue_stores_template_values(cl_db):
    client, _ = make_client(cl_db)
    make_account(cl_db, client, phone=PHONE)
    outreach.build_queue(cl_db)
    item = cl_db.execute(select(OutreachItem).where(OutreachItem.client_id == client.id)).scalars().first()
    if item is not None:  # the account may need a day before its first message, depending on rules
        values = json.loads(item.render_values)
        assert values["client_name"] == client.business_name and "link" in values


def test_first_save_then_number_check_in_one_session(cl_db, monkeypatch):
    monkeypatch.setattr(whatsapp, "_call", FakeGraph())
    whatsapp.save_settings(cl_db, {"phone_number_id": "1", "access_token": "t"}, "admin")
    whatsapp.refresh_number(cl_db)  # saves again before any flush by the caller
    from app.collections import mailbox
    mailbox.save_settings(cl_db, {"password": "pw"}, "admin")
    mailbox._set_state(cl_db, last_check_at="x")
    cl_db.flush()
    assert whatsapp.stored(cl_db)["display_number"] == "+1 555-058-4319"


class _GraphResponse:
    def __init__(self, body: dict):
        self.raw = json.dumps(body).encode()

    def read(self):
        return self.raw

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_save_channel_with_token_and_app_secret_checks_the_number_with_meta(cl_api, cl_db, monkeypatch):
    """The real request path (urllib, not a faked _call): a token pasted with
    a line break and stray spaces is cleaned, sent as a Bearer header to the
    v23.0 Graph API, and the number's details come back. Both secrets are
    stored encrypted and never returned."""
    import urllib.request

    seen = []

    def fake_urlopen(req, timeout=None):
        seen.append(req)
        return _GraphResponse({"display_phone_number": "+1 555-058-4319", "verified_name": "Test Number",
                               "quality_rating": "GREEN", "id": "1335405489665397"})

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    _, admin_h = make_ops(cl_db, role="Admin")
    r = cl_api.put("/collections/ops/channels/whatsapp", headers=admin_h, json={
        "phone_number_id": " 1335405489665397 ", "waba_id": "2151893508741594",
        "access_token": "  EAAGtoken\n123\u200b ", "app_secret": " 0123abcdef\n"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["check_error"] is None and out["connected"] and out["has_token"] and out["has_app_secret"]
    assert out["display_number"] == "+1 555-058-4319" and out["verified_name"] == "Test Number"
    req = seen[-1]
    assert req.full_url.startswith("https://graph.facebook.com/v23.0/1335405489665397?fields=display_phone_number")
    assert req.get_header("Authorization") == "Bearer EAAGtoken123"
    cfg = whatsapp.config(cl_db)
    assert cfg["access_token"] == "EAAGtoken123" and cfg["app_secret"] == "0123abcdef"
    assert "EAAGtoken123" not in r.text and "0123abcdef" not in r.text
    raw = cl_db.execute(text("SELECT settings FROM cl_channel WHERE key = 'whatsapp'")).scalar_one()
    assert "EAAGtoken123" not in raw and "0123abcdef" not in raw


def test_save_channel_when_meta_times_out_still_saves_and_reports_it(cl_api, cl_db, monkeypatch):
    import urllib.request

    def timeout(req, timeout=None):
        raise TimeoutError("The read operation timed out")  # not a URLError: used to escape as a 500

    monkeypatch.setattr(urllib.request, "urlopen", timeout)
    _, admin_h = make_ops(cl_db, role="Admin")
    r = cl_api.put("/collections/ops/channels/whatsapp", headers=admin_h, json={
        "phone_number_id": "1335405489665397", "access_token": "EAAGtoken", "app_secret": "s3cret"})
    assert r.status_code == 200, r.text
    assert "Couldn't reach WhatsApp" in r.json()["check_error"]
    assert whatsapp.config(cl_db)["access_token"] == "EAAGtoken"


def test_save_channel_refuses_a_shortened_token_or_bad_id_without_saving(cl_api, cl_db, monkeypatch):
    monkeypatch.setattr(whatsapp, "_call", FakeGraph())
    _, admin_h = make_ops(cl_db, role="Admin")
    r = cl_api.put("/collections/ops/channels/whatsapp", headers=admin_h, json={
        "phone_number_id": "1335405489665397", "access_token": "EAAGto…", "app_secret": "s3cret"})
    assert r.status_code == 422 and "access token" in r.json()["detail"]
    r = cl_api.put("/collections/ops/channels/whatsapp", headers=admin_h, json={
        "phone_number_id": "1335\uff1405489665397", "access_token": "EAAGtoken"})
    assert r.status_code == 422 and "phone number ID" in r.json()["detail"]
    assert whatsapp.stored(cl_db) == {}


def test_unhandled_collections_errors_are_json_with_cors(cl_api, cl_db, monkeypatch):
    """The console must see the real error, not "We couldn't reach Waterline"
    (a 500 without CORS headers is hidden from the page by the browser)."""
    from app.config import get_settings

    def boom(db):
        raise RuntimeError("could not decrypt collections field")

    monkeypatch.setattr(whatsapp, "connected", boom)
    _, admin_h = make_ops(cl_db, role="Admin")
    origin = get_settings().cors_origins[0]
    r = cl_api.put("/collections/ops/channels/whatsapp", headers={**admin_h, "Origin": origin}, json={})
    assert r.status_code == 500
    assert r.headers["access-control-allow-origin"] == origin
    detail = r.json()["detail"]
    assert "RuntimeError: could not decrypt collections field" in detail and "Reference" in detail

    # Public pages (debtors, prospects) get a plain message: no internals.
    from app.collections import segments

    def boom_view(db, seg):
        raise RuntimeError("internal detail")

    monkeypatch.setattr(segments, "public_view", boom_view)
    r = cl_api.get("/collections/public/config", headers={"Origin": origin})
    assert r.status_code == 500 and r.headers["access-control-allow-origin"] == origin
    assert "internal detail" not in r.text and "Reference" in r.json()["detail"]


# ---------------------------------------------------------------- Refresh status imports and reconciles


class MetaTemplates(FakeGraph):
    """Meta's message_templates listing as full dicts (language, category),
    optionally split over pages linked by paging.next."""

    def __init__(self, pages: list[list[dict]], fail_sends_with: int | None = None):
        super().__init__()
        self.pages, self.fail_sends_with = pages, fail_sends_with

    def __call__(self, cfg, method, path, payload=None):
        if "/message_templates" in path and method == "GET":
            self.calls.append((method, path, payload))
            i = int(path.split("after=p")[1].split("&")[0]) if "after=p" in path else 0
            res = {"data": self.pages[i]}
            if i + 1 < len(self.pages):
                res["paging"] = {"cursors": {"after": f"p{i + 1}"}, "next": (
                    f"https://graph.facebook.com/v23.0/{cfg['waba_id']}/message_templates"
                    f"?fields=name,status&limit=250&after=p{i + 1}")}
            return res
        if path.endswith("/messages") and self.fail_sends_with:
            self.calls.append((method, path, payload))
            raise whatsapp.WhatsAppError(whatsapp._friendly(self.fail_sends_with, "(#131042) Business eligibility payment issue"),
                                         self.fail_sends_with)
        return super().__call__(cfg, method, path, payload)


def _meta(name, status="APPROVED", language="en", id="m-" + "x", category="UTILITY"):
    return {"name": name, "status": status, "language": language, "id": id, "category": category}


def _use(monkeypatch, fake):
    monkeypatch.setattr(whatsapp, "_call", fake)
    return fake


def test_refresh_imports_an_approved_v2_template_made_in_whatsapp_manager(cl_api, cl_db, monkeypatch):
    _connect(cl_db, monkeypatch)
    _use(monkeypatch, MetaTemplates([[_meta("wl_school_intro_v2", language="en_US", id="m1"),
                                      _meta("hello_world", language="en_US", id="m0")]]))
    _, admin_h = make_ops(cl_db, role="Admin")
    assert whatsapp.approved_template(cl_db, "school", "INTRO", 2, "") is None
    r = cl_api.post("/collections/ops/channels/whatsapp/templates/sync", headers=admin_h)
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["imported"] == 1 and out["updated"] == 0 and out["missing"] == 0
    row = next(t for t in out["templates"] if t["name"] == "wl_school_intro_v2")
    assert row["status"] == "APPROVED" and row["language"] == "en_US"
    tpl = whatsapp.approved_template(cl_db, "school", "INTRO", 2, "")
    assert tpl is not None and tpl.meta_id == "m1" and tpl.language == "en_US"
    # templates we don't use (hello_world) are not imported
    names = {t.meta_name for t in cl_db.execute(select(WaTemplate)).scalars()}
    assert names == {"wl_school_intro_v2"}
    # a second refresh changes nothing
    again = cl_api.post("/collections/ops/channels/whatsapp/templates/sync", headers=admin_h).json()
    assert (again["imported"], again["updated"], again["missing"]) == (0, 0, 0)
    dumped = json.dumps(out) + json.dumps(cl_api.get("/collections/ops/channels", headers=admin_h).json())
    assert "EAAG-secret-token" not in dumped and "appsecret123" not in dumped


def test_refresh_marks_templates_gone_from_meta_and_submit_resubmits_them(cl_api, cl_db, monkeypatch):
    _connect(cl_db, monkeypatch)
    cl_db.add(WaTemplate(segment="school", key="INTRO", version=1, variant="", meta_name="wl_school_intro_v1",
                         status="PENDING"))
    cl_db.add(WaTemplate(segment="school", key="REMINDER", version=2, variant="", meta_name="wl_school_reminder_v2",
                         status="PENDING"))
    cl_db.add(WaTemplate(segment="school", key="PLAN_OFFER", version=2, variant="", meta_name="wl_school_plan_offer_v2",
                         status="ERROR", reason="Meta said no"))
    cl_db.flush()
    fake = _use(monkeypatch, MetaTemplates([[]]))
    _, admin_h = make_ops(cl_db, role="Admin")
    out = cl_api.post("/collections/ops/channels/whatsapp/templates/sync", headers=admin_h).json()
    assert out["missing"] == 2
    rows = {t.meta_name: t for t in cl_db.execute(select(WaTemplate)).scalars()}
    assert rows["wl_school_intro_v1"].status == rows["wl_school_reminder_v2"].status == "NOT_ON_META"
    assert rows["wl_school_reminder_v2"].reason == "Not found on WhatsApp (deleted or never created)"
    assert rows["wl_school_plan_offer_v2"].status == "ERROR"  # a failed submission keeps its own reason
    # marked only once
    assert cl_api.post("/collections/ops/channels/whatsapp/templates/sync", headers=admin_h).json()["missing"] == 0

    r = cl_api.post("/collections/ops/channels/whatsapp/templates/submit", headers=admin_h)
    assert r.status_code == 200, r.text
    posted = {c[2]["name"] for c in fake.calls if c[0] == "POST" and "message_templates" in c[1]}
    assert "wl_school_reminder_v2" in posted and "wl_school_intro_v1" not in posted
    cl_db.refresh(rows["wl_school_reminder_v2"])
    assert rows["wl_school_reminder_v2"].status == "PENDING" and rows["wl_school_reminder_v2"].language == "en"


def test_language_pick_and_sends_use_the_template_language(cl_db, monkeypatch):
    pick = whatsapp._pick
    assert pick([_meta("a", "PENDING", "en"), _meta("a", "APPROVED", "en_US")])["language"] == "en_US"
    assert pick([_meta("a", "APPROVED", "en_US"), _meta("a", "APPROVED", "en_GB"), _meta("a", "APPROVED", "en")])["language"] == "en"
    assert pick([_meta("a", "APPROVED", "fr"), _meta("a", "APPROVED", "en_GB")])["language"] == "en_GB"
    assert pick([_meta("a", "APPROVED", "fr"), _meta("a", "APPROVED", "pt_BR")])["language"] == "fr"

    fake = _connect(cl_db, monkeypatch)
    _use(monkeypatch, MetaTemplates([[_meta("wl_school_intro_v2", "PENDING", "en", id="m-en"),
                                      _meta("wl_school_intro_v2", "APPROVED", "en_US", id="m-us")]]))
    whatsapp.sync_templates(cl_db)
    tpl = whatsapp.approved_template(cl_db, "school", "INTRO", 2, "")
    assert tpl.language == "en_US" and tpl.meta_id == "m-us"
    values = {"debtor_first_name": "Adaeze", "client_name": "Greenfield", "description": "Fees", "balance": "₦1",
              "link": "https://x"}
    _use(monkeypatch, fake)
    whatsapp.send_template(cl_db, PHONE, tpl, values, body="hi")
    assert fake.calls[-1][2]["template"]["language"]["code"] == "en_US"
    tpl.language = None  # rows from before per-template language: the channel default
    whatsapp.send_template(cl_db, PHONE, tpl, values, body="hi")
    assert fake.calls[-1][2]["template"]["language"]["code"] == "en"


def test_refresh_reads_every_page_of_templates(cl_db, monkeypatch):
    _connect(cl_db, monkeypatch)
    fake = _use(monkeypatch, MetaTemplates([[_meta("wl_school_intro_v2", id="a")],
                                            [_meta("wl_estate_intro_v2", id="b")]]))
    out = whatsapp.sync_templates(cl_db)
    gets = [c[1] for c in fake.calls if c[0] == "GET"]
    assert len(gets) == 2 and gets[1].startswith("/2151893508741594/message_templates?") and "after=p1" in gets[1]
    assert "fields=name,status,rejected_reason,id,language,category" in gets[0]
    assert out["imported"] == 2
    assert whatsapp.approved_template(cl_db, "estate", "INTRO", 2, "").meta_id == "b"


def test_billing_error_131042_is_explained_and_shown_until_a_send_works(cl_api, cl_db, monkeypatch):
    _connect(cl_db, monkeypatch)
    _use(monkeypatch, MetaTemplates([[]], fail_sends_with=131042))
    _approve(cl_db, "estate")
    _, admin_h = make_ops(cl_db, role="Admin")
    r = cl_api.post("/collections/ops/channels/whatsapp/test", headers=admin_h, json={"to": "08031234567"})
    assert r.status_code == 502 and "payment method" in r.json()["detail"] and "Nothing was sent" in r.json()["detail"]
    assert r.json()["detail"].startswith("Test failed using wl_estate_intro_v2: ")
    wa = cl_db.execute(select(WaMessage).order_by(WaMessage.created_at.desc())).scalars().first()
    assert wa.status == "failed" and "Billing & payments" in wa.error
    out = cl_api.get("/collections/ops/outbox?channel=WhatsApp", headers=admin_h).json()
    assert "payment method" in json.dumps(out)
    ch = cl_api.get("/collections/ops/channels", headers=admin_h).json()["whatsapp"]
    blocked_at = ch["billing_blocked_at"]
    assert blocked_at
    state = json.loads(cl_db.execute(text("SELECT state FROM cl_channel WHERE key = 'whatsapp'")).scalar_one())
    assert state["billing_error_code"] == 131042
    # a later successful send clears it
    _use(monkeypatch, FakeGraph())
    assert cl_api.post("/collections/ops/channels/whatsapp/test", headers=admin_h, json={"to": "08031234567"}).status_code == 200
    assert cl_api.get("/collections/ops/channels", headers=admin_h).json()["whatsapp"]["billing_blocked_at"] is None


def test_number_mode_test_live_or_unknown(cl_api, cl_db, monkeypatch):
    mode = whatsapp.number_mode
    assert mode({"display_number": "+1 555-058-4319", "phone_number_id": "1405717812630116"}) == "test"
    assert mode({"display_number": None, "phone_number_id": "1335405489665397"}) == "test"
    assert mode({"display_number": "+234 911 310 4482", "phone_number_id": "1405717812630116"}) == "live"
    assert mode({"display_number": None, "phone_number_id": "1405717812630116"}) == "unknown"
    assert mode({}) == "unknown"
    _connect(cl_db, monkeypatch)
    _, admin_h = make_ops(cl_db, role="Admin")
    assert cl_api.get("/collections/ops/channels", headers=admin_h).json()["whatsapp"]["number_mode"] == "test"


# ---------------------------------------------------------------- Send a test uses an approved template


def _test_send(cl_api, admin_h):
    return cl_api.post("/collections/ops/channels/whatsapp/test", headers=admin_h, json={"to": "08031234567"})


def test_send_a_test_prefers_the_estate_intro_with_test_values(cl_api, cl_db, monkeypatch):
    fake = _connect(cl_db, monkeypatch)
    _, admin_h = make_ops(cl_db, role="Admin")
    _approve(cl_db, "school")
    _approve(cl_db, "estate", "REMINDER")
    _approve(cl_db, "estate", language="en_GB")
    _approve(cl_db, "prospect_estate", "intro", version=1)
    r = _test_send(cl_api, admin_h)
    assert r.status_code == 200, r.text
    assert r.json() == {"ok": True, "to": "+2348031234567", "template": "wl_estate_intro_v2"}
    _, path, payload = fake.calls[-1]
    tpl = payload["template"]
    assert tpl["name"] == "wl_estate_intro_v2" and tpl["language"] == {"code": "en_GB"}  # the row's own language
    params = {x["parameter_name"]: x["text"] for x in tpl["components"][0]["parameters"]}
    assert params["debtor_first_name"] == "Test" and params["client_name"] == "Waterline test message"
    assert params["description"] == "Test message, please ignore" and params["link"] == "https://waterline.ng"
    msg = cl_db.execute(select(WaMessage).order_by(WaMessage.created_at.desc())).scalars().first()
    assert msg.template_name == "wl_estate_intro_v2" and msg.body.startswith("Test: ") and "Waterline test message" in msg.body
    assert not any("hello_world" in json.dumps(c) for c in fake.calls)


def test_send_a_test_falls_back_to_school_then_any_approved_debtor_template(cl_api, cl_db, monkeypatch):
    fake = _connect(cl_db, monkeypatch)
    _, admin_h = make_ops(cl_db, role="Admin")
    _approve(cl_db, "school", "REMINDER", variant="nd")  # variants aren't used for a test
    _approve(cl_db, "school", "PLAN_OFFER")
    assert _test_send(cl_api, admin_h).json()["template"] == "wl_school_plan_offer_v2"
    _approve(cl_db, "school")
    assert _test_send(cl_api, admin_h).json()["template"] == "wl_school_intro_v2"
    assert fake.calls[-1][2]["template"]["name"] == "wl_school_intro_v2"


def test_send_a_test_without_an_approved_template_calls_nothing(cl_api, cl_db, monkeypatch):
    fake = _connect(cl_db, monkeypatch)
    _, admin_h = make_ops(cl_db, role="Admin")
    # only internal, prospect and pending rows: none of them may be used for a test
    cl_db.add(WaTemplate(segment="internal", key="leads_digest", version=1, variant="", status="APPROVED",
                         meta_name="wl_internal_leads_digest_v1"))
    cl_db.add(WaTemplate(segment="prospect_school", key="intro", version=1, variant="", status="APPROVED",
                         meta_name="wl_prospect_school_intro_v1"))
    cl_db.add(WaTemplate(segment="estate", key="INTRO", version=2, variant="", status="PENDING",
                         meta_name="wl_estate_intro_v2"))
    cl_db.flush()
    n = len(fake.calls)
    r = _test_send(cl_api, admin_h)
    assert r.status_code == 502 and r.json()["detail"] == whatsapp.NO_TEST_TEMPLATE
    assert "Submit templates" in r.json()["detail"] and "Refresh status" in r.json()["detail"]
    assert len(fake.calls) == n
    assert cl_db.execute(select(WaMessage)).first() is None


def test_send_a_test_failure_names_the_template(cl_api, cl_db, monkeypatch):
    _connect(cl_db, monkeypatch)
    _approve(cl_db, "estate")
    _, admin_h = make_ops(cl_db, role="Admin")

    def refuse(cfg, method, path, payload=None):
        raise whatsapp.WhatsAppError(whatsapp._friendly(132001, "(#132001) Template name does not exist"), 132001)

    monkeypatch.setattr(whatsapp, "_call", refuse)
    r = _test_send(cl_api, admin_h)
    detail = r.json()["detail"]
    assert r.status_code == 502 and detail.startswith("Test failed using wl_estate_intro_v2: ")
    assert "Refresh status" in detail
    msg = cl_db.execute(select(WaMessage)).scalar_one()
    assert msg.status == "failed" and msg.template_name == "wl_estate_intro_v2"
    assert cl_api.get("/collections/ops/channels", headers=admin_h).json()["whatsapp"]["billing_blocked_at"] is None


# ---------------------------------------------------------------- template payloads


CFG = {"language": "en"}


def _named(component):
    return [(e["param_name"], e["example"]) for e in component["example"]["body_text_named_params"]]


def test_every_wanted_template_payload_has_one_example_per_variable(cl_db):
    import re

    specs = whatsapp._wanted_specs(cl_db)
    names = {whatsapp._meta_name(s["segment"], s["key"], s["version"], s["variant"]) for s in specs}
    assert {"wl_internal_leads_digest_v1", "wl_estate_intro_v2", "wl_school_reminder_v2_nd"} <= names
    assert {f"wl_prospect_{s}_{k}_v1" for s in ("school", "estate") for k in ("intro", "follow_up", "pack")} <= names
    for spec in specs:
        name = whatsapp._meta_name(spec["segment"], spec["key"], spec["version"], spec["variant"])
        payload = whatsapp.build_template_payload(CFG, spec, name, whatsapp._category(spec), header_handle="4::H")
        assert payload["parameter_format"] == "NAMED" and payload["name"] == name
        for c in payload["components"]:
            if c["type"] != "BODY":
                continue
            found = re.findall(r"{{(\w+)}}", c["text"])
            assert found, name
            assert len(found) == len(set(found)), f"{name} repeats a variable"
            named = _named(c)
            assert [p for p, _ in named] == list(dict.fromkeys(found)), name
            assert all(v.strip() for _, v in named), name
        assert sum(c["type"] == "BODY" for c in payload["components"]) == 1


def test_pack_payloads_have_a_document_header_and_body_examples(cl_db):
    packs = [s for s in whatsapp._wanted_specs(cl_db) if s["key"] == "pack"]
    assert {s["segment"] for s in packs} == {"prospect_school", "prospect_estate"}
    for spec in packs:
        name = whatsapp._meta_name(spec["segment"], spec["key"], spec["version"], spec["variant"])
        payload = whatsapp.build_template_payload(CFG, spec, name, "MARKETING", header_handle="4::HANDLE")
        header, body = payload["components"]
        assert header == {"type": "HEADER", "format": "DOCUMENT", "example": {"header_handle": ["4::HANDLE"]}}
        assert body["type"] == "BODY" and body["text"].count("{{org_name}}") == 1
        assert _named(body) == [("recipient", "Head of School"), ("sender_first", "Tosin"),
                                ("org_name", "Greenfield Academy")]
        assert whatsapp.payload_shape(payload) == ("Sent: HEADER (DOCUMENT) with sample; "
                                                   "BODY with examples for recipient, sender_first, org_name.")
        with pytest.raises(whatsapp.WhatsAppError):  # no sample uploaded, no payload
            whatsapp.build_template_payload(CFG, spec, name, "MARKETING")


def test_payload_builder_refuses_a_repeated_variable_and_fills_missing_examples():
    spec = {"body": "Dear {{ recipient }}, a guide for {{org_name}} from {{org_name}}.", "examples": {}}
    with pytest.raises(whatsapp.WhatsAppError, match="org_name"):
        whatsapp.build_template_payload(CFG, spec, "x", "MARKETING")
    spec = {"body": "Dear {{ recipient }}, about {{balance}} and {{brand_new}}.", "examples": {"recipient": " "}}
    body = whatsapp.build_template_payload(CFG, spec, "x", "UTILITY")["components"][0]
    assert body["text"] == "Dear {{recipient}}, about {{balance}} and {{brand_new}}."
    assert _named(body) == [("recipient", "Example"), ("balance", whatsapp.EXAMPLES["balance"]), ("brand_new", "Example")]
    assert "example" not in whatsapp.build_template_payload(CFG, {"body": "No variables."}, "x", "UTILITY")["components"][0]


# ---------------------------------------------------------------- resubmission touches only what isn't on Meta


LIVE_APPROVED = [f"wl_{s}_{k}_v2" for s in ("estate", "school")
                 for k in ("intro", "reminder", "reminder_v2_nd", "plan_offer", "instalment_due", "dispute_resolved")]


def _seed_live_state(db):
    """Production on 2 Dec 2026: 12 approved, 5 in review, both packs ERROR."""
    rows = {}
    for spec in whatsapp._wanted_specs(db):
        name = whatsapp._meta_name(spec["segment"], spec["key"], spec["version"], spec["variant"])
        if spec["segment"] in ("school", "estate"):
            status = "APPROVED"
        elif spec["key"] == "pack":
            status = "ERROR"
        else:
            status = "PENDING"
        row = WaTemplate(segment=spec["segment"], key=spec["key"], version=spec["version"], variant=spec["variant"],
                         meta_name=name, status=status, meta_id=f"id-{name}" if status != "ERROR" else None,
                         language="en", reason="component of type BODY is missing expected field(s) (example)"
                         if status == "ERROR" else None)
        db.add(row)
        rows[name] = row
    db.flush()
    return rows


class PackGraph(FakeGraph):
    """Meta with the 17 live templates listed; the pack sample upload works."""

    def __init__(self, listed):
        super().__init__()
        self.listed = listed

    def __call__(self, cfg, method, path, payload=None):
        if "/message_templates" in path and method == "GET":
            self.calls.append((method, path, payload))
            return {"data": [{"name": n, "status": s, "id": f"id-{n}", "language": "en"} for n, s in self.listed.items()]}
        if "/uploads?" in path:
            self.calls.append((method, path, payload))
            return {"id": "upload:S1"}
        return super().__call__(cfg, method, path, payload)


def test_second_press_posts_only_the_two_pack_templates(cl_api, cl_db, monkeypatch):
    _connect(cl_db, monkeypatch)
    whatsapp.save_settings(cl_db, {"app_id": "1234567890"}, "admin")
    rows = _seed_live_state(cl_db)
    statuses = {n: r.status for n, r in rows.items()}
    assert list(statuses.values()).count("APPROVED") == 12 and list(statuses.values()).count("PENDING") == 5
    assert list(statuses.values()).count("ERROR") == 2
    before = {n: (r.status, r.meta_id, r.language, r.reason) for n, r in rows.items() if r.status == "APPROVED"}
    fake = PackGraph({n: s for n, s in statuses.items() if s != "ERROR"})
    monkeypatch.setattr(whatsapp, "_call", fake)
    monkeypatch.setattr(whatsapp, "_call_bytes", lambda cfg, path, data, headers: {"h": "4::HANDLE"})
    _, admin_h = make_ops(cl_db, role="Admin")
    r = cl_api.post("/collections/ops/channels/whatsapp/templates/submit", headers=admin_h)
    assert r.status_code == 200, r.text
    out = r.json()
    posts = [c[2]["name"] for c in fake.calls if c[0] == "POST" and c[1].endswith("/message_templates")]
    assert sorted(posts) == ["wl_prospect_estate_pack_v1", "wl_prospect_school_pack_v1"]
    assert out["submitted"] == 2 and out["skipped"] == 17 and out["linked"] == 0 and out["errors"] == []
    for name, was in before.items():
        cl_db.refresh(rows[name])
        assert (rows[name].status, rows[name].meta_id, rows[name].language, rows[name].reason) == was
    assert rows["wl_prospect_school_pack_v1"].status == "PENDING" and rows["wl_prospect_school_pack_v1"].reason is None
    # pressing again: nothing is left to send
    n = len(fake.calls)
    out = cl_api.post("/collections/ops/channels/whatsapp/templates/submit", headers=admin_h).json()
    assert len(fake.calls) == n and out["submitted"] == 0 and out["skipped"] == 19


def test_resubmit_posts_only_error_rows_and_explains_meta_rejections(cl_api, cl_db, monkeypatch):
    _connect(cl_db, monkeypatch)
    whatsapp.save_settings(cl_db, {"app_id": "1234567890"}, "admin")
    rows = _seed_live_state(cl_db)
    rows["wl_estate_plan_offer_v2"].status = "REJECTED"
    rows["wl_estate_plan_offer_v2"].reason = "INVALID_FORMAT"
    rows["wl_internal_leads_digest_v1"].status = "NOT_SUBMITTED"
    cl_db.flush()

    class Refusing(PackGraph):
        def __call__(self, cfg, method, path, payload=None):
            if method == "POST" and path.endswith("/message_templates") and "pack" in payload["name"]:
                self.calls.append((method, path, payload))
                raise whatsapp.WhatsAppError("component of type BODY is missing expected field(s) (example)", 100)
            return super().__call__(cfg, method, path, payload)

    fake = Refusing({})
    monkeypatch.setattr(whatsapp, "_call", fake)
    monkeypatch.setattr(whatsapp, "_call_bytes", lambda cfg, path, data, headers: {"h": "4::HANDLE"})
    out = whatsapp.submit_templates(cl_db)
    posts = [c[2]["name"] for c in fake.calls if c[0] == "POST" and c[1].endswith("/message_templates")]
    assert sorted(posts) == ["wl_internal_leads_digest_v1", "wl_prospect_estate_pack_v1", "wl_prospect_school_pack_v1"]
    assert out["submitted"] == 1 and len(out["errors"]) == 2
    reason = rows["wl_prospect_estate_pack_v1"].reason
    assert reason.startswith("component of type BODY is missing expected field(s) (example)")
    assert "Sent: HEADER (DOCUMENT) with sample; BODY with examples for recipient, sender_first, org_name." in reason
    assert "EAAG" not in reason and "4::HANDLE" not in reason and "Tosin" not in reason
    rejected = rows["wl_estate_plan_offer_v2"]
    assert rejected.status == "REJECTED" and "WhatsApp Manager" in rejected.reason and rejected.reason.startswith("INVALID_FORMAT")
    whatsapp.submit_templates(cl_db)  # the hint isn't added twice
    assert rejected.reason.count("WhatsApp Manager") == 1


def test_packs_without_an_app_id_say_where_to_add_it(cl_db, monkeypatch):
    _connect(cl_db, monkeypatch)
    rows = _seed_live_state(cl_db)
    fake = PackGraph({})
    monkeypatch.setattr(whatsapp, "_call", fake)
    out = whatsapp.submit_templates(cl_db)
    assert out["submitted"] == 0 and len(out["errors"]) == 2 and not fake.calls
    reason = rows["wl_prospect_school_pack_v1"].reason
    assert reason == whatsapp.NEEDS_APP_ID and "Channels" in reason and "Submit templates again" in reason
