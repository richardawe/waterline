"""Waterline's own sales outreach to schools, estates and other prospects.

Ops write to an organisation's published business address or line, never a
personal one. Emails go out through the normal SMTP sender with Reply-To set
to the Collections inbox. WhatsApp goes out from the portal through the Cloud
API: the first message (and any message outside WhatsApp's 24-hour reply
window) must be one of our approved MARKETING templates,
wl_prospect_<school|estate>_<intro|follow_up>_v1, built from TEMPLATES below
plus the footer. Typed (custom) text is only allowed while the window is open.

Conduct rules, enforced here rather than left to habit:
- Every message ends with who we are (company name and RC number) and how
  to opt out; ops can edit the body but not remove that footer.
- "Do not contact" blocks every channel for good.
- At most one message per organisation per day.
- Three messages without a reply is the limit: log a reply first, or stop.
"""

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.collections import emailer, settings_store, whatsapp
from app.collections.models import Prospect, ProspectTouch, WaTemplate
from app.collections.phone import normalise_phone
from app.collections.timeutil import lagos_date, utcnow

STATUSES = ("New", "Contacted", "Replied", "Interested", "Signed up", "Not interested", "Do not contact")
FITS = ("High", "Medium", "Low")
OUTBOUND = ("Email", "WhatsApp")
MAX_UNANSWERED = 3
COMPANY = "3D7 Technologies Limited (RC 6979200)"


class ProspectRefused(ValueError):
    pass


# ---------------------------------------------------------------- wording

_AUDIENCE = {
    "school": {
        "greeting": "Dear Head of School",
        "owed": "unpaid school fees",
        "payers": "parents",
        "account": "the school's account",
        "page": "/collections/schools/",
    },
    "estate": {
        "greeting": "Dear Facility Manager",
        "owed": "unpaid service charges and levies",
        "payers": "residents",
        "account": "the estate's account",
        "page": "/collections/estates/",
    },
}
_OTHER = {"greeting": "Dear Sir or Madam", "owed": "unpaid balances", "payers": "customers",
          "account": "your account", "page": "/collections/"}

TEMPLATES = {
    "intro": {
        "subject": "Recovering {owed} for {org_name}",
        "email": (
            "{greeting},\n\n"
            "I'm {sender_first} from Waterline Collections. We help organisations like {org_name} recover {owed} "
            "from past terms and periods, without your team having to chase {payers} themselves.\n\n"
            "You upload who owes (or add them one at a time), and we send polite WhatsApp reminders in your name, "
            "offer instalment plans you approve, and {payers} pay straight into {account}. We never threaten or "
            "embarrass anyone, and nothing goes out until you've checked the list.\n\n"
            "There's no setup or monthly fee. We charge 20% only on payments you confirm were recovered, so the "
            "balances you've already given up on are a good place to start.\n\n"
            "You can see exactly what {payers} receive here: {page_url}\n\n"
            "Would you be open to a 15-minute call this week?\n\n"
            "{sender_name}\nWaterline Collections"
        ),
        "whatsapp": (
            "{greeting}, I'm {sender_first} from Waterline Collections. We help organisations like {org_name} recover "
            "{owed} with polite WhatsApp reminders and instalment plans, and {payers} pay straight into {account}. "
            "No upfront cost: we charge 20% only on what you recover. See how it works: {page_url} "
            "Could we have a quick 15-minute call this week?"
        ),
    },
    "follow_up": {
        "subject": "Re: Recovering {owed} for {org_name}",
        "email": (
            "{greeting},\n\n"
            "Following up on my earlier note about recovering {owed} for {org_name}. If older balances are still "
            "outstanding, we can start with just those: there's nothing to pay unless {payers} pay.\n\n"
            "Happy to send more detail or set up a short call. If it isn't a priority right now, no problem, and "
            "I won't keep writing.\n\n"
            "{sender_name}\nWaterline Collections\n{page_url}"
        ),
        "whatsapp": (
            "{greeting}, following up on my message about recovering {owed} for {org_name}. We can start with just "
            "the old balances, and there's nothing to pay unless {payers} pay. Would a short call help? {page_url}"
        ),
    },
}


def _audience(p: Prospect) -> dict:
    return _AUDIENCE.get(p.segment, _OTHER)


def greeting(p: Prospect) -> str:
    """A named greeting only once ops have confirmed the person still holds the role."""
    if p.contact_confirmed and p.contact_name:
        return f"Dear {p.contact_name.strip()}"
    return _audience(p)["greeting"]


def _fields(db: Session, p: Prospect, sender_name: str) -> dict:
    a = _audience(p)
    return {
        "greeting": greeting(p), "org_name": p.org_name, "owed": a["owed"], "payers": a["payers"],
        "account": a["account"], "page_url": emailer.site_url(a["page"]),
        "sender_name": sender_name, "sender_first": sender_name.split(" ")[0],
    }


_WA_FOOTER = f"\n\n— Waterline Collections, {COMPANY}. Reply \"no thanks\" and we won't message again."


def footer(db: Session, channel: str) -> str:
    phone = settings_store.get(db, "contact_whatsapp")
    if channel == "Email":
        return (f"\n\n--\nWaterline Collections is a service of {COMPANY}, Lagos, Nigeria. "
                f"Call or WhatsApp {phone}.\n"
                "We found your details on your organisation's public website or listing. If you'd rather not hear "
                "from us, reply \"no thanks\" and we won't contact you again.")
    return _WA_FOOTER


def drafts(db: Session, p: Prospect, sender_name: str) -> dict:
    """Ready-to-edit wording for each template and channel (footer shown separately)."""
    f = _fields(db, p, sender_name)
    return {
        key: {"subject": t["subject"].format(**f), "email": t["email"].format(**f), "whatsapp": t["whatsapp"].format(**f)}
        for key, t in TEMPLATES.items()
    } | {"footer": {"email": footer(db, "Email"), "whatsapp": footer(db, "WhatsApp")}}


# ---------------------------------------------------------------- rules


def whatsapp_number(p: Prospect) -> str | None:
    if not p.phone:
        return None
    try:
        return normalise_phone(p.phone)
    except ValueError:
        return None


def unanswered_count(db: Session, p: Prospect) -> int:
    """Outbound messages since the last reply (or ever, if no reply)."""
    last_reply = db.execute(
        select(func.max(ProspectTouch.created_at)).where(ProspectTouch.prospect_id == p.id, ProspectTouch.channel == "Reply")
    ).scalar_one()
    stmt = select(func.count()).select_from(ProspectTouch).where(
        ProspectTouch.prospect_id == p.id, ProspectTouch.channel.in_(OUTBOUND), ProspectTouch.status == "Sent")
    if last_reply is not None:
        stmt = stmt.where(ProspectTouch.created_at > last_reply)
    return db.execute(stmt).scalar_one()


def sent_today(db: Session, p: Prospect, today: date) -> bool:
    times = db.execute(
        select(ProspectTouch.created_at).where(ProspectTouch.prospect_id == p.id, ProspectTouch.channel.in_(OUTBOUND),
                                               ProspectTouch.status == "Sent")
    ).scalars().all()
    return any(lagos_date(t) == today for t in times if t is not None)


def check_can_message(db: Session, p: Prospect, channel: str) -> None:
    if p.status == "Do not contact":
        raise ProspectRefused("This organisation asked not to be contacted.")
    if channel == "Email" and not p.email:
        raise ProspectRefused("There's no email address for this organisation.")
    if channel == "WhatsApp" and not whatsapp_number(p):
        raise ProspectRefused("There's no valid mobile number for WhatsApp.")
    if sent_today(db, p, lagos_date(utcnow())):
        raise ProspectRefused("Already messaged today. One message a day per organisation.")
    if unanswered_count(db, p) >= MAX_UNANSWERED:
        raise ProspectRefused(f"{MAX_UNANSWERED} messages with no reply. Log a reply first, or leave them be.")


def _record(db: Session, p: Prospect, channel: str, *, key: str, subject: str | None, body: str, status: str,
            ops_user_id: str, error: str | None = None, wa_message_id: str | None = None) -> ProspectTouch:
    touch = ProspectTouch(prospect_id=p.id, channel=channel, template_key=key[:20], subject=subject, body=body,
                          status=status, error=error, ops_user_id=ops_user_id, wa_message_id=wa_message_id)
    db.add(touch)
    if status == "Sent":
        p.last_contacted_at = utcnow()
        if p.status == "New":
            p.status = "Contacted"
    db.flush()
    return touch


def _clean(text: str, limit: int) -> str:
    text = (text or "").strip()
    if not text:
        raise ProspectRefused("The message is empty.")
    if len(text) > limit:
        raise ProspectRefused(f"The message is too long ({limit} characters max).")
    return text


def send_email(db: Session, p: Prospect, *, subject: str, body: str, key: str, ops_user_id: str) -> ProspectTouch:
    check_can_message(db, p, "Email")
    subject = _clean(subject, 200)
    full = _clean(body, 6000) + footer(db, "Email")
    row = emailer.send(db, p.email, subject, full, kind="prospect", reply_to=settings_store.get(db, "contact_email"),
                      prospect_id=p.id, sent_by=ops_user_id)
    if row.status != "Sent":  # "Logged" means SMTP isn't configured: nothing left the server
        error = row.error or "Email (SMTP) isn't set up on the server, so nothing was sent."
        _record(db, p, "Email", key=key, subject=subject, body=full, status="Failed", error=error, ops_user_id=ops_user_id)
        raise ProspectRefused(f"The email didn't send: {error}")
    return _record(db, p, "Email", key=key, subject=subject, body=full, status="Sent", ops_user_id=ops_user_id)


def whatsapp_text(db: Session, body: str) -> str:
    return _clean(body, 1500) + footer(db, "WhatsApp")


# ---------------------------------------------------------------- WhatsApp (Cloud API)

# Segments with WhatsApp templates of their own, and the template keys.
WA_SEGMENTS = ("school", "estate")
WA_KEYS = ("intro", "follow_up")
WA_VERSION = 1
# The template's variables: everything else (what's owed, who pays, the page
# link) is fixed per segment and written into the approved text.
WA_PARAMS = ("recipient", "sender_first", "org_name")
WA_EXAMPLES = {"recipient": "Head of School", "sender_first": "Tosin", "org_name": "Greenfield Academy"}


def wa_segment(segment: str) -> str:
    return f"prospect_{segment}"


def wa_template_specs() -> list[dict]:
    """The prospect templates as whatsapp.submit_templates expects them.
    The body is our WhatsApp draft plus the footer, with {{named}} variables.
    It can't start with a variable (Meta refuses that), so the greeting is
    "Dear {{recipient}}" rather than a variable holding "Dear …"."""
    footer_text = _WA_FOOTER.strip()
    specs = []
    for segment in WA_SEGMENTS:
        fields = {**{k: "{{" + k + "}}" for k in ("sender_first", "org_name")}, **_fixed(segment)}
        fields["greeting"] = "Dear {{recipient}}"
        for key in WA_KEYS:
            body = TEMPLATES[key]["whatsapp"].format(**fields) + "\n\n" + footer_text
            specs.append({"segment": wa_segment(segment), "key": key, "version": WA_VERSION, "variant": "",
                          "body": body, "category": "MARKETING", "examples": WA_EXAMPLES})
    return specs


def _fixed(segment: str) -> dict:
    a = _AUDIENCE.get(segment, _OTHER)
    return {"owed": a["owed"], "payers": a["payers"], "account": a["account"], "page_url": emailer.site_url(a["page"])}


def wa_values(p: Prospect, sender_name: str) -> dict:
    return {"recipient": greeting(p).removeprefix("Dear ").strip(), "sender_first": sender_name.split(" ")[0],
            "org_name": p.org_name}


def wa_template(db: Session, p: Prospect, key: str):
    """The approved WaTemplate for this prospect and key, or None."""
    if p.segment not in WA_SEGMENTS or key not in WA_KEYS:
        return None
    return whatsapp.approved_template(db, wa_segment(p.segment), key, WA_VERSION, "")


def wa_template_name(segment: str, key: str) -> str:
    return f"wl_{wa_segment(segment)}_{key}_v{WA_VERSION}"


def wa_status(db: Session, p: Prospect) -> dict:
    """What "Send on WhatsApp" can do right now, for the compose box."""
    number = whatsapp_number(p)
    until = whatsapp.window_until(db, number) if number else None
    rows = {}
    if p.segment in WA_SEGMENTS:
        have = {r.key: r.status for r in db.execute(select(WaTemplate).where(
            WaTemplate.segment == wa_segment(p.segment), WaTemplate.version == WA_VERSION)).scalars()}
        rows = {k: have.get(k, "NOT_SUBMITTED") for k in WA_KEYS}
    return {"connected": whatsapp.connected(db), "window_until": until, "templates": rows,
            "names": {k: wa_template_name(p.segment, k) for k in WA_KEYS} if p.segment in WA_SEGMENTS else {}}


def _template_label(key: str) -> str:
    return {"intro": "first message", "follow_up": "follow-up"}.get(key, key)


def send_whatsapp(db: Session, p: Prospect, *, body: str, key: str, sender_name: str,
                  ops_user_id: str) -> ProspectTouch:
    """Send from the portal. Inside the 24-hour window (they messaged us on
    WhatsApp in the last day) the text as typed goes out, footer added.
    Otherwise only an approved template can be sent: the intro or follow-up,
    with the organisation and greeting filled in. Every attempt is kept in
    History, linked to the WhatsApp message so its delivery status shows."""
    check_can_message(db, p, "WhatsApp")
    if not whatsapp.connected(db):
        raise ProspectRefused("WhatsApp isn't connected yet. An Admin connects it under Channels.")
    to = whatsapp_number(p)
    if whatsapp.window_until(db, to):
        text = whatsapp_text(db, body)
        send = lambda: whatsapp.send_text(db, to, text, prospect_id=p.id, sent_by=ops_user_id)  # noqa: E731
    else:
        tpl = wa_template(db, p, key)
        if tpl is None:
            if key not in WA_KEYS:
                raise ProspectRefused("A typed message can only be sent within 24 hours of their last WhatsApp "
                                      "message. Use First message or Follow-up, which are approved templates.")
            if p.segment not in WA_SEGMENTS:
                raise ProspectRefused("There's no WhatsApp template for this kind of organisation yet. "
                                      "Email them, or wait until they message us on WhatsApp.")
            raise ProspectRefused(f"WhatsApp hasn't approved the {_template_label(key)} template "
                                  f"({wa_template_name(p.segment, key)}) yet. An Admin submits it under Channels, "
                                  "then Refresh status.")
        values = wa_values(p, sender_name)
        spec = next(s for s in wa_template_specs() if (s["segment"], s["key"]) == (tpl.segment, tpl.key))
        text = whatsapp.fill(spec["body"], values)
        send = lambda: whatsapp.send_template(db, to, tpl, values, body=text, prospect_id=p.id,  # noqa: E731
                                              sent_by=ops_user_id)
    try:
        msg = send()
    except whatsapp.WhatsAppError as exc:
        failed = getattr(exc, "wa_message", None)  # the failed row _send kept for the Outbox
        _record(db, p, "WhatsApp", key=key, subject=None, body=text, status="Failed", error=str(exc)[:500],
                ops_user_id=ops_user_id, wa_message_id=failed.id if failed else None)
        raise ProspectRefused(f"WhatsApp didn't send it: {exc}") from exc
    return _record(db, p, "WhatsApp", key=key, subject=None, body=text, status="Sent", ops_user_id=ops_user_id,
                   wa_message_id=msg.id)


def log_touch(db: Session, p: Prospect, *, channel: str, body: str, ops_user_id: str) -> ProspectTouch:
    """A call, a reply they sent us, or a note. A reply moves New/Contacted to Replied."""
    if channel not in ("Call", "Reply", "Note"):
        raise ProspectRefused("Log a call, a reply or a note.")
    touch = ProspectTouch(prospect_id=p.id, channel=channel, body=_clean(body, 4000), status="Logged",
                          ops_user_id=ops_user_id)
    db.add(touch)
    if channel == "Reply" and p.status in ("New", "Contacted"):
        p.status = "Replied"
    if channel == "Call":
        p.last_contacted_at = utcnow()
        if p.status == "New":
            p.status = "Contacted"
    db.flush()
    return touch
