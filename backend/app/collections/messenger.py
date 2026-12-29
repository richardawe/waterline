"""Facebook Page messages (Messenger Platform) in the Collections Inbox.

Connection: the same cl_channel["facebook"] row as Page posts (Page ID, the
system user token and the Page's own token fetched from it), plus the app
secret (webhook signatures) and a verify token, all entered/generated in
ops → Channels. Nothing secret lives in the repository.

Receiving: Meta calls /collections/facebook/webhook (object "page"). Only
POSTs signed with the app secret (X-Hub-Signature-256) are processed, and
only events for our Page. A message or a button tap (postback) from a person
creates or updates their cl_fb_contact (Page-scoped ID, PSID) and lands in
cl_inbound with channel "Messenger", next to email and WhatsApp. Echoes of
our own messages are ignored; delivery and read receipts update cl_fb_message.

Sending (Send API, POST /<page id>/messages), only when an ops user clicks
Send in the Inbox. There is no automated or bulk sending:
- We never start a conversation. A reply needs a contact, and a contact only
  exists because the person messaged the Page.
- Within 24 hours of their last message: messaging_type RESPONSE.
- From 24 hours to 7 days: only messaging_type MESSAGE_TAG with tag
  HUMAN_AGENT, and only when the ops user confirms it's a person replying to
  their enquiry with no promotional content. Using the tag needs Meta's
  Human Agent permission (App Review, the owner's job).
- After 7 days: nothing can be sent.
- No other tag is ever sent. ACCOUNT_UPDATE, CONFIRMED_EVENT_UPDATE,
  POST_PURCHASE_UPDATE etc. were removed on 27 April 2026 and now fail with
  error 100; ALLOWED_TAGS refuses them before anything reaches Meta.
- STOP opts the person out (START undoes it); opted-out people can't be sent to.

HTTP goes through facebook._call (urllib, standard library)."""

import hashlib
import hmac
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.collections import audit, crypto, facebook, mailbox
from app.collections.audit import SYSTEM
from app.collections.facebook import FacebookError
from app.collections.models import FbContact, FbMessage, InboundMessage
from app.collections.timeutil import utcnow

logger = logging.getLogger(__name__)

STANDARD_WINDOW = timedelta(hours=24)
HUMAN_AGENT_WINDOW = timedelta(days=7)
HUMAN_AGENT = "HUMAN_AGENT"
ALLOWED_TAGS = frozenset({HUMAN_AGENT})
MAX_TEXT = 2000  # Messenger's limit for a text message
STATUS_RANK = {"failed": -1, "sent": 1, "delivered": 2, "read": 3}
START_WORDS = {"start", "unstop", "resume"}
SUBSCRIBED_FIELDS = "messages,messaging_postbacks,message_deliveries,message_reads"
WEBHOOK_PATH = "/collections/facebook/webhook"


class MessengerError(Exception):
    """Meta refused or couldn't be reached (502), or we refused before calling Meta (409)."""

    def __init__(self, message: str, refused: bool = False):
        super().__init__(message)
        self.refused = refused


# ---------------------------------------------------------------- settings


def connected(db: Session) -> bool:
    return facebook.connected(db)


def public_settings(db: Session, request_base: str | None = None) -> dict:
    from app.collections import whatsapp

    s = facebook.stored(db)
    return {"messenger_webhook_url": whatsapp.webhook_url(request_base, WEBHOOK_PATH),
            "messenger_subscribed_at": s.get("messenger_subscribed_at"),
            "messenger_last_webhook_at": s.get("messenger_last_webhook_at"),
            "messenger_ready": bool(facebook.connected(db) and s.get("app_secret"))}


def _note(db: Session, **changes) -> None:
    s = facebook.stored(db)
    if s:
        s.update(changes)
        facebook._save(db, s)


def _friendly(err: dict) -> str:
    code, sub, detail = err.get("code"), err.get("error_subcode"), err.get("detail") or "Unknown error"
    if code == 10 and sub == 2018278:
        return "Messenger only allows this reply within the time limit after their last message, and that has passed."
    if code == 551:
        return "This person can't receive messages from the Page right now (they may have blocked it or left Messenger)."
    if code in (10, 200, 230):
        return ("The Page token isn't allowed to send messages. Give the app pages_messaging, generate a new token "
                "with it ticked and save it under Channels.")
    if code == 190:
        return "The Page access token is invalid or expired. Generate a new one and save it under Channels."
    if code in (4, 32, 613):
        return "Too many messages in a short time. Try again in a few minutes."
    if code == 368:
        return "Facebook has temporarily blocked messaging from this Page. Check the Page's notifications."
    if code == 100 and "tag" in detail.lower():
        return (f"Facebook didn't accept the HUMAN_AGENT tag: {detail} Sending after 24 hours needs Meta's Human Agent "
                "permission for the app (App Review).")
    if code == 100:
        return f"Facebook didn't accept the message: {detail}"
    return detail


def _call(db: Session, method: str, path: str, payload: dict | None = None) -> dict:
    cfg = facebook.config(db)
    if cfg is None:
        raise MessengerError("The Facebook Page isn't connected yet. An Admin connects it under Channels.", refused=True)
    try:
        return facebook._call(cfg, method, path, payload, friendly=_friendly)
    except FacebookError as exc:
        raise MessengerError(str(exc)) from exc


def subscribe_page(db: Session) -> dict:
    """Subscribe the app to the Page's message events (needs the Page token
    with pages_messaging and pages_manage_metadata). The app's own webhook
    (callback URL + verify token) is set in the Meta App Dashboard."""
    cfg = facebook.config(db)
    if cfg is None:
        raise MessengerError("Connect the Facebook Page first.", refused=True)
    if not facebook.stored(db).get("app_secret"):
        raise MessengerError("Save the app secret first: incoming messages can't be checked without it.", refused=True)
    res = _call(db, "POST", f"/{cfg['page_id']}/subscribed_apps", {"subscribed_fields": SUBSCRIBED_FIELDS})
    if not res.get("success"):
        raise MessengerError("Facebook didn't confirm the subscription. Try again in a minute.")
    at = utcnow().isoformat()
    _note(db, messenger_subscribed_at=at)
    return {"subscribed_at": at, "fields": SUBSCRIBED_FIELDS}


# ---------------------------------------------------------------- contacts and windows


def psid_index(psid: str) -> str:
    return crypto.blind_index("fb:" + str(psid))


def contact_by_index(db: Session, index: str) -> FbContact | None:
    return db.execute(select(FbContact).where(FbContact.psid_index == index)).scalar_one_or_none()


def windows(contact: FbContact | None, now: datetime | None = None) -> dict:
    """When each reply window closes (None if closed or never opened)."""
    now = now or utcnow()
    if contact is None:
        return {"standard_until": None, "human_agent_until": None}
    std, agent = contact.last_message_at + STANDARD_WINDOW, contact.last_message_at + HUMAN_AGENT_WINDOW
    return {"standard_until": std if std > now else None, "human_agent_until": agent if agent > now else None}


def reply_mode(contact: FbContact | None, now: datetime | None = None) -> str | None:
    """"RESPONSE", HUMAN_AGENT, or None (nothing may be sent)."""
    w = windows(contact, now)
    if w["standard_until"]:
        return "RESPONSE"
    if w["human_agent_until"]:
        return HUMAN_AGENT
    return None


# ---------------------------------------------------------------- sending


def send_reply(db: Session, contact: FbContact | None, text: str, *, human_agent: bool = False,
               sent_by: str | None = None) -> FbMessage:
    """Reply to someone who messaged the Page. Raises MessengerError
    (refused=True when we refused before calling Meta)."""
    if contact is None:
        raise MessengerError("They haven't messaged the Page, so there's no Messenger chat to reply to. "
                             "We never start Messenger conversations.", refused=True)
    if contact.opted_out_at:
        raise MessengerError("This person asked us to stop messaging them on Messenger.", refused=True)
    text = (text or "").strip()
    if not text:
        raise MessengerError("The message is empty.", refused=True)
    if len(text) > MAX_TEXT:
        raise MessengerError(f"Messenger messages can be at most {MAX_TEXT:,} characters.", refused=True)
    cfg = facebook.config(db)
    if cfg is None:
        raise MessengerError("The Facebook Page isn't connected yet. An Admin connects it under Channels.", refused=True)
    if contact.page_id != cfg["page_id"]:
        raise MessengerError("This chat is with a different Facebook Page from the one connected now.", refused=True)
    mode = reply_mode(contact)
    if mode is None:
        raise MessengerError("Their last message was more than 7 days ago, so Messenger doesn't allow a reply. "
                             "They need to message the Page again.", refused=True)
    if mode == HUMAN_AGENT and not human_agent:
        raise MessengerError("It's been more than 24 hours since their last message. You can still reply yourself "
                             "within 7 days with Messenger's human agent tag: tick the box to confirm this is your own "
                             "reply to their enquiry, with no promotion.", refused=True)
    payload: dict = {"recipient": {"id": contact.psid}, "message": {"text": text}}
    if mode == "RESPONSE":
        payload["messaging_type"], tag = "RESPONSE", None
    else:
        payload["messaging_type"], tag = "MESSAGE_TAG", HUMAN_AGENT
        payload["tag"] = tag
    if tag is not None and tag not in ALLOWED_TAGS:  # defence in depth: no removed tags (error 100)
        raise MessengerError(f"The {tag} tag isn't allowed.", refused=True)
    row = FbMessage(to_psid=contact.psid, to_index=contact.psid_index, messaging_type=payload["messaging_type"],
                    tag=tag, body=text, sent_by=sent_by, created_at=utcnow(), status_at=utcnow(), status="sent")
    try:
        res = _call(db, "POST", f"/{cfg['page_id']}/messages", payload)
    except MessengerError as exc:
        row.status, row.error = "failed", str(exc)[:500]
        db.add(row)
        db.flush()
        exc.fb_message = row
        raise
    row.mid = (res.get("message_id") or "")[:255] or None
    db.add(row)
    db.flush()
    return row


# ---------------------------------------------------------------- webhook


def signature_ok(db: Session, raw: bytes, header: str | None) -> bool:
    secret = facebook.stored(db).get("app_secret")
    if not secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header[7:])


def verify_token(db: Session) -> str | None:
    return facebook.stored(db).get("verify_token")


def _when(ms) -> datetime:
    try:
        return datetime.fromtimestamp(int(ms) / 1000, tz=timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return utcnow()


def handle_webhook(db: Session, payload: dict) -> dict:
    counts = {"messages": 0, "statuses": 0}
    if payload.get("object") != "page":
        return counts
    page_id = (facebook.stored(db).get("page_id") or "").strip()
    for entry in payload.get("entry") or []:
        if not page_id or str(entry.get("id")) != page_id:
            continue  # not our Page
        for ev in entry.get("messaging") or []:
            sender = str((ev.get("sender") or {}).get("id") or "")
            if not sender or sender == page_id:
                continue
            if "message" in ev or "postback" in ev:
                with db.begin_nested():
                    if _incoming(db, page_id, sender, ev) is not None:
                        counts["messages"] += 1
            elif "delivery" in ev:
                counts["statuses"] += _receipt(db, sender, "delivered", ev["delivery"])
            elif "read" in ev:
                counts["statuses"] += _receipt(db, sender, "read", ev["read"])
    _note(db, messenger_last_webhook_at=utcnow().isoformat())
    db.flush()
    return counts


def _text_of(ev: dict) -> str:
    if "postback" in ev:
        pb = ev.get("postback") or {}
        return f"[Tapped “{pb.get('title') or pb.get('payload') or 'a button'}”]"
    msg = ev.get("message") or {}
    text = msg.get("text") or ""
    kinds = [a.get("type") or "file" for a in msg.get("attachments") or []]
    if kinds:
        note = f"[{', '.join(kinds)} received. Files aren't shown in the portal yet.]"
        text = f"{text}\n{note}" if text else note
    return text or "[message]"


def _profile_name(db: Session, psid: str) -> str | None:
    try:
        res = _call(db, "GET", f"/{psid}?fields=name")
    except MessengerError:
        return None
    name = (res.get("name") or "").strip()
    return name[:200] or None


def _incoming(db: Session, page_id: str, psid: str, ev: dict) -> InboundMessage | None:
    msg = ev.get("message") or {}
    if msg.get("is_echo"):
        return None  # our own message coming back
    received = _when(ev.get("timestamp"))
    mid = msg.get("mid") or (ev.get("postback") or {}).get("mid") or f"pb:{psid_index(psid)[:32]}:{ev.get('timestamp')}"
    mid = str(mid)[:255]
    if db.execute(select(InboundMessage.id).where(InboundMessage.message_id == mid)).first():
        return None
    idx = psid_index(psid)
    contact = contact_by_index(db, idx)
    if contact is None:
        contact = FbContact(page_id=page_id, psid=psid, psid_index=idx, name=_profile_name(db, psid),
                            first_message_at=received, last_message_at=received)
        db.add(contact)
    else:
        contact.page_id = page_id
        if received > contact.last_message_at:
            contact.last_message_at = received
        if not contact.name:
            contact.name = _profile_name(db, psid)
    body = _text_of(ev)[:mailbox.MAX_BODY]
    reply_to = (msg.get("reply_to") or {}).get("mid")
    row = InboundMessage(channel="Messenger", from_address=psid, from_index=idx, from_name=contact.name, subject=None,
                         body=body, message_id=mid, in_reply_to=(reply_to or None) and str(reply_to)[:255],
                         party_type=None, party_id=None, client_id=None, received_at=received)
    db.add(row)
    first = mailbox.reply_text(body).strip().lower().rstrip(".!")
    if mailbox.is_stop(body):
        contact.opted_out_at = contact.opted_out_at or utcnow()
        row.auto_action, row.handled_at = "opted_out", utcnow()
    elif contact.opted_out_at and first in START_WORDS:
        contact.opted_out_at = None
    db.flush()
    audit.record(db, SYSTEM, "inbox.received", "InboundMessage", row.id,
                 after={"channel": "Messenger", "matched": None, "auto": row.auto_action})
    return row


def _receipt(db: Session, psid: str, status: str, data: dict) -> int:
    """Delivery receipts list mids; both kinds carry a watermark: everything
    we sent to this person up to then has been delivered/read."""
    idx = psid_index(psid)
    mids = [str(m) for m in data.get("mids") or []]
    watermark = _when(data.get("watermark")) if data.get("watermark") else None
    rows = db.execute(select(FbMessage).where(FbMessage.to_index == idx, FbMessage.status != "failed")).scalars().all()
    n = 0
    for row in rows:
        hit = (row.mid and row.mid in mids) or (watermark is not None and row.created_at and row.created_at <= watermark)
        if hit and STATUS_RANK[status] > STATUS_RANK.get(row.status, 0):
            row.status, row.status_at = status, utcnow()
            n += 1
    return n
