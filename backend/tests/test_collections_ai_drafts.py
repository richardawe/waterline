"""Optional "Draft with AI" in the ops console (prospect messages, document
pack cover notes, Facebook shout-outs): only record fields go to the model,
under a fixed conduct prompt; the draft is returned, never sent; a missing
key or a failed free-model chain is a clear error; unsafe output is refused;
drafts and AI-assisted sends are in the audit log. No network: the
OpenRouter fallback chain is patched throughout."""

import json

import pytest
from sqlalchemy import select

from app.blog.openrouter_client import ChatResult, OpenRouterError
from app.collections import ai_drafts, emailer
from app.collections.models import AuditLog, ClientStatus, EmailMessage, FbPost, Prospect, ProspectTouch, WaMessage
from app.config import get_settings
from tests.collections_factory import make_account, make_client, make_ops
from tests.conftest import requires_db


class FakeModel:
    """Stands in for chat_completion_with_fallback; records every call."""

    def __init__(self, content="Subject: A gentle hello\n\nDear Head of School,\n\nA short note.", error=None):
        self.content, self.error, self.calls = content, error, []

    def __call__(self, models, system_prompt, user_prompt, *, temperature=0.4, timeout=120):
        self.calls.append({"models": models, "system": system_prompt, "user": user_prompt, "timeout": timeout})
        if self.error:
            raise self.error
        return ChatResult(model=models[0], content=self.content)


@pytest.fixture()
def ai_key(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture()
def no_ai_key(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(ai_drafts, "get_settings", lambda: get_settings().model_copy(update={"openrouter_api_key": None}))


def _model(monkeypatch, **kw) -> FakeModel:
    fake = FakeModel(**kw)
    monkeypatch.setattr(ai_drafts, "chat_completion_with_fallback", fake)
    return fake


def _prospect(db, **kw) -> Prospect:
    data = {"segment": "school", "org_name": "Test Academy, Yaba", "city": "Lagos", "fit_note": "Large fee-paying school",
            "email": "info@testacademy.example", "phone": "+2348031112222", "contact_name": "Mrs Ada Obi",
            "contact_role": "Head of School", "notes": "Bursar said call after Easter", "address": "12 Herbert Macaulay Way"} | kw
    p = Prospect(**data)
    db.add(p)
    db.flush()
    return p


def _audits(db, action):
    return db.execute(select(AuditLog).where(AuditLog.action == action).order_by(AuditLog.created_at)).scalars().all()


# ------------------------------------------------------------------ no database


def test_system_prompt_carries_the_conduct_rules():
    s = ai_drafts.SYSTEM_PROMPT.lower()
    for rule in ("never threaten", "never shame or embarrass", "never name", "footer automatically", "must stay"):
        assert rule in s, rule


def test_only_record_fields_reach_the_prompt():
    p = Prospect(segment="estate", org_name="Palm Court", city="Lekki", fit_note="300 units", email="x@y.example",
                 phone="+2348030000000", contact_name="Mr Bello", notes="secret note")
    fields = ai_drafts.prospect_fields(p)
    assert fields == {"Organisation": "Palm Court", "City": "Lekki", "Segment": "Estates", "Why they fit": "300 units"}
    prompt = ai_drafts.user_prompt("intro", "WhatsApp", fields)
    assert "Palm Court" in prompt and "Lekki" in prompt and "300 units" in prompt
    for private in ("x@y.example", "+2348030000000", "Bello", "secret note"):
        assert private not in prompt
    # empty fields are left out rather than sent as "None"
    assert "None" not in ai_drafts.user_prompt("intro", "Email", {"Organisation": "A", "City": None})


def test_email_subject_is_split_out_and_fences_stripped():
    assert ai_drafts._split_subject(ai_drafts._tidy("```\n**Subject:** Hello there\n\nBody text\n```")) == ("Hello there", "Body text")
    assert ai_drafts._split_subject("Just a body") == (None, "Just a body")


# ------------------------------------------------------------------ database / API


@requires_db
def test_prospect_draft_returns_text_and_sends_nothing(cl_api, cl_db, ai_key, monkeypatch):
    fake = _model(monkeypatch)
    _, h = make_ops(cl_db, role="Ops")
    p = _prospect(cl_db)
    r = cl_api.post(f"/collections/ops/prospects/{p.id}/ai-draft", json={"channel": "Email", "kind": "intro"}, headers=h)
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["subject"] == "A gentle hello" and d["body"].startswith("Dear Head of School") and d["ai_assisted"] is True
    call = fake.calls[0]
    assert call["system"] == ai_drafts.SYSTEM_PROMPT
    assert call["models"] == get_settings().openrouter_writer_models  # the free fallback chain, unchanged
    assert all(m.endswith(":free") or m == "openrouter/free" for m in call["models"])
    assert call["timeout"] == ai_drafts.TIMEOUT_SECONDS
    for sent in ("Test Academy, Yaba", "Lagos", "Schools", "Large fee-paying school"):
        assert sent in call["user"]
    for private in ("info@testacademy.example", "+2348031112222", "Ada Obi", "Easter", "Herbert Macaulay"):
        assert private not in call["user"]
    # nothing went out and nothing was recorded as a message
    assert not cl_db.execute(select(ProspectTouch).where(ProspectTouch.prospect_id == p.id)).first()
    assert not cl_db.execute(select(EmailMessage).where(EmailMessage.prospect_id == p.id)).first()
    assert not cl_db.execute(select(WaMessage).where(WaMessage.prospect_id == p.id)).first()
    cl_db.refresh(p)
    assert p.status == "New" and p.last_contacted_at is None
    log = [a for a in _audits(cl_db, "ai.drafted") if a.entity_id == p.id]
    assert len(log) == 1
    after = json.loads(log[0].after)
    assert after["kind"] == "intro" and after["channel"] == "Email" and after["model"] == call["models"][0]
    assert "Dear Head of School" not in log[0].after  # the text itself isn't logged


@requires_db
def test_cover_note_and_whatsapp_drafts(cl_api, cl_db, ai_key, monkeypatch):
    fake = _model(monkeypatch, content="Hello from Waterline. Here's our short guide.")
    _, h = make_ops(cl_db, role="Ops")
    p = _prospect(cl_db)
    r = cl_api.post(f"/collections/ops/prospects/{p.id}/ai-draft", json={"channel": "WhatsApp", "kind": "cover"}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json() == {"subject": None, "body": "Hello from Waterline. Here's our short guide.",
                        "model": fake.calls[0]["models"][0], "ai_assisted": True}
    assert "document pack" in fake.calls[0]["user"] and "WhatsApp" in fake.calls[0]["user"]
    assert cl_api.post(f"/collections/ops/prospects/{p.id}/ai-draft", json={"channel": "Fax"}, headers=h).status_code == 422


@requires_db
def test_no_openrouter_key_is_a_clear_error_and_no_call(cl_api, cl_db, no_ai_key, monkeypatch):
    fake = _model(monkeypatch)
    _, h = make_ops(cl_db, role="Ops")
    p = _prospect(cl_db)
    r = cl_api.post(f"/collections/ops/prospects/{p.id}/ai-draft", json={"channel": "Email"}, headers=h)
    assert r.status_code == 503
    assert "isn't set up" in r.json()["detail"] and "hasn't changed" in r.json()["detail"]
    assert fake.calls == []


@requires_db
def test_every_free_model_failing_is_a_clear_error(cl_api, cl_db, ai_key, monkeypatch):
    _model(monkeypatch, error=OpenRouterError("all configured OpenRouter models failed:\n429 ..."))
    _, h = make_ops(cl_db, role="Ops")
    p = _prospect(cl_db)
    r = cl_api.post(f"/collections/ops/prospects/{p.id}/ai-draft", json={"channel": "Email"}, headers=h)
    assert r.status_code == 503
    assert "unavailable" in r.json()["detail"] and "429" not in r.json()["detail"]
    assert not [a for a in _audits(cl_db, "ai.drafted") if a.entity_id == p.id]


@requires_db
@pytest.mark.parametrize("bad", [
    "Dear Head of School, parents who don't pay will face legal action.",
    "We can share the list with neighbours so everyone knows.",
    "Thanks to Chinedu Okafor Eze for paying at last!",
    "Questions? Call 0803 555 0123.",
])
def test_drafts_breaking_conduct_rules_are_refused(cl_api, cl_db, ai_key, monkeypatch, bad):
    client, _ = make_client(cl_db)
    make_account(cl_db, client, phone="+2348035550123", name="Chinedu Okafor Eze")
    _model(monkeypatch, content=bad)
    _, h = make_ops(cl_db, role="Ops")
    p = _prospect(cl_db)
    r = cl_api.post(f"/collections/ops/prospects/{p.id}/ai-draft", json={"channel": "WhatsApp"}, headers=h)
    assert r.status_code == 422
    assert "wasn't put in the box" in r.json()["detail"] and "Chinedu" not in r.json()["detail"]
    assert [a for a in _audits(cl_db, "ai.draft_refused") if a.entity_id == p.id]


@requires_db
def test_our_own_reassurance_wording_is_allowed(cl_db):
    ai_drafts.check(cl_db, "We never threaten or embarrass anyone, and parents pay the school directly.")


@requires_db
def test_do_not_contact_prospects_get_no_draft(cl_api, cl_db, ai_key, monkeypatch):
    fake = _model(monkeypatch)
    _, h = make_ops(cl_db, role="Ops")
    p = _prospect(cl_db, status="Do not contact")
    assert cl_api.post(f"/collections/ops/prospects/{p.id}/ai-draft", json={"channel": "Email"}, headers=h).status_code == 409
    assert fake.calls == []


@requires_db
def test_ai_assisted_sends_are_logged(cl_api, cl_db, monkeypatch):
    monkeypatch.setattr(emailer.mailbox, "sending_config", lambda db: {"smtp_host": "smtp.test"})
    sent = []
    monkeypatch.setattr(emailer, "_deliver", lambda cfg, to, subject, body, reply_to=None, **kw: sent.append(body))
    _, h = make_ops(cl_db, role="Ops")
    p = _prospect(cl_db)
    r = cl_api.post(f"/collections/ops/prospects/{p.id}/email",
                    json={"subject": "Hello", "body": "Edited AI draft.", "ai_assisted": True}, headers=h)
    assert r.status_code == 200, r.text
    assert "RC 6979200" in sent[0] and "no thanks" in sent[0]  # the footer is still added
    log = [a for a in _audits(cl_db, "prospect.emailed") if a.entity_id == p.id]
    assert json.loads(log[0].after)["ai_assisted"] is True
    # a send without the flag records false
    q = _prospect(cl_db, org_name="Other School", email="info@other.example")
    cl_api.post(f"/collections/ops/prospects/{q.id}/email", json={"subject": "Hi", "body": "Typed by hand."}, headers=h)
    assert json.loads([a for a in _audits(cl_db, "prospect.emailed") if a.entity_id == q.id][0].after)["ai_assisted"] is False


@requires_db
def test_shoutout_draft_uses_client_name_city_segment_only(cl_api, cl_db, ai_key, monkeypatch):
    fake = _model(monkeypatch, content="A warm welcome to Greenfield School in Ikeja!")
    _, h = make_ops(cl_db, role="Ops")
    client, _ = make_client(cl_db, name="Greenfield School")
    pending, _ = make_client(cl_db, name="Not Yet School", status=ClientStatus.PENDING)
    make_account(cl_db, client, name="Adaeze Okafor")

    listed = cl_api.get("/collections/ops/facebook/shoutout-clients", headers=h).json()["clients"]
    ids = {c["id"] for c in listed}
    assert client.id in ids and pending.id not in ids
    assert set(listed[0]) == {"id", "name", "city", "segment"}

    r = cl_api.post("/collections/ops/facebook/ai-shoutout", json={"client_id": client.id}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["body"] == "A warm welcome to Greenfield School in Ikeja!" and r.json()["subject"] is None
    user = fake.calls[0]["user"]
    assert "Greenfield School" in user and "Ikeja" in user and "Schools" in user and "Facebook" in user
    assert "Adaeze" not in user and "Okafor" not in user
    assert "debts" in user  # the shout-out brief keeps debts out of a public post
    assert not cl_db.execute(select(FbPost)).first()  # nothing posted or saved
    assert [a for a in _audits(cl_db, "ai.drafted") if a.entity_id == client.id]
    assert cl_api.post("/collections/ops/facebook/ai-shoutout", json={"client_id": pending.id}, headers=h).status_code == 404


@requires_db
def test_ai_assisted_facebook_post_is_logged(cl_api, cl_db):
    _, h = make_ops(cl_db, role="Admin")
    r = cl_api.post("/collections/ops/facebook/posts", headers=h,
                    data={"message": "Welcome aboard, Greenfield School!", "action": "draft", "ai_assisted": "true"})
    assert r.status_code == 201, r.text
    log = [a for a in _audits(cl_db, "facebook.post_created") if a.entity_id == r.json()["id"]]
    assert json.loads(log[0].after)["ai_assisted"] is True
