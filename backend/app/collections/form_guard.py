"""Abuse protection for the public forms that email a stranger-typed address:
sign-up (verification email), resend verification and forgot password.

A bot network rotating through dozens of IPs walks straight past the per-IP
rate_limit() in auth.py, and used forms like these elsewhere to mail
strangers. So each of these forms, before it emails anyone, needs:

1. A Cloudflare Turnstile token that verifies (turnstile_ok).
2. No email from the same form to the same address in the last 24 hours.
3. Fewer than the site-wide hourly cap of emails from that form
   (Settings.collections_form_email_hourly_cap, default 30).
4. An address that can receive mail (email_check.problem).
5. An address not on a do-not-contact list (suppressed).

When any check fails the endpoint stores nothing, sends nothing and gives
the visitor the same answer as a real send, so the form never reveals
whether an address is registered or was skipped. Limits 2 and 3 are kept in
cl_email_send_log so they survive restarts and hold across workers."""

import json
import logging
import re
import time
import urllib.parse
import urllib.request
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.collections import crypto, email_check
from app.collections.models import EmailMessage, EmailSendLog, InboundMessage, Prospect
from app.collections.timeutil import utcnow

logger = logging.getLogger(__name__)

SIGNUP = "signup"
RESEND = "resend_verification"
FORGOT = "forgot_password"
FORMS = (SIGNUP, RESEND, FORGOT)

PER_ADDRESS_WINDOW = timedelta(hours=24)
CAP_WINDOW = timedelta(hours=1)
DEFAULT_HOURLY_CAP = 30

TURNSTILE_VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
TURNSTILE_TIMEOUT_SECONDS = 5

# Our SMTP server refusing the recipient at send time is the bounce signal this
# codebase records (cl_email.status "Failed"); smtplib.SMTPRecipientsRefused
# reads "{'a@b.c': (550, b'5.1.1 User unknown')}". Other failures (our own
# login, a network outage) don't say anything about the address.
_HARD_BOUNCE_RE = re.compile(r"^\{.*\(5\d\d,", re.S)

_warned_unconfigured = False
_cap_logged: dict[str, float] = {}


def _settings():
    from app.config import get_settings

    return get_settings()


# ---------------------------------------------------------------- 1. Turnstile


def turnstile_site_key() -> str | None:
    s = _settings()
    return s.turnstile_site_key if (s.turnstile_site_key and s.turnstile_secret_key) else None


def turnstile_ok(token: str | None) -> bool:
    """True when the token verifies, or when Turnstile isn't configured yet
    (both keys are needed: a secret without a site key would block everyone,
    because the pages couldn't show the widget)."""
    global _warned_unconfigured
    s = _settings()
    if not (s.turnstile_secret_key and s.turnstile_site_key):
        if not _warned_unconfigured:
            logger.warning("Turnstile not configured (TURNSTILE_SITE_KEY / TURNSTILE_SECRET_KEY): "
                           "public form check skipped")
            _warned_unconfigured = True
        return True
    token = (token or "").strip()
    if not token or len(token) > 2048:
        return False
    try:
        return bool(_siteverify(s.turnstile_secret_key, token).get("success"))
    except Exception as exc:  # Cloudflare unreachable: fail closed, nothing is sent
        logger.warning("Turnstile verification failed to complete (%s)", type(exc).__name__)
        return False


def _siteverify(secret: str, token: str) -> dict:
    data = urllib.parse.urlencode({"secret": secret, "response": token}).encode()
    req = urllib.request.Request(TURNSTILE_VERIFY_URL, data=data, method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=TURNSTILE_TIMEOUT_SECONDS) as resp:  # noqa: S310 (fixed https URL)
        return json.loads(resp.read().decode("utf-8") or "{}")


# ---------------------------------------------------------------- 2–5. may this form email this address?


def hourly_cap() -> int:
    try:
        cap = int(_settings().collections_form_email_hourly_cap)
    except (TypeError, ValueError):
        cap = DEFAULT_HOURLY_CAP
    return cap if cap >= 0 else DEFAULT_HOURLY_CAP


def emailed_recently(db: Session, form: str, email: str) -> bool:
    since = utcnow() - PER_ADDRESS_WINDOW
    return db.execute(select(EmailSendLog.id).where(
        EmailSendLog.email_index == crypto.blind_index(email), EmailSendLog.form == form,
        EmailSendLog.created_at > since).limit(1)).first() is not None


def over_hourly_cap(db: Session, form: str) -> bool:
    since = utcnow() - CAP_WINDOW
    sent = db.execute(select(func.count(EmailSendLog.id)).where(
        EmailSendLog.form == form, EmailSendLog.created_at > since)).scalar_one()
    if sent < hourly_cap():
        return False
    now = time.monotonic()
    if _cap_logged.get(form, 0) <= now:  # one log line per form per hour, not one per bot request
        logger.warning("public form %s reached its hourly email cap (%s); sending nothing until it drops", form,
                       hourly_cap())
        _cap_logged[form] = now + CAP_WINDOW.total_seconds()
    return True


def suppressed(db: Session, email: str) -> bool:
    """On a do-not-contact list this codebase already keeps: the address
    replied STOP / "no thanks" (cl_inbound), belongs to a prospect marked
    Do not contact, or our mail server hard-bounced it before."""
    email = email.strip().lower()
    idx = crypto.blind_index(email)
    if db.execute(select(InboundMessage.id).where(
            InboundMessage.from_index == idx,
            InboundMessage.auto_action.in_(("opted_out", "do_not_contact"))).limit(1)).first():
        return True
    if db.execute(select(Prospect.id).where(
            func.lower(Prospect.email) == email, Prospect.status == "Do not contact").limit(1)).first():
        return True
    errors = db.execute(select(EmailMessage.error).where(
        EmailMessage.to_index == idx, EmailMessage.status == "Failed").limit(50)).scalars()
    return any(e and _HARD_BOUNCE_RE.search(e) for e in errors)


def blocked_reason(db: Session, form: str, email: str) -> str | None:
    """None when `form` may email `email` now; otherwise a reason code for
    the log line (never shown to the visitor). Cheap checks first."""
    assert form in FORMS
    email = (email or "").strip().lower()
    if not email_check.syntax_ok(email):
        return "address"
    if emailed_recently(db, form, email):
        return "repeat"
    if suppressed(db, email):
        return "suppressed"
    if over_hourly_cap(db, form):
        return "hourly_cap"
    if email_check.problem(email):
        return "address"
    return None


def may_email(db: Session, form: str, email: str) -> bool:
    reason = blocked_reason(db, form, email)
    if reason:
        logger.info("public form %s: email not sent (%s)", form, reason)
    return reason is None


def record_send(db: Session, form: str, email: str) -> None:
    db.add(EmailSendLog(form=form, email_index=crypto.blind_index(email.strip().lower()), created_at=utcnow()))


def reset_state() -> None:
    """For tests: forget the once-per-process warnings."""
    global _warned_unconfigured
    _warned_unconfigured = False
    _cap_logged.clear()
    email_check.clear_cache()
