""""I want to buy this" and the homepage question "How do you invest today?".

"I want to buy this" is on every current offer page: three tap questions
(amount range, timing, preferred route), and an optional email with a
consent box. With an email, the box must be ticked; without one the
answers are stored with no contact details. Answers are stored with the
offer. Never a BVN, bank account or ID (the API refuses any other field).
After answering, the existing "Connect me with this firm" option shows
when an active partner covers the offer's type.

The homepage question takes one tap answer per session (a hashed random id
the page keeps for the browser tab). No personal data.

Abuse protection reuses PR #112's Collections form guard where it fits:
the honeypot and the hub's per-IP limit for every answer (the IP is never
stored); with an email, also Cloudflare Turnstile (skipped until its keys
are set), the email check, one answer per address per offer a day and the
site-wide hourly cap. Nothing is ever sent.
"""

from collections import Counter
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.collections import form_guard
from app.hub import instruments as ins
from app.hub.buy_routes import PERIODS, csv_text
from app.hub.models import HubDemand, HubInvestAnswer

AMOUNT_RANGES = {
    "under_100k": "Under ₦100,000",
    "100k_1m": "₦100,000 to ₦1m",
    "1m_5m": "₦1m to ₦5m",
    "5m_25m": "₦5m to ₦25m",
    "over_25m": "Over ₦25m",
}
TIMINGS = {"this_week": "This week", "this_month": "This month", "just_looking": "Just looking"}
ROUTES = {"bank": "Bank", "broker_app": "Broker app", "fund_manager": "Fund manager", "not_sure": "Not sure"}
QUESTIONS = [
    {"key": "amount_range", "label": "How much?", "options": AMOUNT_RANGES},
    {"key": "timing", "label": "When?", "options": TIMINGS},
    {"key": "preferred_route", "label": "How would you like to buy?", "options": ROUTES},
]
# Reviewed wording (2 Jan 2027).
CONSENT_TEXT = ("Waterline may contact me about this offer. My details go to a licensed firm "
                "only if I agree to that later.")
REPLY = "Thank you. Your answers are saved."
REPEAT_WINDOW = form_guard.PER_ADDRESS_WINDOW
CAP_WINDOW = form_guard.CAP_WINDOW

INVEST_QUESTION = "How do you invest today?"
INVEST_ANSWERS = {
    "bank": "Bank",
    "broker_app": "Broker app",
    "fund_manager_app": "Fund manager app",
    "friend_or_adviser": "A friend or adviser",
    "not_yet": "I don't yet",
}
INVEST_REPLY = "Thank you for answering."


def block(connect_available: bool) -> dict:
    """What an offer page needs to draw the questions."""
    return {"questions": QUESTIONS, "consent_text": CONSENT_TEXT, "connect_after": connect_available,
            "turnstile_site_key": form_guard.turnstile_site_key()}


def answered(db: Session, session_hash: str, offer_slug: str) -> bool:
    return db.scalar(select(HubDemand.id).where(HubDemand.session_hash == session_hash,
                                                HubDemand.offer_slug == offer_slug).limit(1)) is not None


def repeat_email(db: Session, email: str, offer_slug: str, now: datetime) -> bool:
    return db.scalar(select(HubDemand.id).where(HubDemand.email == email, HubDemand.offer_slug == offer_slug,
                                                HubDemand.created_at > now - REPEAT_WINDOW).limit(1)) is not None


def over_hourly_cap(db: Session, now: datetime) -> bool:
    """Site-wide cap on answers with an email per rolling hour (the
    Collections forms' setting, default 30)."""
    n = db.scalar(select(func.count(HubDemand.id)).where(HubDemand.email.is_not(None),
                                                         HubDemand.created_at > now - CAP_WINDOW)) or 0
    return n >= form_guard.hourly_cap()


# --- admin: demand summary ----------------------------------------------------------

def _count_block(rows: list[HubDemand]) -> dict:
    return {
        "answers": len(rows),
        "with_email": sum(1 for r in rows if r.email),
        "amount_range": dict(Counter(r.amount_range for r in rows)),
        "timing": dict(Counter(r.timing for r in rows)),
        "preferred_route": dict(Counter(r.preferred_route for r in rows)),
    }


def summary(db: Session, recent: int = 200) -> dict:
    rows = db.scalars(select(HubDemand).order_by(HubDemand.created_at.desc())).all()
    by_offer: dict = {}
    for r in rows:
        by_offer.setdefault(r.offer_slug, []).append(r)
    offers = [{"key": slug, "label": rs[0].offer_title, "instrument_type": rs[0].instrument_type, **_count_block(rs)}
              for slug, rs in by_offer.items()]
    by_type: dict = {}
    for r in rows:
        by_type.setdefault(r.instrument_type, []).append(r)
    types = [{"key": t, "label": ins.TYPES[t].plural if t in ins.TYPES else t, **_count_block(rs)} for t, rs in by_type.items()]
    order = lambda x: (-x["answers"], str(x["label"]).casefold())  # noqa: E731
    return {
        "labels": {"amount_range": AMOUNT_RANGES, "timing": TIMINGS, "preferred_route": ROUTES},
        "total": _count_block(rows),
        "by_offer": sorted(offers, key=order),
        "by_instrument": sorted(types, key=order),
        "recent": [{"offer_title": r.offer_title, "instrument_type": r.instrument_type, "amount_range": r.amount_range,
                    "timing": r.timing, "preferred_route": r.preferred_route, "email": r.email,
                    "consent_at": r.consent_at.isoformat() if r.consent_at else None,
                    "created_at": r.created_at.isoformat() if r.created_at else None} for r in rows[:recent]],
    }


def summary_csv(s: dict) -> str:
    """Counts only: no email addresses."""
    cols = [("amount_range", AMOUNT_RANGES), ("timing", TIMINGS), ("preferred_route", ROUTES)]
    header = ["by", "key", "label", "instrument_type", "answers", "with_email"] + [f"{q}:{k}" for q, opts in cols for k in opts]
    rows = []
    for dim, key in (("offer", "by_offer"), ("instrument", "by_instrument")):
        for g in s[key]:
            rows.append([dim, g["key"], g["label"], g.get("instrument_type", g["key"]), g["answers"], g["with_email"]] +
                        [g[q].get(k, 0) for q, opts in cols for k in opts])
    return csv_text(header, rows)


# --- homepage question -----------------------------------------------------------

def invest_tally(db: Session, now: datetime) -> dict:
    rows = db.execute(select(HubInvestAnswer.answer, HubInvestAnswer.created_at)).all()
    out = []
    for key, label in INVEST_ANSWERS.items():
        out.append({"key": key, "label": label, **{p: sum(1 for a, t in rows if a == key and (d is None or t >= now - timedelta(days=d)))
                                                   for p, d in PERIODS.items()}})
    totals = {p: sum(x[p] for x in out) for p in PERIODS}
    return {"question": INVEST_QUESTION, "answers": out, "totals": totals}


def invest_csv(t: dict) -> str:
    return csv_text(["answer", "label", *PERIODS], [[a["key"], a["label"]] + [a[p] for p in PERIODS] for a in t["answers"]])
