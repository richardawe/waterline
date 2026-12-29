"""Facebook Page messages (Messenger) in the Inbox: the webhook only accepts
signed events for our Page and stores Page-scoped IDs; replies are only sent
by an ops user, never to someone who hasn't messaged the Page, as RESPONSE
inside 24 hours, as HUMAN_AGENT (confirmed by the sender) up to 7 days, and
not at all after that. No other message tag is ever sent."""

import hashlib
import hmac
import json
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.collections import facebook, messenger
from app.collections.models import AuditLog, FbContact, FbMessage, InboundMessage
from app.collections.timeutil import utcnow
from tests.collections_factory import make_ops
from tests.conftest import requires_db

pytestmark = requires_db

PAGE = "61550000000000"
PSID = "7712345678901234"
SECRET = "0123456789abcdef0123456789abcdef"


class FakeGraph:
    def __init__(self):
        self.calls = []
        self.fail = None  # (code, subcode, message) for the next /messages call

    def __call__(self, cfg, method, path, payload=None, *, files=None, friendly=None):
        self.calls.append((method, path, payload))
        if path.startswith("/me/accounts"):
            return {"data": [{"id": PAGE, "name": "Waterline Collections", "link": "https://facebook.com/wl",
                              "access_token": "EAAPageOwn-token"}]}
        if path.endswith("/messages"):
            if self.fail:
                code, sub, msg = self.fail
                self.fail = None
                text = friendly({"code": code, "error_subcode": sub, "detail": msg}) if friendly else msg
                raise facebook.FacebookError(text, code)
            return {"recipient_id": payload["recipient"]["id"], "message_id": f"m_out{len(self.calls)}"}
        if path.endswith("/subscribed_apps"):
            return {"success": True}
        if "?fields=name" in path:
            return {"name": "Ngozi Eze", "id": path[1:].split("?")[0]}
        raise AssertionError(path)

    def sends(self):
        return [c[2] for c in self.calls if c[1].endswith("/messages")]


def _connect(db, monkeypatch) -> FakeGraph:
    fake = FakeGraph()
    monkeypatch.setattr(facebook, "_call", fake)
    facebook.save_settings(db, {"page_id": PAGE, "access_token": "EAAPage-secret", "app_secret": SECRET}, "admin")
    facebook.refresh_page(db)
    db.flush()
    return fake


def _event(text="Hello, how does this work?", mid="m_in1", ts=None, psid=PSID, page=PAGE, **extra):
    ts = ts if ts is not None else int(utcnow().timestamp() * 1000)
    ev = {"sender": {"id": psid}, "recipient": {"id": page}, "timestamp": ts,
          "message": {"mid": mid, "text": text, **extra}}
    return {"object": "page", "entry": [{"id": page, "time": ts, "messaging": [ev]}]}


def _signed(payload: dict, secret: str = SECRET):
    raw = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return raw, {"X-Hub-Signature-256": sig, "Content-Type": "application/json"}


def _reply(api, h, body="Thanks for writing. Here's how it works…", **extra):
    return api.post("/collections/ops/inbox/reply", headers=h,
                    json={"type": "from", "id": messenger.psid_index(PSID), "channel": "Messenger", "body": body, **extra})


# ---------------------------------------------------------------- channel settings


def test_channel_reuses_the_page_connection_and_never_returns_secrets(cl_api, cl_db, monkeypatch):
    fake = _connect(cl_db, monkeypatch)
    _, ops_h = make_ops(cl_db, role="Ops")
    assert cl_api.get("/collections/ops/channels/facebook", headers=ops_h).status_code == 403
    _, h = make_ops(cl_db)
    r = cl_api.get("/collections/ops/channels/facebook", headers=h).json()
    assert r["page_id"] == PAGE and r["has_app_secret"] and r["verify_token"] and r["messenger_ready"]
    assert r["messenger_webhook_url"].endswith("/collections/facebook/webhook")
    dumped = json.dumps(r)
    assert SECRET not in dumped and "EAAPage" not in dumped
    # blank keeps the saved secret; junk is refused without saving
    assert cl_api.put("/collections/ops/channels/facebook", headers=h, json={"app_secret": ""}).json()["has_app_secret"]
    assert cl_api.put("/collections/ops/channels/facebook", headers=h, json={"app_secret": "not a secret…"}).status_code == 422
    assert facebook.stored(cl_db)["app_secret"] == SECRET

    r = cl_api.post("/collections/ops/channels/facebook/messenger/subscribe", headers=h)
    assert r.status_code == 200 and r.json()["messenger_subscribed_at"]
    method, path, payload = fake.calls[-1]
    assert (method, path) == ("POST", f"/{PAGE}/subscribed_apps") and "messages" in payload["subscribed_fields"]
    assert not fake.sends()  # subscribing sends nothing to anyone
    assert cl_api.post("/collections/ops/channels/facebook/messenger/subscribe", headers=ops_h).status_code == 403


# ---------------------------------------------------------------- webhook


def test_webhook_verifies_signs_and_stores_page_scoped_ids(cl_api, cl_db, monkeypatch):
    _connect(cl_db, monkeypatch)
    token = facebook.stored(cl_db)["verify_token"]
    r = cl_api.get(f"/collections/facebook/webhook?hub.mode=subscribe&hub.verify_token={token}&hub.challenge=987")
    assert r.status_code == 200 and r.text == "987"
    assert cl_api.get("/collections/facebook/webhook?hub.mode=subscribe&hub.verify_token=x&hub.challenge=1").status_code == 403

    raw, headers = _signed(_event())
    bad = {**headers, "X-Hub-Signature-256": "sha256=" + "0" * 64}
    assert cl_api.post("/collections/facebook/webhook", content=raw, headers=bad).status_code == 403
    assert cl_api.post("/collections/facebook/webhook", content=raw,
                       headers=_signed(_event(), secret="wrongsecret")[1]).status_code == 403
    r = cl_api.post("/collections/facebook/webhook", content=raw, headers=headers)
    assert r.status_code == 200 and r.json()["messages"] == 1
    assert cl_api.post("/collections/facebook/webhook", content=raw, headers=headers).json()["messages"] == 0  # duplicate

    contact = cl_db.execute(select(FbContact)).scalar_one()
    assert contact.psid == PSID and contact.page_id == PAGE and contact.name == "Ngozi Eze"
    assert contact.psid_index == messenger.psid_index(PSID)
    msg = cl_db.execute(select(InboundMessage).where(InboundMessage.message_id == "m_in1")).scalar_one()
    assert msg.channel == "Messenger" and msg.from_address == PSID and msg.party_type is None

    # another Page's events, our own echoes and the Page itself as sender are ignored
    for payload in (_event(mid="m_other", page="999"), _event(mid="m_echo", is_echo=True),
                    _event(mid="m_self", psid=PAGE)):
        raw2, h2 = _signed(payload)
        assert cl_api.post("/collections/facebook/webhook", content=raw2, headers=h2).json()["messages"] == 0
    # a button tap (postback) opens the window too
    pb = {"object": "page", "entry": [{"id": PAGE, "messaging": [{"sender": {"id": "8800"}, "recipient": {"id": PAGE},
          "timestamp": int(utcnow().timestamp() * 1000), "postback": {"title": "Get started", "payload": "GET_STARTED"}}]}]}
    raw3, h3 = _signed(pb)
    assert cl_api.post("/collections/facebook/webhook", content=raw3, headers=h3).json()["messages"] == 1
    assert "Get started" in cl_db.execute(select(InboundMessage).where(
        InboundMessage.from_index == messenger.psid_index("8800"))).scalar_one().body


def test_messenger_threads_show_in_the_inbox_with_email_and_whatsapp(cl_api, cl_db, monkeypatch):
    _connect(cl_db, monkeypatch)
    _, h = make_ops(cl_db, role="Ops")
    messenger.handle_webhook(cl_db, _event())
    cl_db.flush()
    for view in ("needs_reply", "everyone"):
        convs = cl_api.get(f"/collections/ops/inbox?view={view}", headers=h).json()["conversations"]
        row = next(c for c in convs if c["id"] == messenger.psid_index(PSID))
        assert row["type"] == "from" and row["kind"] == "Messenger" and row["name"] == "Ngozi Eze"
        assert (row.get("last_channel") or row["channel"]) == "Messenger"
    t = cl_api.get(f"/collections/ops/inbox/thread?type=from&id={messenger.psid_index(PSID)}", headers=h).json()
    assert t["party"]["kind"] == "Messenger" and PSID not in json.dumps(t["party"])
    assert t["reply"]["messenger"] and t["reply"]["messenger_until"] and t["reply"]["messenger_human_agent_until"]


# ---------------------------------------------------------------- sending windows


def test_reply_inside_24_hours_is_a_standard_response(cl_api, cl_db, monkeypatch):
    fake = _connect(cl_db, monkeypatch)
    ops, h = make_ops(cl_db, role="Ops")
    messenger.handle_webhook(cl_db, _event())
    cl_db.flush()
    r = _reply(cl_api, h)
    assert r.status_code == 200, r.text
    assert r.json()["messaging_type"] == "RESPONSE" and r.json()["tag"] is None
    sent = fake.sends()[-1]
    assert sent["messaging_type"] == "RESPONSE" and "tag" not in sent
    assert sent["recipient"] == {"id": PSID} and sent["message"]["text"].startswith("Thanks for writing")
    row = cl_db.execute(select(FbMessage)).scalar_one()
    assert row.status == "sent" and row.sent_by == ops.id and row.tag is None and row.to_psid == PSID
    assert cl_db.execute(select(InboundMessage).where(InboundMessage.handled_at.is_(None))).first() is None
    assert cl_db.execute(select(AuditLog).where(AuditLog.action == "inbox.replied", AuditLog.entity == "FbMessage")).first()

    # delivery then read receipts; an out-of-order delivery doesn't downgrade
    ts = int((utcnow() + timedelta(seconds=5)).timestamp() * 1000)
    for kind, data in (("delivery", {"mids": [row.mid], "watermark": ts}), ("read", {"watermark": ts}),
                       ("delivery", {"mids": [row.mid], "watermark": ts})):
        messenger.handle_webhook(cl_db, {"object": "page", "entry": [{"id": PAGE, "messaging": [
            {"sender": {"id": PSID}, "recipient": {"id": PAGE}, "timestamp": ts, kind: data}]}]})
    assert row.status == "read"

    t = cl_api.get(f"/collections/ops/inbox/thread?type=from&id={messenger.psid_index(PSID)}", headers=h).json()
    assert t["messages"][-1]["channel"] == "Messenger" and t["messages"][-1]["direction"] == "out"
    out = cl_api.get("/collections/ops/outbox?channel=Messenger", headers=h).json()
    assert out[0]["to"] == "Ngozi Eze" and out[0]["status"] == "Read" and out[0]["party_type"] == "from"


def test_after_24_hours_only_a_confirmed_human_agent_reply_within_7_days(cl_api, cl_db, monkeypatch):
    fake = _connect(cl_db, monkeypatch)
    _, h = make_ops(cl_db, role="Ops")
    old = int((utcnow() - timedelta(hours=30)).timestamp() * 1000)
    messenger.handle_webhook(cl_db, _event(ts=old))
    cl_db.flush()
    t = cl_api.get(f"/collections/ops/inbox/thread?type=from&id={messenger.psid_index(PSID)}", headers=h).json()
    assert t["reply"]["messenger_until"] is None and t["reply"]["messenger_human_agent_until"]

    r = _reply(cl_api, h)
    assert r.status_code == 409 and "human agent" in r.json()["detail"] and not fake.sends()
    r = _reply(cl_api, h, human_agent=True)
    assert r.status_code == 200, r.text
    sent = fake.sends()[-1]
    assert sent["messaging_type"] == "MESSAGE_TAG" and sent["tag"] == "HUMAN_AGENT"
    row = cl_db.execute(select(FbMessage)).scalar_one()
    assert row.tag == "HUMAN_AGENT" and row.messaging_type == "MESSAGE_TAG"
    audit = cl_db.execute(select(AuditLog).where(AuditLog.entity == "FbMessage")).scalar_one()
    assert json.loads(audit.after)["human_agent_confirmed"] is True


def test_after_7_days_nothing_can_be_sent(cl_api, cl_db, monkeypatch):
    fake = _connect(cl_db, monkeypatch)
    _, h = make_ops(cl_db, role="Ops")
    messenger.handle_webhook(cl_db, _event(ts=int((utcnow() - timedelta(days=8)).timestamp() * 1000)))
    cl_db.flush()
    r = _reply(cl_api, h, human_agent=True)
    assert r.status_code == 409 and "7 days" in r.json()["detail"] and not fake.sends()
    # a new message from them opens the window again
    messenger.handle_webhook(cl_db, _event(mid="m_in2"))
    cl_db.flush()
    assert _reply(cl_api, h).status_code == 200 and fake.sends()[-1]["messaging_type"] == "RESPONSE"


def test_never_starts_a_conversation(cl_api, cl_db, monkeypatch):
    fake = _connect(cl_db, monkeypatch)
    _, h = make_ops(cl_db, role="Ops")
    # no message from this person: no thread, no contact, nothing sent
    r = _reply(cl_api, h, human_agent=True)
    assert r.status_code in (404, 409) and not fake.sends()
    with pytest.raises(messenger.MessengerError) as exc:
        messenger.send_reply(cl_db, None, "Hello")
    assert exc.value.refused and not fake.sends()
    # an email-only thread can't be answered on Messenger either
    cl_db.add(InboundMessage(channel="Email", from_address="x@example.com", from_index="emailidx", body="hi",
                             message_id="<e1@x>", received_at=utcnow()))
    cl_db.flush()
    r = cl_api.post("/collections/ops/inbox/reply", headers=h,
                    json={"type": "from", "id": "emailidx", "channel": "Messenger", "body": "Hello"})
    assert r.status_code == 409 and not fake.sends()


def test_only_the_human_agent_tag_is_ever_used(cl_db, monkeypatch):
    assert messenger.ALLOWED_TAGS == {"HUMAN_AGENT"}
    for removed in ("ACCOUNT_UPDATE", "CONFIRMED_EVENT_UPDATE", "POST_PURCHASE_UPDATE"):
        assert removed not in messenger.ALLOWED_TAGS
    # error 100 on a tag is explained, and points at App Review rather than another tag
    text = messenger._friendly({"code": 100, "detail": "(#100) Tag is no longer supported."})
    assert "HUMAN_AGENT" in text and "App Review" in text


def test_stop_opts_out_and_start_undoes_it(cl_api, cl_db, monkeypatch):
    fake = _connect(cl_db, monkeypatch)
    _, h = make_ops(cl_db, role="Ops")
    messenger.handle_webhook(cl_db, _event())
    messenger.handle_webhook(cl_db, _event(text="STOP", mid="m_stop"))
    cl_db.flush()
    contact = cl_db.execute(select(FbContact)).scalar_one()
    assert contact.opted_out_at is not None
    t = cl_api.get(f"/collections/ops/inbox/thread?type=from&id={messenger.psid_index(PSID)}", headers=h).json()
    assert t["party"]["opted_out"]
    assert _reply(cl_api, h).status_code == 409 and not fake.sends()
    messenger.handle_webhook(cl_db, _event(text="Start", mid="m_start"))
    cl_db.flush()
    assert contact.opted_out_at is None and _reply(cl_api, h).status_code == 200


def test_meta_errors_are_kept_in_the_sent_log(cl_api, cl_db, monkeypatch):
    fake = _connect(cl_db, monkeypatch)
    _, h = make_ops(cl_db, role="Ops")
    messenger.handle_webhook(cl_db, _event())
    cl_db.flush()
    fake.fail = (551, None, "This person isn't available right now.")
    r = _reply(cl_api, h)
    assert r.status_code == 502 and "can't receive messages" in r.json()["detail"]
    row = cl_db.execute(select(FbMessage)).scalar_one()
    assert row.status == "failed" and row.error
    failed = cl_api.get("/collections/ops/outbox?failed=true", headers=h).json()
    assert any(f["channel"] == "Messenger" and f["status"] == "Failed" for f in failed)
    # still waiting for a reply: the failed attempt didn't mark the thread done
    assert cl_db.execute(select(InboundMessage).where(InboundMessage.handled_at.is_(None))).first()
