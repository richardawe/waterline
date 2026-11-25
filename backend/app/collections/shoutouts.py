"""School and estate shoutouts (ops → Shoutouts).

A shoutout is a public thank-you/welcome post about a client: post text
(optionally started by "Draft with AI"), a share image made in the browser
from that text, and a caption. A person must click Approve; then it's
published to the Facebook Page through the existing Facebook flow
(facebook.py, via a cl_fb_post) or downloaded as a pack (image + caption)
for posting by hand to WhatsApp Status or a WhatsApp Channel. The WhatsApp
Cloud API can't post to Status or Channels, so there is no API path for them.

Consent: a client can have consent records (who agreed, when, and whether
the name, logo, a quote or a photo may be used). They're a record, not a
gate: nothing here refuses a shoutout for lack of one. Instead every view
carries reminders to get the client's permission before posting.

Safety (refuses, like the Facebook tab): copy that names someone in our
debtor records or gives their phone number (facebook.check_safe), plus, for
shoutouts, any phone number at all other than Waterline's own public number,
since a shoutout has no reason to carry a personal number.
"""

import io
import re
import zipfile

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.collections import facebook, settings_store, storage
from app.collections.models import Client, ClientConsent, ClientStatus
from app.collections.phone import normalise_phone

# The segments shoutouts are for (the live ones).
SEGMENTS = {"school": "school", "estate": "estate"}

MAX_BODY = 2000
MAX_CAPTION = 2000  # Facebook takes 5000; WhatsApp Status captions are much shorter in practice
MAX_HEADLINE = 120
MAX_QUOTE = 400
CONSENT_HOW = ("Email", "WhatsApp", "Signed form", "Phone call", "In person", "Other")


class UnsafeShoutout(ValueError):
    pass


def segment_word(c: Client) -> str:
    return SEGMENTS.get(c.segment, "client")


def eligible(c: Client | None) -> bool:
    return c is not None and c.status == ClientStatus.APPROVED and c.segment in SEGMENTS


# ---------------------------------------------------------------- consent


def consents(db: Session, client_id: str) -> list[ClientConsent]:
    return list(db.execute(select(ClientConsent).where(ClientConsent.client_id == client_id)
                           .order_by(ClientConsent.created_at.desc(), ClientConsent.consented_on.desc())).scalars())


def current_consent(db: Session, client_id: str) -> ClientConsent | None:
    rows = consents(db, client_id)
    return rows[0] if rows else None


def consent_out(r: ClientConsent | None, names: dict | None = None) -> dict | None:
    if r is None:
        return None
    return {"id": r.id, "consented_by": r.consented_by, "consented_by_role": r.consented_by_role,
            "consented_on": r.consented_on, "how": r.how, "allow_name": r.allow_name, "allow_logo": r.allow_logo,
            "allow_quote": r.allow_quote, "allow_photo": r.allow_photo, "note": r.note,
            "recorded_by": (names or {}).get(r.recorded_by), "created_at": r.created_at}


def reminders(c: Client, consent: ClientConsent | None, *, uses_logo: bool = False, has_quote: bool = False,
              uses_photo: bool = False) -> list[str]:
    """What to check with the client before posting. Never blocks anything."""
    word = segment_word(c)
    if consent is None:
        return [f"No permission is on record for {c.business_name}. Get the {word}'s permission before posting "
                "this shoutout, then record it on the client (who agreed, when, and what may be used)."]
    out = []
    if not consent.allow_name:
        out.append(f"The permission on record doesn't cover using the {word}'s name.")
    if uses_logo and not consent.allow_logo:
        out.append(f"The image uses the {word}'s logo, but the permission on record doesn't cover the logo.")
    if has_quote and not consent.allow_quote:
        out.append("The shoutout has a quote, but the permission on record doesn't cover quotes.")
    if uses_photo and not consent.allow_photo:
        out.append(f"The image uses a photo, but the permission on record doesn't cover photos.")
    if out:
        out.append(f"Check with the {word} before posting.")
    return out


# ---------------------------------------------------------------- safety


def _business_numbers(db: Session) -> set[str]:
    out = set()
    for key in ("contact_whatsapp",):
        try:
            out.add(normalise_phone(settings_store.get(db, key)))
        except (ValueError, TypeError):
            pass
    return out


def check_copy(db: Session, *texts: str | None) -> None:
    """Raises UnsafeShoutout for copy that names a debtor or gives a debtor's
    phone number (the Facebook check), or that has any phone number other
    than Waterline's own. The message doesn't repeat what matched."""
    try:
        facebook.check_safe(db, *texts)
    except facebook.UnsafePost as exc:
        raise UnsafeShoutout(str(exc).replace("This post", "This shoutout").replace("Posts must", "Shoutouts must")) from exc
    allowed = _business_numbers(db)
    for m in facebook._PHONEISH.finditer(" ".join(t for t in texts if t)):
        digits = re.sub(r"\D", "", m.group(0))
        if not 10 <= len(digits) <= 15:
            continue  # too short for a phone number (dates, amounts)
        try:
            number = normalise_phone(m.group(0))
        except ValueError:
            number = "+" + digits
        if number not in allowed:
            raise UnsafeShoutout("This shoutout contains a phone number. Shoutouts must never include a personal "
                                 "phone number; only Waterline's own number may appear. Remove it and try again.")


# ---------------------------------------------------------------- the manual-posting pack


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:40] or "client"


def pack_name(c: Client) -> str:
    return f"waterline-shoutout-{_slug(c.business_name)}.zip"


def build_pack(c: Client, s) -> bytes:
    """A zip with the share image, caption.txt and short how-to notes."""
    path = storage.path_for(s.image_key) if s.image_key else None
    if path is None:
        raise FileNotFoundError("The share image is missing.")
    data = path.read_bytes()
    ext = storage.sniff(data)
    slug = _slug(c.business_name)
    how = (
        f"Waterline shoutout: {c.business_name}\n\n"
        f"Before posting, make sure the {segment_word(c)} has given permission to be featured.\n\n"
        "WhatsApp Status (from the Waterline WhatsApp Business app on the phone):\n"
        "  1. Save the image to the phone.\n"
        "  2. Status > add > pick the image.\n"
        "  3. Paste the text from caption.txt as the caption, then send.\n\n"
        "WhatsApp Channel:\n"
        "  1. Open the channel > attach > pick the image.\n"
        "  2. Paste the text from caption.txt, then send.\n\n"
        "These are posted by hand: the WhatsApp Cloud API can't post to Status or Channels.\n"
        "Never add a debtor's name, a phone number other than Waterline's, or anything about money owed.\n"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(f"{slug}-shoutout.{ext}", data)
        z.writestr("caption.txt", (s.caption or "").strip() + "\n")
        z.writestr("how-to-post.txt", how)
    return buf.getvalue()
