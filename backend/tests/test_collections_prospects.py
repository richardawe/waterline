"""Waterline's own sales outreach to prospects: drafts, sending rules
(email and WhatsApp from the portal), the list's filters and order, and the
seeded "First 20 Prospects" list."""

import time
from datetime import timedelta

from sqlalchemy import select, update

from app.collections import emailer, prospects, whatsapp
from app.collections.models import EmailMessage, InboundMessage, Prospect, ProspectList, ProspectTouch, WaMessage, WaTemplate
from app.collections.timeutil import utcnow
from tests.collections_factory import make_ops
from tests.conftest import requires_db
from tests.test_collections_whatsapp import FakeGraph, _connect, _incoming, _signed

pytestmark = requires_db


def _prospect(db, **kw) -> Prospect:
    data = {"segment": "school", "org_name": "Test Academy, Yaba", "email": "info@testacademy.example",
            "phone": "+2348031112222", "contact_name": "Mrs Ada Obi", "contact_role": "Head of School"} | kw
    p = Prospect(**data)
    db.add(p)
    db.flush()
    return p


def test_first_20_prospects_are_seeded(cl_db):
    plist = cl_db.execute(select(ProspectList).where(ProspectList.name == "Waterline Collections — First 20 Prospects")).scalar_one()
    rows = cl_db.execute(select(Prospect).where(Prospect.list_id == plist.id)).scalars().all()
    assert len(rows) == 20
    assert sum(p.segment == "school" for p in rows) == 14 and sum(p.segment == "estate" for p in rows) == 5
    assert not any(p.contact_confirmed for p in rows)  # names may be out of date until ops confirm
    corona = next(p for p in rows if p.org_name == "Corona School Lekki")
    assert corona.email == "lks@coronaschools.org" and corona.phone == "+2347072713342" and corona.fit == "High"


def test_greeting_uses_name_only_once_confirmed(cl_db):
    p = _prospect(cl_db)
    assert prospects.greeting(p) == "Dear Head of School"
    p.contact_confirmed = True
    assert prospects.greeting(p) == "Dear Mrs Ada Obi"
    estate = _prospect(cl_db, segment="estate", org_name="Palm Court FM", contact_name=None)
    assert prospects.greeting(estate) == "Dear Facility Manager"


def test_ops_emails_a_prospect_with_footer_and_reply_to(cl_api, cl_db, monkeypatch):
    sent = []
    monkeypatch.setattr(emailer.mailbox, "sending_config", lambda db: {"smtp_host": "smtp.test"})
    monkeypatch.setattr(emailer, "_deliver", lambda cfg, to, subject, body, reply_to=None, **kw: sent.append((to, subject, body, reply_to)))
    _, h = make_ops(cl_db, role="Ops")
    p = _prospect(cl_db)
    d = cl_api.get(f"/collections/ops/prospects/{p.id}", headers=h).json()
    intro = d["drafts"]["intro"]
    assert intro["email"].startswith("Dear Head of School,") and "Test Academy, Yaba" in intro["email"]
    assert "unpaid school fees" in intro["subject"] and "/collections/schools/" in intro["email"]
    r = cl_api.post(f"/collections/ops/prospects/{p.id}/email", json={"subject": intro["subject"], "body": intro["email"],
                                                                      "template_key": "intro"}, headers=h)
    assert r.status_code == 200, r.text
    to, subject, body, reply_to = sent[0]
    assert to == "info@testacademy.example" and reply_to == "collections@waterline.ng"
    assert "3D7 Technologies Limited (RC 6979200)" in body and "no thanks" in body
    cl_db.refresh(p)
    assert p.status == "Contacted" and p.last_contacted_at is not None
    assert cl_db.execute(select(EmailMessage).where(EmailMessage.kind == "prospect", EmailMessage.status == "Sent")).scalars().first()
    # one message a day per organisation, across channels
    r = cl_api.post(f"/collections/ops/prospects/{p.id}/whatsapp", json={"body": "hello", "template_key": "intro"},
                    headers=h)
    assert r.status_code == 409 and "today" in r.json()["detail"]


def test_email_without_smtp_is_not_recorded_as_sent(cl_api, cl_db):
    _, h = make_ops(cl_db, role="Ops")
    p = _prospect(cl_db)
    r = cl_api.post(f"/collections/ops/prospects/{p.id}/email", json={"subject": "Hi", "body": "Hello"}, headers=h)
    assert r.status_code == 409 and "SMTP" in r.json()["detail"]
    cl_db.refresh(p)
    assert p.status == "New"
    touch = cl_db.execute(select(ProspectTouch).where(ProspectTouch.prospect_id == p.id)).scalar_one()
    assert touch.status == "Failed"


def _approve(db, segment: str, key: str) -> None:
    db.add(WaTemplate(segment=f"prospect_{segment}", key=key, version=1, variant="",
                      meta_name=f"wl_prospect_{segment}_{key}_v1", status="APPROVED"))
    db.flush()


def test_prospect_templates_are_marketing_and_submitted_with_the_rest(cl_api, cl_db, monkeypatch):
    fake = _connect(cl_db, monkeypatch)
    FakeGraph.names = []
    _, admin_h = make_ops(cl_db, role="Admin")
    r = cl_api.post("/collections/ops/channels/whatsapp/templates/submit", headers=admin_h)
    assert r.status_code == 200, r.text
    posts = {c[2]["name"]: c[2] for c in fake.calls if c[0] == "POST" and "message_templates" in c[1]}
    wanted = {f"wl_prospect_{s}_{k}_v1" for s in ("school", "estate") for k in ("intro", "follow_up")}
    assert wanted <= set(posts)
    for name in wanted:
        post = posts[name]
        text = post["components"][0]["text"]
        assert post["category"] == "MARKETING" and post["parameter_format"] == "NAMED"
        assert text.startswith("Dear {{recipient}}") and not text.endswith("}}")
        assert "RC 6979200" in text and "no thanks" in text  # the footer is part of the approved wording
        assert {e["param_name"] for e in post["components"][0]["example"]["body_text_named_params"]} <= \
            {"recipient", "sender_first", "org_name"}
    assert "/collections/estates/" in posts["wl_prospect_estate_intro_v1"]["components"][0]["text"]
    rows = {t["name"]: t for t in r.json()["templates"]}
    assert rows["wl_prospect_school_intro_v1"]["status"] == "PENDING"
    FakeGraph.names = ["wl_prospect_school_intro_v1"]
    rows = {t["name"]: t for t in cl_api.post("/collections/ops/channels/whatsapp/templates/sync",
                                              headers=admin_h).json()["templates"]}
    assert rows["wl_prospect_school_intro_v1"]["status"] == "APPROVED"
    # this fake Meta lists only the intro, so Refresh marks the follow-up as gone from WhatsApp
    assert rows["wl_prospect_school_follow_up_v1"]["status"] == "NOT_ON_META"
    FakeGraph.names = []


def test_first_whatsapp_needs_an_approved_template(cl_api, cl_db, monkeypatch):
    _, h = make_ops(cl_db, role="Ops")
    p = _prospect(cl_db, email=None)
    r = cl_api.post(f"/collections/ops/prospects/{p.id}/whatsapp", json={"body": "Hi", "template_key": "intro"}, headers=h)
    assert r.status_code == 409 and "isn't connected" in r.json()["detail"]
    fake = _connect(cl_db, monkeypatch)
    d = cl_api.get(f"/collections/ops/prospects/{p.id}", headers=h).json()
    assert d["whatsapp"]["connected"] and d["whatsapp"]["window_until"] is None
    assert d["whatsapp"]["templates"] == {"intro": "NOT_SUBMITTED", "follow_up": "NOT_SUBMITTED"}
    r = cl_api.post(f"/collections/ops/prospects/{p.id}/whatsapp", json={"body": "Hi", "template_key": "intro"}, headers=h)
    assert r.status_code == 409 and "hasn't approved" in r.json()["detail"]
    assert "wl_prospect_school_intro_v1" in r.json()["detail"]
    # typed text is never allowed outside the 24-hour window, even with templates approved
    _approve(cl_db, "school", "intro")
    r = cl_api.post(f"/collections/ops/prospects/{p.id}/whatsapp", json={"body": "Hi", "template_key": "custom"}, headers=h)
    assert r.status_code == 409 and "24 hours" in r.json()["detail"]
    assert not [c for c in fake.calls if c[1].endswith("/messages")]
    assert cl_db.execute(select(ProspectTouch).where(ProspectTouch.prospect_id == p.id)).first() is None
    cl_db.refresh(p)
    assert p.status == "New"


def test_send_on_whatsapp_sends_the_template_and_tracks_its_status(cl_api, cl_db, monkeypatch):
    fake = _connect(cl_db, monkeypatch)
    _approve(cl_db, "school", "intro")
    _, h = make_ops(cl_db, role="Ops")
    p = _prospect(cl_db, email=None)
    r = cl_api.post(f"/collections/ops/prospects/{p.id}/whatsapp",
                    json={"body": "edits are ignored for a template", "template_key": "intro"}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "Contacted"
    method, path, payload = fake.calls[-1]
    assert path == "/1335405489665397/messages" and payload["to"] == "2348031112222"
    assert payload["template"]["name"] == "wl_prospect_school_intro_v1"
    params = {x["parameter_name"]: x["text"] for x in payload["template"]["components"][0]["parameters"]}
    assert params == {"recipient": "Head of School", "sender_first": "Olu", "org_name": "Test Academy, Yaba"}
    msg = cl_db.execute(select(WaMessage).where(WaMessage.prospect_id == p.id)).scalar_one()
    touch = cl_db.execute(select(ProspectTouch).where(ProspectTouch.prospect_id == p.id)).scalar_one()
    assert touch.channel == "WhatsApp" and touch.status == "Sent" and touch.template_key == "intro"
    assert touch.wa_message_id == msg.id and msg.sent_by is not None
    assert touch.body.startswith("Dear Head of School, I'm Olu from Waterline Collections") and "RC 6979200" in touch.body
    assert "edits are ignored" not in touch.body
    # Meta's delivery status shows on the prospect's History
    raw, headers = _signed({"entry": [{"changes": [{"value": {"statuses": [{"id": msg.wamid, "status": "delivered"}]}}]}]})
    assert cl_api.post("/collections/whatsapp/webhook", content=raw, headers=headers).status_code == 200
    d = cl_api.get(f"/collections/ops/prospects/{p.id}", headers=h).json()
    assert d["touches"][0]["wa_status"] == "delivered"
    assert d["blocked"]["WhatsApp"].startswith("Already messaged today")
    # the same send rules as email: one a day
    r = cl_api.post(f"/collections/ops/prospects/{p.id}/whatsapp", json={"body": "x", "template_key": "intro"}, headers=h)
    assert r.status_code == 409 and "today" in r.json()["detail"]


def test_whatsapp_failure_is_kept_in_history(cl_api, cl_db, monkeypatch):
    _connect(cl_db, monkeypatch)
    _approve(cl_db, "estate", "follow_up")

    def boom(cfg, method, path, payload=None):
        raise whatsapp.WhatsAppError("This number isn't on the test number's allowed list.", 131030)

    monkeypatch.setattr(whatsapp, "_call", boom)
    _, h = make_ops(cl_db, role="Ops")
    p = _prospect(cl_db, segment="estate", org_name="Palm Court FM", email=None)
    r = cl_api.post(f"/collections/ops/prospects/{p.id}/whatsapp", json={"body": "x", "template_key": "follow_up"}, headers=h)
    assert r.status_code == 409 and "allowed list" in r.json()["detail"]
    touch = cl_db.execute(select(ProspectTouch).where(ProspectTouch.prospect_id == p.id)).scalar_one()
    msg = cl_db.execute(select(WaMessage).where(WaMessage.prospect_id == p.id)).scalar_one()
    assert touch.status == "Failed" and touch.wa_message_id == msg.id and msg.status == "failed"
    assert touch.body.startswith("Dear Facility Manager, following up")
    cl_db.refresh(p)
    assert p.status == "New"  # a failed send isn't contact
    d = cl_api.get(f"/collections/ops/prospects/{p.id}", headers=h).json()
    assert d["touches"][0]["wa_status"] == "failed" and "allowed list" in d["touches"][0]["wa_error"]


def test_typed_whatsapp_inside_the_window(cl_api, cl_db, monkeypatch):
    fake = _connect(cl_db, monkeypatch)
    _, h = make_ops(cl_db, role="Ops")
    p = _prospect(cl_db, segment="lender", org_name="Acme MFB", email=None)  # no prospect template for lenders
    r = cl_api.post(f"/collections/ops/prospects/{p.id}/whatsapp", json={"body": "Hi", "template_key": "intro"}, headers=h)
    assert r.status_code == 409 and "no WhatsApp template" in r.json()["detail"]
    raw, headers = _signed(_incoming("2348031112222", "Hello, tell me more", "wamid.IN1", int(time.time())))
    assert cl_api.post("/collections/whatsapp/webhook", content=raw, headers=headers).status_code == 200
    assert cl_db.execute(select(InboundMessage).where(InboundMessage.party_id == p.id)).scalar_one()
    assert cl_api.get(f"/collections/ops/prospects/{p.id}", headers=h).json()["whatsapp"]["window_until"]
    r = cl_api.post(f"/collections/ops/prospects/{p.id}/whatsapp",
                    json={"body": "Thanks for writing. Can we call at 3pm?", "template_key": "custom"}, headers=h)
    assert r.status_code == 200, r.text
    payload = fake.calls[-1][2]
    assert payload["type"] == "text" and payload["text"]["body"].startswith("Thanks for writing. Can we call at 3pm?")
    assert "RC 6979200" in payload["text"]["body"]  # footer still added
    touch = cl_db.execute(select(ProspectTouch).where(ProspectTouch.prospect_id == p.id, ProspectTouch.channel == "WhatsApp")
                          ).scalar_one()
    assert touch.template_key == "custom" and touch.wa_message_id


def test_old_click_to_chat_endpoints_are_gone(cl_api, cl_db):
    _, h = make_ops(cl_db, role="Ops")
    p = _prospect(cl_db)
    for path in ("whatsapp-link", "whatsapp-sent"):
        assert cl_api.post(f"/collections/ops/prospects/{p.id}/{path}", json={"body": "x"}, headers=h).status_code in (404, 405)


def test_list_is_newest_first_with_a_no_list_filter(cl_api, cl_db):
    _, h = make_ops(cl_db, role="Ops")
    seeded = cl_db.execute(select(ProspectList)).scalars().first()
    cl_db.execute(update(Prospect).values(created_at=utcnow() - timedelta(days=30)))
    old = _prospect(cl_db, org_name="Older Hand-added School", fit="High")
    new = _prospect(cl_db, org_name="Brand New Lead", fit="Low")
    old.created_at, new.created_at = utcnow() - timedelta(days=2), utcnow()
    cl_db.flush()
    rows = cl_api.get("/collections/ops/prospects", headers=h).json()["prospects"]
    assert [r["org_name"] for r in rows[:2]] == ["Brand New Lead", "Older Hand-added School"]
    rows = cl_api.get("/collections/ops/prospects?list_id=none", headers=h).json()["prospects"]
    assert {r["org_name"] for r in rows} >= {"Brand New Lead", "Older Hand-added School"}
    assert all(r["list_id"] is None for r in rows)
    rows = cl_api.get(f"/collections/ops/prospects?list_id={seeded.id}", headers=h).json()["prospects"]
    assert rows and all(r["list_id"] == seeded.id for r in rows)
    fit = cl_api.get("/collections/ops/prospects?sort=fit", headers=h).json()["prospects"]
    assert fit[0]["fit"] == "High"


def test_overview_counts_todays_new_prospects(cl_api, cl_db):
    _, h = make_ops(cl_db, role="Ops")
    cl_db.execute(update(Prospect).values(created_at=utcnow() - timedelta(days=3)))
    _prospect(cl_db, org_name="Today One")
    _prospect(cl_db, org_name="Today Two")
    _prospect(cl_db, org_name="Today, already contacted", status="Contacted")
    assert cl_api.get("/collections/ops/overview", headers=h).json()["new_prospects_today"] == 2


def test_do_not_contact_and_three_unanswered_limit(cl_db):
    ops, _ = make_ops(cl_db)
    p = _prospect(cl_db)
    for days_ago in (9, 6, 3):  # three earlier messages, none answered
        cl_db.add(ProspectTouch(prospect_id=p.id, channel="Email", status="Sent", body="x",
                                created_at=utcnow() - timedelta(days=days_ago)))
    cl_db.flush()
    try:
        prospects.check_can_message(cl_db, p, "Email")
        raise AssertionError("expected a refusal")
    except prospects.ProspectRefused as exc:
        assert "no reply" in str(exc)
    prospects.log_touch(cl_db, p, channel="Reply", body="Send details please", ops_user_id=ops.id)
    assert p.status == "Replied" and prospects.unanswered_count(cl_db, p) == 0
    p.status = "Do not contact"
    try:
        prospects.check_can_message(cl_db, p, "WhatsApp")
        raise AssertionError("expected a refusal")
    except prospects.ProspectRefused as exc:
        assert "not to be contacted" in str(exc)


def test_create_edit_and_admin_only_delete(cl_api, cl_db):
    _, agent = make_ops(cl_db, role="Ops")
    _, admin = make_ops(cl_db, role="Admin")
    body = {"segment": "estate", "org_name": "Lekki Gardens FM", "phone": "0803 444 5555", "email": "INFO@LG.example",
            "fit": "High", "status": "New"}
    r = cl_api.post("/collections/ops/prospects", json=body, headers=agent)
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    assert r.json()["phone"] == "+2348034445555" and r.json()["email"] == "info@lg.example"
    r = cl_api.put(f"/collections/ops/prospects/{pid}", json=body | {"status": "Interested", "contact_name": "Mr Bayo",
                                                                     "contact_confirmed": True}, headers=agent)
    assert r.status_code == 200 and r.json()["status"] == "Interested"
    assert cl_api.put(f"/collections/ops/prospects/{pid}", json=body | {"status": "Maybe"}, headers=agent).status_code == 422
    assert cl_api.delete(f"/collections/ops/prospects/{pid}", headers=agent).status_code == 403
    assert cl_api.delete(f"/collections/ops/prospects/{pid}", headers=admin).status_code == 200
    assert cl_db.get(Prospect, pid) is None
