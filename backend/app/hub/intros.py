""""Connect me with this firm": introductions to a firm licensed by the SEC.

A visitor on an offer page can ask to be put in touch with a partner firm
that covers the offer's instrument type. Waterline only passes on their
details, with their consent: it does not sell, hold money or give advice.

- Partners are admin-managed (hub admin → Partners). The button shows only
  when an active partner covers the offer's type; with none it is hidden.
- A request stores name, email, optional phone and amount range, and the
  exact consent text the visitor ticked. Never a BVN, bank details or ID.
- Sending is off: nothing is emailed while `brevo.SENDING_ENABLED` is False
  (it is, in code) or BREVO_API_KEY is not set. Admin shows each request
  with a ready-to-forward text so it can be sent by hand.
- Abuse protection reuses PR #112's Collections form guard where it fits:
  Cloudflare Turnstile (the existing TURNSTILE_SITE_KEY / TURNSTILE_SECRET_KEY,
  skipped until both are set), the email check (syntax, disposable domains,
  a mail server), one request per address per offer a day, and the
  site-wide hourly cap. The hub's honeypot and per-IP limit also apply.
"""

import logging
import re
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.collections import form_guard
from app.config import get_settings
from app.hub import brevo as brevo_mod
from app.hub import instruments as ins
from app.hub.models import HubIntroRequest, HubPartner, IntroStatus
from app.hub.reports import SIZE_BANDS

logger = logging.getLogger(__name__)

# Reviewed wording (2 Jan 2027). The partner's name goes in place of {partner}.
CONSENT_TEMPLATE = ("I agree Waterline can pass my details to {partner}, a firm licensed by the SEC, "
                    "who will contact me. Waterline does not hold money or give advice")
AMOUNT_RANGES = SIZE_BANDS  # optional; the same bands as the weekly list
REPEAT_WINDOW = form_guard.PER_ADDRESS_WINDOW  # one request per address per offer a day
CAP_WINDOW = form_guard.CAP_WINDOW

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[a-zA-Z]{2,}$")
PHONE_RE = re.compile(r"^\+?[0-9 ()\-]{7,20}$")

class PartnerError(ValueError):
    pass


def consent_text(partner_name: str) -> str:
    return CONSENT_TEMPLATE.format(partner=partner_name)


def active_partner_for(db: Session, instrument_type: str) -> HubPartner | None:
    """The active partner covering this instrument type (the earliest added
    if several do), or None."""
    rows = db.scalars(select(HubPartner).where(HubPartner.active.is_(True))
                      .order_by(HubPartner.created_at, HubPartner.name)).all()
    for p in rows:
        if instrument_type in (p.instrument_types or []):
            return p
    return None


def public_partner(p: HubPartner) -> dict:
    """What an offer page shows about a partner. Never the intro email."""
    return {"id": p.id, "name": p.name, "sec_licence_type": p.sec_licence_type,
            "sec_licence_number": p.sec_licence_number}


def connect_block(db: Session, offer: dict) -> dict | None:
    """The "Connect me with this firm" block for a serialised public offer,
    or None (no active partner covers its type, or it is in the archive)."""
    if offer.get("is_archived") or offer.get("status") == "Withdrawn":
        return None
    p = active_partner_for(db, offer.get("instrument_type") or "")
    if p is None:
        return None
    return {
        "partner": public_partner(p),
        "consent_text": consent_text(p.name),
        "amount_ranges": AMOUNT_RANGES,
        "turnstile_site_key": form_guard.turnstile_site_key(),  # public; None until Turnstile is set up
    }


# --- partners (admin) ---------------------------------------------------------

def clean_partner(data: dict) -> dict:
    name = " ".join(str(data.get("name") or "").split())[:200]
    lic_type = " ".join(str(data.get("sec_licence_type") or "").split())[:120]
    lic_no = " ".join(str(data.get("sec_licence_number") or "").split())[:80]
    email = str(data.get("intro_email") or "").strip().lower()
    types = data.get("instrument_types") or []
    if not name:
        raise PartnerError("Enter the firm's name.")
    if not lic_type or not lic_no:
        raise PartnerError("Enter the SEC licence type and number, as on the SEC register.")
    if not EMAIL_RE.match(email) or len(email) > 320:
        raise PartnerError("Enter a valid intro email address.")
    if not isinstance(types, list) or not types:
        raise PartnerError("Choose at least one instrument type the firm covers.")
    bad = [t for t in types if t not in ins.TYPES]
    if bad:
        raise PartnerError(f"Unknown instrument type: {', '.join(map(str, bad))}")
    return {"name": name, "sec_licence_type": lic_type, "sec_licence_number": lic_no, "intro_email": email,
            "instrument_types": sorted(set(types), key=list(ins.TYPES).index), "active": bool(data.get("active"))}


def partner_out(p: HubPartner) -> dict:
    return {**public_partner(p), "instrument_types": p.instrument_types or [], "intro_email": p.intro_email,
            "active": p.active, "created_at": p.created_at.isoformat() if p.created_at else None}


# --- requests -----------------------------------------------------------------

def repeat_request(db: Session, email: str, offer_slug: str, now: datetime) -> bool:
    return db.scalar(select(HubIntroRequest.id).where(
        HubIntroRequest.email == email, HubIntroRequest.offer_slug == offer_slug,
        HubIntroRequest.created_at > now - REPEAT_WINDOW).limit(1)) is not None


def over_hourly_cap(db: Session, now: datetime) -> bool:
    """Site-wide cap on stored requests per rolling hour (the same setting
    as the Collections forms, default 30)."""
    n = db.scalar(select(func.count(HubIntroRequest.id)).where(HubIntroRequest.created_at > now - CAP_WINDOW)) or 0
    if n < form_guard.hourly_cap():
        return False
    logger.warning("hub intro form reached its hourly cap (%s); storing nothing until it drops", form_guard.hourly_cap())
    return True


def sending_possible() -> bool:
    """Intro emails go out only when the code switch is on AND the key is set.
    The switch is off in code, so this is False."""
    return bool(brevo_mod.SENDING_ENABLED) and bool(get_settings().brevo_api_key)


def forward_text(r: HubIntroRequest) -> tuple[str, str]:
    """Subject and text for forwarding a request to the partner (by hand while sending is off)."""
    subject = f"Introduction from Waterline: {r.offer_title}"
    lines = [
        f"Hello {r.partner_name},",
        "",
        "A visitor to waterline.ng asked to be connected with your firm about this offer:",
        f"{r.offer_title} (https://waterline.ng/offer/?o={r.offer_slug})",
        "",
        f"Name: {r.name}",
        f"Email: {r.email}",
    ]
    if r.phone:
        lines.append(f"Phone: {r.phone}")
    if r.amount_range:
        lines.append(f"Amount range: {AMOUNT_RANGES.get(r.amount_range, r.amount_range)}")
    lines += [
        "",
        f"They agreed (on {r.consent_at:%d %b %Y %H:%M} UTC): \"{r.consent_text}\".",
        "",
        "Waterline publishes information only. It does not hold money or give advice, "
        "and has collected no BVN, bank details or ID.",
    ]
    return subject, "\n".join(lines)


def request_out(r: HubIntroRequest) -> dict:
    subject, text = forward_text(r)
    return {
        "id": r.id, "offer_slug": r.offer_slug, "offer_title": r.offer_title, "instrument_type": r.instrument_type,
        "partner_id": r.partner_id, "partner_name": r.partner_name, "name": r.name, "email": r.email,
        "phone": r.phone, "amount_range": r.amount_range,
        "amount_range_label": AMOUNT_RANGES.get(r.amount_range) if r.amount_range else None,
        "consent_text": r.consent_text, "consent_at": r.consent_at.isoformat() if r.consent_at else None,
        "status": r.status, "status_label": IntroStatus.LABELS.get(r.status, r.status),
        "status_changed_at": r.status_changed_at.isoformat() if r.status_changed_at else None,
        "created_at": r.created_at.isoformat() if r.created_at else None,
        "forward_subject": subject, "forward_text": text,
    }


def send_if_possible(db: Session, r: HubIntroRequest, partner: HubPartner, brevo, sender: dict) -> bool:
    """Emails the partner only when sending is possible (it is not: the
    switch is off in code). Returns whether anything was sent."""
    if not sending_possible():
        return False
    subject, text = forward_text(r)
    brevo.send_email(subscriber_id=None, to_email=partner.intro_email, to_name=partner.name, kind="intro",
                     subject=subject, html="<pre>" + text.replace("&", "&amp;").replace("<", "&lt;") + "</pre>",
                     text=text, sender=sender)
    r.status = IntroStatus.SENT
    return True
