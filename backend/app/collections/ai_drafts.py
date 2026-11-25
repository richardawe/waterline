"""Optional AI drafting for the ops console: a first draft of a prospect
message, a document-pack cover note or a Facebook shout-out, written by a
free OpenRouter model through the blog's client and fallback chain.

What this module guarantees, whatever the model does:
- It only ever *returns text*. Nothing here sends, posts or saves a message;
  the draft goes into the existing editable box and an operator edits it and
  clicks Send (the console won't enable Send until they've changed it).
- The model sees only fields already on the record: organisation name, city,
  segment and (for prospects) the "why they fit" note. Never contact names,
  emails, phone numbers, notes, history, or anything about debtors.
- A fixed system prompt carries Waterline's conduct rules (no threats, no
  embarrassment, no debtor names, the footer is added by us and stays).
- The output is checked before it's returned: enforcement/threat/disclosure
  wording, and any debtor name or phone number in our records, are refused.
- If OpenRouter isn't configured, or every free model in the chain fails,
  AiDraftUnavailable is raised and the caller leaves the box as it was.
- Free models only (Settings.openrouter_writer_models); no paid provider.
"""

import logging
import re
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.blog.openrouter_client import OpenRouterError, chat_completion_with_fallback
from app.collections import facebook, segments
from app.config import get_settings

logger = logging.getLogger(__name__)

# A draft is a convenience; a long wait for one is worse than none. Per model.
TIMEOUT_SECONDS = 45

KINDS = ("intro", "follow_up", "custom", "cover", "shoutout")
CHANNELS = ("Email", "WhatsApp", "Facebook")

SYSTEM_PROMPT = """You draft short messages for Waterline Collections, a Nigerian service (run by 3D7 Technologies Limited) that helps schools, estates and similar organisations recover unpaid fees and charges with polite reminders and instalment plans. Payers pay the organisation directly. Waterline charges a success fee only on what is recovered, with no setup or monthly fee.

Your draft is only a starting point: a person on the Waterline team will read it, edit it and decide whether to send it. Write plain, warm, professional British English suitable for Nigeria.

Conduct rules. These are absolute:
- Never threaten anyone, and never mention police, courts, lawyers, legal action, arrest, EFCC, credit bureaus, blacklists, defaulters lists or "consequences".
- Never shame or embarrass anyone, and never suggest telling neighbours, family, employers or the public that someone owes money.
- Never name, describe or invent any person who owes money, and never include phone numbers, account numbers or amounts owed.
- Do not invent facts, figures, prices, clients, testimonials or results. Use only the details given to you.
- Do not write a sign-off with company details, a registration number, a phone number or an opt-out line: Waterline adds its own footer automatically and it must stay as it is. Do not ask the reader to ignore or remove it.
- No placeholders in square or curly brackets, no hashtags unless asked, no emojis in emails.

Output only the message text, with no preamble, notes or explanation."""

_PURPOSE = {
    "intro": "A first message introducing Waterline Collections to this organisation and asking for a short call.",
    "follow_up": "A brief, polite follow-up to an earlier message that got no reply. Offer to start with old balances and make it easy to say no.",
    "custom": "A short, friendly message to this organisation about how Waterline Collections could help them.",
    "cover": "A short cover note to go with Waterline's document pack for this organisation (a guide covering how it works, pricing and an anonymised sample report). Say what's in the pack and invite questions or a short call.",
    "shoutout": "A short, upbeat Facebook Page post welcoming or thanking this organisation as a Waterline Collections client. Do not mention debts, arrears, unpaid fees, collections from their payers, or anyone who owes money: it is a public thank-you.",
}

_CHANNEL = {
    "Email": "This is an email. Start the reply with a line 'Subject: ...', then a blank line, then the body. "
             "Keep the body under 180 words and open with a greeting to the head of the organisation by role, not by name.",
    "WhatsApp": "This is a WhatsApp message. Keep it under 90 words, in one or two short paragraphs, with no subject line.",
    "Facebook": "This is a public Facebook post. Keep it under 70 words. One or two relevant emojis are fine.",
}

# What the model's output must not contain, on top of the debtor-name/phone
# check. The enforcement, blacklist and disclosure wording from the message
# conduct rules (templates.FORBIDDEN_PATTERNS); words like "embarrass" are
# left out on purpose because our own approved sales copy says "we never
# threaten or embarrass anyone".
_FORBIDDEN = [
    r"\bpolice\b", r"\bcourts?\b", r"\barrest", r"\bblacklist", r"\bblack-list", r"\bjail\b", r"\bprison\b",
    r"\blawyers?\b", r"\blegal action\b", r"\bsue\b", r"\blawsuit\b", r"\befcc\b", r"\bcredit bureau\b",
    r"\bdefaulters? list\b", r"\bname and shame\b", r"\bfinal warning\b", r"\bor else\b", r"\bconsequences\b",
    r"\b(share|shared|sharing|publish|tell|inform)\b.{0,40}\b(neighbou?rs?|family|employer|friends|public|everyone)\b",
]


class AiDraftUnavailable(RuntimeError):
    """OpenRouter isn't set up, or every free model failed. Shown as is."""


class AiDraftRefused(ValueError):
    """The model's text broke a conduct rule, so it isn't shown. Shown as is."""


@dataclass(frozen=True)
class Draft:
    body: str
    subject: str | None
    model: str


def available() -> bool:
    return bool(get_settings().openrouter_api_key)


def segment_label(key: str | None) -> str:
    try:
        return segments.get(key).name
    except KeyError:
        return "Other organisations"


def prospect_fields(p) -> dict:
    """Only these four fields of a prospect go to the model."""
    return {"Organisation": p.org_name, "City": p.city, "Segment": segment_label(p.segment), "Why they fit": p.fit_note}


def client_fields(c) -> dict:
    """Only these three fields of a client go to the model (clients have no fit note)."""
    return {"Organisation": c.business_name, "City": c.city, "Segment": segment_label(c.segment)}


def user_prompt(kind: str, channel: str, fields: dict) -> str:
    details = "\n".join(f"- {k}: {str(v).strip()}" for k, v in fields.items() if v and str(v).strip())
    return f"Task: {_PURPOSE[kind]}\n{_CHANNEL[channel]}\n\nDetails from our records:\n{details}"


_SUBJECT = re.compile(r"^\s*\**subject\**\s*:\s*(.+)$", re.IGNORECASE)


def _tidy(text: str) -> str:
    text = (text or "").strip()
    fence = re.match(r"^```[a-zA-Z]*\n(.*?)\n?```$", text, re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    return re.sub(r"\n{3,}", "\n\n", text)


def _split_subject(text: str) -> tuple[str | None, str]:
    lines = text.split("\n")
    m = _SUBJECT.match(lines[0]) if lines else None
    if not m:
        return None, text
    return m.group(1).strip().strip("*").strip()[:200], "\n".join(lines[1:]).strip()


def check(db: Session, *texts: str | None) -> None:
    """Raises AiDraftRefused if the draft breaks the conduct rules."""
    lowered = " ".join(t for t in texts if t).lower()
    for pattern in _FORBIDDEN:
        if re.search(pattern, lowered):
            raise AiDraftRefused("The AI draft used wording Waterline never uses (threats, enforcement or telling "
                                 "others), so it wasn't put in the box. Try again, or write it yourself.")
    try:
        facebook.check_safe(db, *texts)
    except facebook.UnsafePost as exc:
        raise AiDraftRefused("The AI draft contained the name or phone number of someone in our debtor records, "
                             "so it wasn't put in the box. Try again, or write it yourself.") from exc


def draft(db: Session, *, kind: str, channel: str, fields: dict) -> Draft:
    if kind not in KINDS or channel not in CHANNELS:
        raise ValueError("Unknown kind of draft.")
    settings = get_settings()
    if not settings.openrouter_api_key:
        raise AiDraftUnavailable("AI drafting isn't set up on the server (no OpenRouter key). "
                                 "Your message hasn't changed: write it yourself.")
    try:
        result = chat_completion_with_fallback(settings.openrouter_writer_models, SYSTEM_PROMPT,
                                               user_prompt(kind, channel, fields), temperature=0.5,
                                               timeout=TIMEOUT_SECONDS)
    except OpenRouterError as exc:
        logger.warning("AI draft failed: %s", exc)
        raise AiDraftUnavailable("The free AI models are unavailable right now. Your message hasn't changed: "
                                 "try again later, or write it yourself.") from exc
    text = _tidy(result.content)
    subject, body = _split_subject(text) if channel == "Email" else (None, text)
    if not body:
        raise AiDraftUnavailable("The AI returned an empty draft. Your message hasn't changed: try again, or write it yourself.")
    check(db, subject, body)
    return Draft(body=body, subject=subject, model=result.model)
