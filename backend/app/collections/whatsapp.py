"""WhatsApp Cloud API (Meta) for Collections.

Connection settings live in cl_channel["whatsapp"], entered by an Admin in
ops → Channels: phone number ID, WhatsApp Business account ID, a permanent
access token (system user) and the app secret. The token and app secret are
encrypted and never returned by the API.

Sending:
- Messages we start use our own message templates, submitted to Meta for
  approval (category UTILITY, or MARKETING for PLAN_OFFER; named parameters
  that match our {{placeholders}}). A name that already exists on Meta (for
  example created by hand in WhatsApp Manager) is linked, not submitted
  again. "Refresh status" (sync_templates) also imports templates we use
  that Meta has but we have no row for, and marks rows Meta no longer has
  NOT_ON_META. Each row keeps the language Meta has it in; sends use it.
  Only APPROVED templates are used; until one is approved the queue
  says so and that message can go by SMS or be skipped.
- Error 131042 (no working payment method on the WhatsApp Business account)
  is recorded in cl_channel.state as billing_blocked_at; Channels shows a
  banner until a send goes through again.
- Prospects (our own sales outreach) have MARKETING templates of their own,
  wl_prospect_<school|estate>_<intro|follow_up>_v1, defined in prospects.py,
  plus wl_prospect_<school|estate>_pack_v1 whose header is a document: the
  organisation's sales document pack (PDF). Meta wants a sample document
  when such a template is submitted; it goes up through the Resumable Upload
  API, which needs the Meta app ID (Channels). When sending, the prospect's
  own PDF is uploaded to /<phone number id>/media and its media id is used.
- Free text is only allowed inside WhatsApp's 24-hour window after the
  person last messaged us (Inbox replies).

Receiving: Meta calls /collections/whatsapp/webhook with incoming messages
and delivery statuses. Requests are checked against the app secret
(X-Hub-Signature-256). Incoming messages go into cl_inbound (same Inbox as
email): STOP opts a debtor out, "no thanks" marks a prospect Do not contact.

HTTP goes through urllib (standard library): new Python packages need a
manual pip install on the server, which we can't do without cPanel."""

import hashlib
import hmac
import http.client
import json
import logging
import re
import secrets
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.collections import audit, crypto, mailbox, segments, templates
from app.collections.audit import SYSTEM
from app.collections.models import (
    Channel,
    DebtorAccount,
    InboundMessage,
    MessageTemplate,
    Prospect,
    ProspectTouch,
    WaMessage,
    WaTemplate,
)
from app.collections.timeutil import utcnow

logger = logging.getLogger(__name__)

KEY = "whatsapp"
GRAPH = "https://graph.facebook.com"
DEFAULTS = {"api_version": "v23.0", "language": "en"}
WINDOW = timedelta(hours=24)
STATUS_RANK = {"failed": -1, "accepted": 0, "sent": 1, "delivered": 2, "read": 3}
# "Send a test" uses one of our own APPROVED templates (Meta's stock
# hello_world isn't on every WhatsApp Business account), filled with these
# obviously-test values, never a real debtor's data.
TEST_PREFERENCE = (("estate", "INTRO"), ("school", "INTRO"))
TEST_VALUES = {
    "debtor_first_name": "Test", "client_name": "Waterline test message", "description": "Test message, please ignore",
    "balance": "₦0.00", "link": "https://waterline.ng", "instalment_amount": "₦0.00", "discount_line": "Test",
}
NO_TEST_TEMPLATE = ("No approved WhatsApp template yet, so a test can't be sent. Press Submit templates, then "
                    "Refresh status, and try again when at least one shows APPROVED.")
# Meta's sandbox numbers: only numbers on their allowed list can receive messages.
KNOWN_TEST_PHONE_IDS = {"1335405489665397"}
BILLING_ERROR = 131042  # the WhatsApp Business account has no working payment method
NOT_ON_META = "NOT_ON_META"
NOT_ON_META_REASON = "Not found on WhatsApp (deleted or never created)"
PICK_LANGUAGES = ("en", "en_GB", "en_US")  # preference when a name exists in several languages

EXAMPLES = {
    "debtor_first_name": "Adaeze", "client_name": "Greenfield Academy", "description": "School fees, 2nd term 2025/26",
    "balance": "₦150,000.00", "link": "https://waterline.ng/collections/p/Xk2v9QpL7mN3", "instalment_amount": "₦50,000.00",
    "due_date": "20/11/2026", "discount_line": "Pay ₦135,000.00 in full by 30/11/2026 and save ₦15,000.00.",
}


class WhatsAppError(Exception):
    def __init__(self, message: str, code: int | None = None):
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------- settings


def _row(db: Session) -> Channel | None:
    return db.get(Channel, KEY)


def stored(db: Session) -> dict:
    row = _row(db)
    return json.loads(row.settings) if row and row.settings else {}


def config(db: Session) -> dict | None:
    s = {**DEFAULTS, **stored(db)}
    if not (s.get("access_token") and s.get("phone_number_id")):
        return None
    return s


def connected(db: Session) -> bool:
    return config(db) is not None


def webhook_url(request_base: str | None = None, path: str = "/collections/whatsapp/webhook") -> str:
    """The callback URL to paste into Meta. Uses COLLECTIONS_API_BASE_URL,
    or, if that's still the local default, the host this request came in on
    (always https: Meta refuses plain http)."""
    from app.config import get_settings

    base = get_settings().collections_api_base_url.rstrip("/")
    if "localhost" in base and request_base and "localhost" not in request_base and "127.0.0.1" not in request_base:
        base = "https://" + request_base.split("://", 1)[-1].rstrip("/")
    return base + path


def state(db: Session) -> dict:
    """Non-secret bookkeeping in cl_channel.state (e.g. a Meta billing block)."""
    row = _row(db)
    try:
        return json.loads(row.state) if row and row.state else {}
    except ValueError:
        return {}


def _merge_state(db: Session, **changes) -> None:
    """Merge into cl_channel.state; a value of None removes that key."""
    row = _row(db)
    if row is None:
        return
    current = state(db)
    for k, v in changes.items():
        if v is None:
            current.pop(k, None)
        else:
            current[k] = v
    row.state = json.dumps(current, default=str)


def number_mode(s: dict) -> str:
    """"test" for Meta's sandbox number, "live" for a real one, "unknown"
    until Save and check has asked Meta about the number."""
    digits = re.sub(r"\D", "", s.get("display_number") or "")
    if digits.startswith("1555") or (s.get("phone_number_id") or "") in KNOWN_TEST_PHONE_IDS:
        return "test"
    return "live" if digits else "unknown"


def public_settings(db: Session, request_base: str | None = None) -> dict:
    s = {**DEFAULTS, **stored(db)}
    st = state(db)
    return {
        "number_mode": number_mode(s), "billing_blocked_at": st.get("billing_blocked_at"),
        "phone_number_id": s.get("phone_number_id") or "", "waba_id": s.get("waba_id") or "",
        "app_id": s.get("app_id") or "", "api_version": s["api_version"], "display_number": s.get("display_number"), "verified_name": s.get("verified_name"),
        "quality_rating": s.get("quality_rating"), "has_token": bool(s.get("access_token")),
        "has_app_secret": bool(s.get("app_secret")), "verify_token": s.get("verify_token") or "",
        "webhook_url": webhook_url(request_base), "connected": connected(db), "last_webhook_at": s.get("last_webhook_at"),
    }


def _save(db: Session, data: dict, actor_id: str | None = None) -> None:
    row = _row(db)
    if row is None:
        row = Channel(key=KEY)
        db.add(row)
        db.flush()  # so a second lookup in the same request finds it
    row.settings = json.dumps(data)
    if actor_id:
        row.updated_by = actor_id


SECRET_LABELS = {"access_token": "access token", "app_secret": "app secret"}
ID_LABELS = {"phone_number_id": "phone number ID", "waba_id": "WhatsApp Business account ID", "app_id": "app ID"}


def _clean_secret(value: str, label: str) -> str:
    """Tokens and app secrets are plain ASCII with no spaces. Copying them
    from Meta, email or a notes app can add line breaks, spaces or invisible
    characters (dropped here), or a "…" from a shortened display (refused:
    the value is incomplete). Without this, sending the token in an HTTP
    header fails outside our error handling."""
    cleaned = "".join(ch for ch in value if not (ch.isspace() or unicodedata.category(ch) == "Cf"))
    if not cleaned.isascii() or not cleaned.isprintable():
        raise WhatsAppError(f"The {label} contains characters that can't be part of it (for example \"…\" from a "
                            "shortened copy). Copy the full value from Meta again and paste it in.")
    return cleaned


def save_settings(db: Session, data: dict, actor_id: str) -> None:
    """Raises WhatsAppError (nothing saved) if a value can't be valid."""
    s = stored(db)
    for k in ("phone_number_id", "waba_id", "app_id", "api_version"):
        if data.get(k) is not None:
            value = re.sub(r"\s", "", str(data[k]))[:64]
            if k in ID_LABELS and value and not (value.isascii() and value.isdigit()):
                raise WhatsAppError(f"The {ID_LABELS[k]} should be digits only, as shown in Meta's API Setup.")
            s[k] = value
    for k in ("access_token", "app_secret"):  # blank keeps the saved one
        if data.get(k):
            s[k] = _clean_secret(str(data[k]), SECRET_LABELS[k])
    s.setdefault("verify_token", secrets.token_urlsafe(24))
    _save(db, s, actor_id)


def refresh_number(db: Session) -> dict:
    """Ask Meta about the phone number: proves the token and IDs work."""
    cfg = config(db)
    if cfg is None:
        raise WhatsAppError("Enter the phone number ID and access token first.")
    info = _call(cfg, "GET", f"/{cfg['phone_number_id']}?fields=display_phone_number,verified_name,quality_rating")
    s = stored(db)
    s.update(display_number=info.get("display_phone_number"), verified_name=info.get("verified_name"),
             quality_rating=info.get("quality_rating"))
    _save(db, s)
    return info


def note_webhook(db: Session) -> None:
    s = stored(db)
    if s:
        s["last_webhook_at"] = utcnow().isoformat()
        _save(db, s)


# ---------------------------------------------------------------- HTTP


def _call(cfg: dict, method: str, path: str, payload: dict | None = None) -> dict:
    url = f"{GRAPH}/{cfg['api_version']}{path}"
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {cfg['access_token']}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        try:
            err = json.loads(exc.read().decode()).get("error", {})
        except Exception:
            err = {}
        detail = (err.get("error_data") or {}).get("details") or err.get("error_user_msg") or err.get("message") or str(exc)
        raise WhatsAppError(_friendly(err.get("code"), detail), err.get("code")) from exc
    except urllib.error.URLError as exc:
        raise WhatsAppError(f"Couldn't reach WhatsApp: {exc.reason}") from exc
    except (TimeoutError, OSError, http.client.HTTPException) as exc:
        # Read timeouts, dropped or reset connections: urllib doesn't wrap
        # these in URLError once the connection is open.
        raise WhatsAppError(f"Couldn't reach WhatsApp ({type(exc).__name__}). Try again in a minute.") from exc
    except ValueError:
        # http.client refuses header/URL values it can't send (line breaks,
        # non-ASCII). Its message quotes the value, i.e. the token, so it is
        # deliberately not passed on.
        raise WhatsAppError("The saved access token or IDs contain characters that can't be sent to WhatsApp. "
                            "Paste them in again under Channels.") from None
    try:
        return json.loads(raw.decode() or "{}")
    except ValueError as exc:
        raise WhatsAppError("WhatsApp sent back a reply we couldn't read. Try again in a minute.") from exc


def _call_bytes(cfg: dict, path: str, data: bytes, headers: dict) -> dict:
    """A POST with a raw (non-JSON) body: media uploads. Same error handling
    as _call; headers are added to the Bearer token unless they set their own
    Authorization (the Resumable Upload API wants "OAuth <token>")."""
    url = f"{GRAPH}/{cfg['api_version']}{path}"
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Authorization": f"Bearer {cfg['access_token']}", **headers})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        try:
            err = json.loads(exc.read().decode()).get("error", {})
        except Exception:
            err = {}
        detail = (err.get("error_data") or {}).get("details") or err.get("error_user_msg") or err.get("message") or str(exc)
        raise WhatsAppError(_friendly(err.get("code"), detail), err.get("code")) from exc
    except urllib.error.URLError as exc:
        raise WhatsAppError(f"Couldn't reach WhatsApp: {exc.reason}") from exc
    except (TimeoutError, OSError, http.client.HTTPException) as exc:
        raise WhatsAppError(f"Couldn't reach WhatsApp ({type(exc).__name__}). Try again in a minute.") from exc
    except ValueError:
        raise WhatsAppError("The saved access token or IDs contain characters that can't be sent to WhatsApp. "
                            "Paste them in again under Channels.") from None
    try:
        return json.loads(raw.decode() or "{}")
    except ValueError as exc:
        raise WhatsAppError("WhatsApp sent back a reply we couldn't read. Try again in a minute.") from exc


def upload_media(db: Session, data: bytes, filename: str, mime: str = "application/pdf") -> str:
    """Upload a file for sending; returns WhatsApp's media id (kept by Meta for 30 days)."""
    cfg = config(db)
    if cfg is None:
        raise WhatsAppError("WhatsApp isn't connected yet.")
    boundary = "wl" + secrets.token_hex(12)
    safe_name = re.sub(r'[^A-Za-z0-9._-]', "-", filename) or "document.pdf"
    parts = []
    for name, value in (("messaging_product", "whatsapp"), ("type", mime)):
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{safe_name}"\r\n'
                 f'Content-Type: {mime}\r\n\r\n'.encode() + data + b"\r\n")
    parts.append(f"--{boundary}--\r\n".encode())
    res = _call_bytes(cfg, f"/{cfg['phone_number_id']}/media", b"".join(parts),
                      {"Content-Type": f"multipart/form-data; boundary={boundary}"})
    if not res.get("id"):
        raise WhatsAppError("WhatsApp didn't return a media id for the document.")
    return res["id"]


NEEDS_APP_ID = ("Add the Meta app ID under Channels (the App ID shown at the top of the Waterline app's dashboard in "
                "Meta for Developers) and press Submit templates again: WhatsApp needs it to receive the sample "
                "document for a template with a document header.")


def upload_sample(cfg: dict, data: bytes, filename: str, mime: str = "application/pdf") -> str:
    """The Resumable Upload API: a sample file for a template submission.
    Returns the header handle Meta asks for in the template's example."""
    app_id = cfg.get("app_id")
    if not app_id:
        raise WhatsAppError(NEEDS_APP_ID)
    from urllib.parse import urlencode

    query = urlencode({"file_name": filename, "file_length": len(data), "file_type": mime})
    session = _call(cfg, "POST", f"/{app_id}/uploads?{query}")
    upload_id = session.get("id")
    if not upload_id:
        raise WhatsAppError("WhatsApp didn't start the sample upload.")
    res = _call_bytes(cfg, f"/{upload_id}", data, {"Authorization": f"OAuth {cfg['access_token']}", "file_offset": "0"})
    if not res.get("h"):
        raise WhatsAppError("WhatsApp didn't return a handle for the sample document.")
    return res["h"]


def _friendly(code, detail: str) -> str:
    hints = {
        190: "The access token is invalid or expired. Generate a permanent system-user token and save it under Channels.",
        131030: "This number isn't on the test number's allowed list. Add it under API Setup in Meta, or wait for the real number.",
        131047: "More than 24 hours have passed since they last messaged, so only an approved template can be sent.",
        131026: "WhatsApp couldn't deliver to this number (it may not be on WhatsApp).",
        132001: ("WhatsApp doesn't have this template in this language (or it isn't approved yet). "
                 "Press Refresh status under Channels and check it shows APPROVED."),
        131042: ("WhatsApp refused to send because the WhatsApp Business account has no working payment method "
                 "(Meta billing). Richard needs to fix billing in Meta Business Suite → Billing & payments. "
                 "Nothing was sent."),
        131049: "Meta limited marketing messages to this person for now, so it wasn't delivered. Try again in a few days.",
        131056: "Too many messages to this number in a short time. Try again later.",
    }
    return hints.get(code, detail)


# ---------------------------------------------------------------- phone helpers


def to_e164(raw: str) -> str:
    digits = re.sub(r"\D", "", raw or "")
    return "+" + digits


def phone_index(phone: str) -> str:
    return crypto.blind_index(to_e164(phone))


# ---------------------------------------------------------------- templates


def _meta_name(segment: str, key: str, version: int, variant: str) -> str:
    return f"wl_{segment}_{key.lower()}_v{version}" + (f"_{variant}" if variant else "")


def _body_for(body: str, variant: str) -> str:
    if variant == "nd":
        body = re.sub(r"\s*{{\s*discount_line\s*}}\s*", " ", body)
    return re.sub(r"\s{2,}", " ", body).strip()


# Internal templates: messages to our own team, not to debtors or prospects.
# They aren't tied to a client segment and their wording lives here, not in
# cl_message_template. Only numbers in the matching Config list may get them
# (enforced in _send).
INTERNAL = "internal"
LEADS_DIGEST = {
    "segment": INTERNAL, "key": "leads_digest", "version": 1, "variant": "",
    "body": ("Waterline Collections daily leads digest for {{digest_date}}.\n\n"
             "New prospects added today: {{lead_count}}\n\n"
             "{{lead_list}}\n\n"
             "Open the ops console (Prospects) to follow up. This is an internal team update."),
}
INTERNAL_TEMPLATES = (LEADS_DIGEST,)
# Who may receive each internal template: the Config key holding the list.
INTERNAL_RECIPIENT_KEYS = {"leads_digest": "leads_digest_recipients"}
EXAMPLES.update({
    "digest_date": "12/11/2026", "lead_count": "2",
    "lead_list": "1) Greenfield Academy, Lekki, +2348031234567. Why: 900 pupils, fee arrears every term. "
                 "2) Palm Court Estate, Ikeja, +2348091234567. Why: 300 units, service-charge backlog.",
})


def leads_digest_name() -> str:
    return _meta_name(LEADS_DIGEST["segment"], LEADS_DIGEST["key"], LEADS_DIGEST["version"], LEADS_DIGEST["variant"])


def wanted_templates(db: Session) -> list[tuple[MessageTemplate, str]]:
    """Active templates of live segments, plus the no-discount variant."""
    live = [k for k in segments.SEGMENTS if segments.status(db, k) == "live"]
    for k in live:
        templates.ensure_defaults(db, k)
    rows = db.execute(select(MessageTemplate).where(MessageTemplate.segment.in_(live), MessageTemplate.language == "en",
                                                    MessageTemplate.is_active.is_(True))).scalars().all()
    out = []
    for t in rows:
        out.append((t, ""))
        if "discount_line" in t.body:
            out.append((t, "nd"))
    return out


def _wanted_specs(db: Session) -> list[dict]:
    """Everything that should exist on Meta: segment templates (and their
    no-discount variants) plus our internal templates."""
    specs = [{"segment": t.segment, "key": t.key, "version": t.version, "variant": variant,
              "body": _body_for(t.body, variant)} for t, variant in wanted_templates(db)]
    specs += [dict(t) for t in INTERNAL_TEMPLATES]
    specs += _prospect_specs()
    return specs


def _prospect_specs() -> list[dict]:
    from app.collections import prospects  # prospects imports this module

    return prospects.wa_template_specs()


def _header_sample(db: Session, spec: dict) -> tuple[str, bytes]:
    """The sample PDF for a document-header template: the segment's pack with
    a placeholder organisation name (no real prospect in it)."""
    from app.collections import sales_docs

    return sales_docs.sample_pdf(db, spec["sample_segment"])


def fill(body: str, values: dict) -> str:
    """A template's text with its {{named}} variables filled in (as the person sees it)."""
    return re.sub(r"{{\s*(\w+)\s*}}", lambda m: str(values.get(m.group(1)) or "").strip() or "-", body)


def template_rows(db: Session) -> list[dict]:
    have = {(r.segment, r.key, r.version, r.variant): r for r in db.execute(select(WaTemplate)).scalars()}
    out = []
    for t in _wanted_specs(db):
        r = have.get((t["segment"], t["key"], t["version"], t["variant"]))
        out.append({"segment": t["segment"], "key": t["key"], "version": t["version"], "variant": t["variant"],
                    "name": _meta_name(t["segment"], t["key"], t["version"], t["variant"]),
                    "status": r.status if r else "NOT_SUBMITTED", "reason": r.reason if r else None,
                    "language": (r.language if r else None) or None})
    return sorted(out, key=lambda x: (x["segment"] == INTERNAL, x["segment"].startswith("prospect_"), x["segment"],
                                      x["key"], x["variant"]))


MARKETING_KEYS = {"PLAN_OFFER"}  # everything else is UTILITY


def _category(spec: dict) -> str:
    if spec.get("category"):
        return spec["category"]
    return "MARKETING" if spec["key"] in MARKETING_KEYS else "UTILITY"


MAX_TEMPLATE_PAGES = 10


def _next_path(next_url: str | None) -> str | None:
    """Meta's paging.next is a full Graph URL; _call wants the part after the version."""
    if not next_url:
        return None
    from urllib.parse import urlsplit

    parts = urlsplit(next_url)
    if parts.netloc and parts.netloc != urlsplit(GRAPH).netloc:
        return None  # only ever follow Graph API links
    path = re.sub(r"^/v\d+(\.\d+)?(?=/)", "", parts.path)
    return path + (f"?{parts.query}" if parts.query else "")


def _meta_templates(cfg: dict) -> dict[str, list[dict]]:
    """Every template on the WhatsApp Business account, by name. A name can
    exist in more than one language, so each maps to a list."""
    out: dict[str, list[dict]] = {}
    path = f"/{cfg['waba_id']}/message_templates?fields=name,status,rejected_reason,id,language,category&limit=250"
    for _ in range(MAX_TEMPLATE_PAGES):
        res = _call(cfg, "GET", path)
        for t in res.get("data") or []:
            if t.get("name"):
                out.setdefault(t["name"], []).append(t)
        path = _next_path((res.get("paging") or {}).get("next"))
        if not path or not res.get("data"):
            break
    return out


def _pick(ts: list[dict]) -> dict:
    """The one to use when a name exists in several languages: approved
    first, then en, en_GB, en_US, then whatever came first."""
    def rank(t: dict) -> tuple:
        lang = t.get("language") or ""
        return ((t.get("status") or "").upper() != "APPROVED",
                PICK_LANGUAGES.index(lang) if lang in PICK_LANGUAGES else len(PICK_LANGUAGES))
    return min(ts, key=rank)  # min is stable: ties keep Meta's order


def _reason(t: dict) -> str | None:
    return t.get("rejected_reason") if t.get("rejected_reason") not in (None, "NONE") else None


def _apply_meta(row: WaTemplate, t: dict) -> None:
    row.status = (t.get("status") or "").upper() or row.status
    row.reason, row.meta_id = _reason(t), t.get("id") or row.meta_id
    row.language = t.get("language") or row.language


VAR_RE = re.compile(r"{{\s*(\w+)\s*}}")
DEFAULT_EXAMPLE = "Example"
# Rows Submit templates may POST: never created on Meta, or gone from it.
SUBMITTABLE = ("NOT_SUBMITTED", "ERROR", NOT_ON_META)
REJECTED_HINT = ("Meta rejected this name and won't take a new submission with the same name. Edit it in "
                 "WhatsApp Manager, or delete it there, press Refresh status, then Submit templates.")


def template_body_component(spec: dict) -> dict:
    """The BODY component for a template spec. Every {{variable}} gets a
    named example (the spec's own, then EXAMPLES, then a safe default), one
    per variable in order of first appearance. A variable used twice is
    refused: Meta counts each placeholder but takes one example per name, so
    it rejects the template ("BODY is missing expected field(s) (example)")."""
    found = VAR_RE.findall(spec["body"])
    params = list(dict.fromkeys(found))
    repeated = [p for p in params if found.count(p) > 1]
    if repeated:
        raise WhatsAppError("{{" + repeated[0] + "}} appears more than once in the text. WhatsApp needs each "
                            "variable once, so this template can't be submitted as it is.")
    component = {"type": "BODY", "text": VAR_RE.sub(r"{{\1}}", spec["body"])}
    if params:
        sources = (spec.get("examples") or {}, EXAMPLES, {p: DEFAULT_EXAMPLE for p in params})
        named = []
        for p in params:
            value = next((str(src[p]).strip() for src in sources if str(src.get(p) or "").strip()), "")
            if not value:
                raise WhatsAppError(f"No example value for {{{{{p}}}}}, so WhatsApp would refuse the template.")
            named.append({"param_name": p, "example": value})
        component["example"] = {"body_text_named_params": named}
    return component


def build_template_payload(cfg: dict, spec: dict, name: str, category: str, header_handle: str | None = None) -> dict:
    """What Submit templates POSTs to /<waba>/message_templates. Pure: no
    database, no network. A DOCUMENT header needs the sample's upload handle."""
    components = [template_body_component(spec)]
    if spec.get("header") == "DOCUMENT":
        if not header_handle:
            raise WhatsAppError("A template with a document header needs its sample document uploaded first.")
        components.insert(0, {"type": "HEADER", "format": "DOCUMENT", "example": {"header_handle": [header_handle]}})
    return {"name": name, "language": cfg["language"], "category": category, "parameter_format": "NAMED",
            "components": components}


def payload_shape(payload: dict) -> str:
    """What was sent, for a rejection's reason: component types and variable
    names only, never values."""
    parts = []
    for c in payload.get("components") or []:
        if c.get("type") == "BODY":
            named = (c.get("example") or {}).get("body_text_named_params") or []
            parts.append("BODY with examples for " + ", ".join(e["param_name"] for e in named) if named
                         else "BODY without examples")
        else:
            label = c.get("type", "?") + (f" ({c['format']})" if c.get("format") else "")
            parts.append(label + (" with sample" if (c.get("example") or {}).get("header_handle") else ""))
    return "Sent: " + "; ".join(parts) + "."


def _new_row(db: Session, spec: dict, name: str) -> WaTemplate:
    row = WaTemplate(segment=spec["segment"], key=spec["key"], version=spec["version"], variant=spec["variant"],
                     meta_name=name)
    db.add(row)
    return row


def submit_templates(db: Session) -> dict:
    """Submit only what isn't on Meta. Rows already there (APPROVED, PENDING,
    IN_APPEAL, PAUSED and so on) are left alone; a REJECTED name can't be
    POSTed again (Meta refuses an existing name), so its reason says what to
    do instead. A name Meta already has is linked, never POSTed."""
    cfg = config(db)
    if cfg is None or not cfg.get("waba_id"):
        raise WhatsAppError("Save the WhatsApp Business account ID and access token first.")
    have = {(r.segment, r.key, r.version, r.variant): r for r in db.execute(select(WaTemplate)).scalars()}
    submitted, linked, skipped, errors = 0, 0, 0, []
    on_meta = None  # fetched once, only if something needs submitting
    for t in _wanted_specs(db):
        segment, key, version, variant = t["segment"], t["key"], t["version"], t["variant"]
        row = have.get((segment, key, version, variant))
        if row is not None and row.status not in SUBMITTABLE:
            if row.status == "REJECTED" and REJECTED_HINT not in (row.reason or ""):
                row.reason = ((row.reason + ". ") if row.reason else "") + REJECTED_HINT
            skipped += 1
            continue
        name = _meta_name(segment, key, version, variant)
        if t.get("header") == "DOCUMENT" and not cfg.get("app_id"):
            # can't upload the sample document without the app ID: say so, call nothing
            row = row or _new_row(db, t, name)
            row.status, row.reason = "ERROR", NEEDS_APP_ID
            errors.append(f"{name}: {NEEDS_APP_ID}")
            continue
        if on_meta is None:
            on_meta = _meta_templates(cfg)
        if name in on_meta:  # already on Meta (e.g. made in WhatsApp Manager): link it, don't POST again
            row = row or _new_row(db, t, name)
            _apply_meta(row, _pick(on_meta[name]))
            linked += 1
            continue
        row = row or _new_row(db, t, name)
        payload = None
        try:
            template_body_component(t)  # checked before uploading anything
            handle = None
            if t.get("header") == "DOCUMENT":
                sample_name, sample = _header_sample(db, t)
                handle = upload_sample(cfg, sample, sample_name)
            payload = build_template_payload(cfg, t, name, _category(t), handle)
            res = _call(cfg, "POST", f"/{cfg['waba_id']}/message_templates", payload)
            row.meta_id, row.status, row.reason = res.get("id"), (res.get("status") or "PENDING").upper(), None
            row.language = cfg["language"]
            row.submitted_at = utcnow()
            submitted += 1
        except WhatsAppError as exc:
            reason = str(exc)[:600]
            if payload is not None:  # Meta refused the template itself: keep what we sent, for diagnosis
                reason += " " + payload_shape(payload)
            row.status, row.reason = "ERROR", reason[:1000]
            errors.append(f"{name}: {exc}")
    db.flush()
    return {"submitted": submitted, "linked": linked, "skipped": skipped, "errors": errors}


def sync_templates(db: Session) -> dict:
    cfg = config(db)
    if cfg is None or not cfg.get("waba_id"):
        raise WhatsAppError("Save the WhatsApp Business account ID and access token first.")
    on_meta = _meta_templates(cfg)
    rows = list(db.execute(select(WaTemplate)).scalars())
    have = {(r.segment, r.key, r.version, r.variant) for r in rows}
    names = {r.meta_name for r in rows}
    updated = imported = missing = 0
    for row in rows:
        ts = on_meta.get(row.meta_name)
        if not ts:
            # Meta deleted it (or it never got there). A failed or never-sent
            # submission keeps its own status and reason: both can be submitted.
            if row.status not in (NOT_ON_META, "NOT_SUBMITTED", "ERROR"):
                row.status, row.reason = NOT_ON_META, NOT_ON_META_REASON
                missing += 1
            continue
        t = _pick(ts)
        status, reason, language = (t.get("status") or "").upper(), _reason(t), t.get("language")
        if status and (status != row.status or reason != row.reason or (language and language != row.language)):
            _apply_meta(row, t)
            updated += 1
    # Templates we use that were made on Meta (e.g. by hand in WhatsApp
    # Manager) but have no row yet: import them. Others (hello_world) are ignored.
    for spec in _wanted_specs(db):
        ident = (spec["segment"], spec["key"], spec["version"], spec["variant"])
        name = _meta_name(*ident)
        if ident in have or name in names or not on_meta.get(name):
            continue
        t = _pick(on_meta[name])
        row = WaTemplate(segment=spec["segment"], key=spec["key"], version=spec["version"], variant=spec["variant"],
                         meta_name=name)
        _apply_meta(row, t)
        db.add(row)
        have.add(ident)
        names.add(name)
        imported += 1
    db.flush()
    return {"updated": updated, "imported": imported, "missing": missing}


def approved_template(db: Session, segment: str, key: str, version: int, variant: str) -> WaTemplate | None:
    return db.execute(select(WaTemplate).where(
        WaTemplate.segment == segment, WaTemplate.key == key, WaTemplate.version == version,
        WaTemplate.variant == variant, WaTemplate.status == "APPROVED")).scalar_one_or_none()


def approved_set(db: Session) -> set[tuple]:
    return {(r.segment, r.key, r.version, r.variant) for r in db.execute(
        select(WaTemplate).where(WaTemplate.status == "APPROVED")).scalars()}


def variant_for(values: dict) -> str:
    return "nd" if "discount_line" in values and not (values.get("discount_line") or "").strip() else ""


# ---------------------------------------------------------------- sending


def _record(db: Session, *, to: str, kind: str, body: str, template_name: str | None, wamid: str | None,
            status: str, error: str | None = None, **links) -> WaMessage:
    row = WaMessage(to_phone=to, to_index=phone_index(to), kind=kind, body=body, template_name=template_name,
                    wamid=wamid, status=status, error=error, status_at=utcnow(), created_at=utcnow(), **links)
    db.add(row)
    db.flush()
    return row


def _send(db: Session, cfg: dict, to: str, payload: dict, *, kind: str, body: str, template_name: str | None,
          **links) -> WaMessage:
    to = to_e164(to)
    _check_internal_recipient(db, to, template_name)
    payload = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to.lstrip("+"), **payload}
    try:
        res = _call(cfg, "POST", f"/{cfg['phone_number_id']}/messages", payload)
    except WhatsAppError as exc:
        exc.wa_message = _record(db, to=to, kind=kind, body=body, template_name=template_name, wamid=None,
                                 status="failed", error=str(exc)[:500], **links)
        if exc.code == BILLING_ERROR:
            _note_billing_blocked(db)
        raise
    if state(db).get("billing_blocked_at"):
        _merge_state(db, billing_blocked_at=None, billing_error_code=None)  # sending works again
    wamid = ((res.get("messages") or [{}])[0]).get("id")
    return _record(db, to=to, kind=kind, body=body, template_name=template_name, wamid=wamid, status="sent", **links)


def _note_billing_blocked(db: Session) -> None:
    """Meta refused a send for lack of billing: Channels shows a red banner
    until a send goes through again."""
    _merge_state(db, billing_blocked_at=utcnow().isoformat(), billing_error_code=BILLING_ERROR)


def _check_internal_recipient(db: Session, to: str, template_name: str | None) -> None:
    """Internal templates (team digests) only ever go to the numbers in their
    Config recipient list; anything else is refused before calling Meta."""
    prefix = f"wl_{INTERNAL}_"
    if not (template_name or "").startswith(prefix):
        return
    from app.collections import settings_store

    key = next((v for k, v in INTERNAL_RECIPIENT_KEYS.items() if template_name.startswith(prefix + k + "_v")), None)
    allowed = {to_e164(n) for n in (settings_store.get(db, key) or [])} if key else set()
    if to not in allowed:
        raise WhatsAppError("That number isn't on the internal recipient list, so nothing was sent.")


def send_template(db: Session, to: str, tpl: WaTemplate, values: dict, *, body: str, header: dict | None = None,
                  **links) -> WaMessage:
    """header: a document header parameter, e.g. {"type": "document", "document": {"id": media_id, "filename": ...}}."""
    cfg = config(db)
    if cfg is None:
        raise WhatsAppError("WhatsApp isn't connected yet.")
    params = list(dict.fromkeys(re.findall(r"{{\s*(\w+)\s*}}", _template_text(db, tpl))))
    components = []
    if params:
        components = [{"type": "body", "parameters": [
            {"type": "text", "parameter_name": p, "text": (str(values.get(p) or "").strip() or "-")} for p in params]}]
    if header:
        components.insert(0, {"type": "header", "parameters": [header]})
    language = tpl.language or cfg["language"]  # the language Meta has this template in
    payload = {"type": "template", "template": {"name": tpl.meta_name, "language": {"code": language},
                                                "components": components}}
    return _send(db, cfg, to, payload, kind="template", body=body, template_name=tpl.meta_name, **links)


def _template_text(db: Session, tpl: WaTemplate) -> str:
    if tpl.segment.startswith("prospect_"):
        spec = next((t for t in _prospect_specs() if (t["segment"], t["key"], t["version"], t["variant"])
                     == (tpl.segment, tpl.key, tpl.version, tpl.variant)), None)
        return spec["body"] if spec else ""
    if tpl.segment == INTERNAL:
        spec = next((t for t in INTERNAL_TEMPLATES if (t["key"], t["version"], t["variant"])
                     == (tpl.key, tpl.version, tpl.variant)), None)
        return spec["body"] if spec else ""
    row = db.execute(select(MessageTemplate).where(
        MessageTemplate.segment == tpl.segment, MessageTemplate.key == tpl.key, MessageTemplate.version == tpl.version,
        MessageTemplate.language == "en")).scalars().first()
    return _body_for(row.body, tpl.variant) if row else ""


def send_text(db: Session, to: str, body: str, **links) -> WaMessage:
    cfg = config(db)
    if cfg is None:
        raise WhatsAppError("WhatsApp isn't connected yet.")
    payload = {"type": "text", "text": {"preview_url": False, "body": body}}
    return _send(db, cfg, to, payload, kind="text", body=body, template_name=None, **links)


def send_document(db: Session, to: str, media_id: str, filename: str, caption: str, **links) -> WaMessage:
    """A document with a caption: only inside the 24-hour window, like free text."""
    cfg = config(db)
    if cfg is None:
        raise WhatsAppError("WhatsApp isn't connected yet.")
    payload = {"type": "document", "document": {"id": media_id, "filename": filename, "caption": caption}}
    return _send(db, cfg, to, payload, kind="document", body=caption, template_name=None, **links)


def pick_test_template(db: Session) -> tuple[WaTemplate, str] | None:
    """The APPROVED template "Send a test" uses, with its text: the estate
    intro, then the school intro, then any other approved debtor template
    (not internal, not prospect, no variant). None if none is approved."""
    rows = db.execute(select(WaTemplate).where(WaTemplate.status == "APPROVED", WaTemplate.variant == "")).scalars().all()
    rows = [r for r in rows if r.segment != INTERNAL and not r.segment.startswith("prospect_")]
    preferred = {pair: i for i, pair in enumerate(TEST_PREFERENCE)}
    rows.sort(key=lambda r: (preferred.get((r.segment, r.key), len(preferred)), -r.version, r.segment, r.key))
    for r in rows:
        text = _template_text(db, r)
        if text:  # we know its wording, so we know its variables
            return r, text
    return None


def normalise_test_number(raw: str) -> str:
    """The number typed for a test, in E.164: a Nigerian number typed
    locally (0803…) gets +234; anything else is taken as typed."""
    from app.collections.phone import normalise_phone

    try:
        return normalise_phone(raw)
    except ValueError:
        return to_e164(raw)


def send_test(db: Session, to: str) -> WaMessage:
    """Sends an approved template of ours, filled with test values, to the
    number the Admin typed. Raises WhatsAppError naming the template on failure."""
    cfg = config(db)
    if cfg is None:
        raise WhatsAppError("Save the phone number ID and access token first.")
    picked = pick_test_template(db)
    if picked is None:
        raise WhatsAppError(NO_TEST_TEMPLATE)
    tpl, text = picked
    values = {p: TEST_VALUES.get(p, "Test") for p in dict.fromkeys(VAR_RE.findall(text))}
    try:
        return send_template(db, normalise_test_number(to), tpl, values, body="Test: " + fill(text, values))
    except WhatsAppError as exc:
        err = WhatsAppError(f"Test failed using {tpl.meta_name}: {exc}", exc.code)
        err.wa_message = getattr(exc, "wa_message", None)
        raise err from exc


def window_until(db: Session, phone: str) -> datetime | None:
    """When the free-text window closes for this number (None if closed)."""
    last = db.execute(select(func.max(InboundMessage.received_at)).where(
        InboundMessage.channel == "WhatsApp", InboundMessage.from_index == phone_index(phone))).scalar_one()
    if last is None:
        return None
    until = last + WINDOW
    return until if until > utcnow() else None


# ---------------------------------------------------------------- webhooks


def signature_ok(app_secret: str | None, raw: bytes, header: str | None) -> bool:
    if not app_secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header[7:])


def handle_webhook(db: Session, payload: dict) -> dict:
    counts = {"messages": 0, "statuses": 0}
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            names = {c.get("wa_id"): (c.get("profile") or {}).get("name") for c in value.get("contacts") or []}
            for msg in value.get("messages") or []:
                with db.begin_nested():
                    if _incoming(db, msg, names.get(msg.get("from"))) is not None:
                        counts["messages"] += 1
            for st in value.get("statuses") or []:
                if _status(db, st):
                    counts["statuses"] += 1
    note_webhook(db)
    db.flush()
    return counts


def _text_of(msg: dict) -> str:
    t = msg.get("type")
    if t == "text":
        return (msg.get("text") or {}).get("body") or ""
    if t == "button":
        return (msg.get("button") or {}).get("text") or ""
    if t == "interactive":
        i = msg.get("interactive") or {}
        return ((i.get("button_reply") or i.get("list_reply") or {}).get("title")) or "[interactive reply]"
    if t in ("image", "document", "audio", "video", "sticker"):
        media = msg.get(t) or {}
        caption = media.get("caption") or media.get("filename") or ""
        return f"[{t} received{': ' + caption if caption else ''}. Files aren't shown in the portal yet.]"
    if t == "location":
        return "[location shared]"
    return f"[{t or 'unknown'} message]"


def _match(db: Session, phone: str) -> tuple[str | None, str | None, str | None]:
    idx = phone_index(phone)
    last = db.execute(select(WaMessage).where(WaMessage.to_index == idx).order_by(WaMessage.created_at.desc()).limit(1)
                      ).scalar_one_or_none()
    if last is not None:
        if last.account_id:
            return "account", last.account_id, last.client_id
        if last.prospect_id:
            return "prospect", last.prospect_id, None
    account = db.execute(select(DebtorAccount).where(DebtorAccount.phone_index == idx)
                         .order_by(DebtorAccount.last_contacted_at.desc().nullslast(), DebtorAccount.created_at.desc())
                         .limit(1)).scalar_one_or_none()
    if account is not None:
        return "account", account.id, account.client_id
    prospect = db.execute(select(Prospect).where(Prospect.phone == phone).limit(1)).scalar_one_or_none()
    if prospect is not None:
        return "prospect", prospect.id, None
    return None, None, None


def _incoming(db: Session, msg: dict, name: str | None) -> InboundMessage | None:
    wamid = msg.get("id")
    if not wamid or db.execute(select(InboundMessage.id).where(InboundMessage.message_id == wamid)).first():
        return None
    phone = to_e164(msg.get("from") or "")
    if len(phone) < 8:
        return None
    try:
        received = datetime.fromtimestamp(int(msg.get("timestamp")), tz=timezone.utc)
    except (TypeError, ValueError):
        received = utcnow()
    party_type, party_id, client_id = _match(db, phone)
    reply_to = (msg.get("context") or {}).get("id")
    row = InboundMessage(channel="WhatsApp", from_address=phone, from_index=phone_index(phone), from_name=name,
                         subject=None, body=_text_of(msg)[:mailbox.MAX_BODY] or "(empty)", message_id=wamid[:255],
                         in_reply_to=(reply_to or None) and reply_to[:255], party_type=party_type, party_id=party_id,
                         client_id=client_id, received_at=received)
    db.add(row)
    if party_type == "account":
        mailbox._debtor_reply(db, row, party_id)
    elif party_type == "prospect":
        p = db.get(Prospect, party_id)
        if p is not None:
            db.add(ProspectTouch(prospect_id=p.id, channel="Reply", body=row.body[:4000], status="Logged"))
            if mailbox.is_no_thanks(row.body):
                p.status = "Do not contact"
                row.auto_action, row.handled_at = "do_not_contact", utcnow()
            elif p.status in ("New", "Contacted"):
                p.status = "Replied"
    db.flush()
    audit.record(db, SYSTEM, "inbox.received", "InboundMessage", row.id, client_id=client_id,
                 after={"channel": "WhatsApp", "matched": party_type, "auto": row.auto_action})
    return row


def _status(db: Session, st: dict) -> bool:
    row = db.execute(select(WaMessage).where(WaMessage.wamid == st.get("id"))).scalar_one_or_none()
    status = (st.get("status") or "").lower()
    if row is None or status not in STATUS_RANK:
        return False
    if status == "failed":
        err = (st.get("errors") or [{}])[0]
        row.status = "failed"
        if err.get("code") == BILLING_ERROR:
            _note_billing_blocked(db)
        row.error = _friendly(err.get("code"), (err.get("error_data") or {}).get("details") or err.get("title") or "Failed")[:500]
    elif STATUS_RANK[status] > STATUS_RANK.get(row.status, 0):
        row.status = status
    else:
        return False
    row.status_at = utcnow()
    return True
