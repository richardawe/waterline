"""Public hub API: tracker, sign-up, confirmation, preferences, unsubscribe,
forwarding visits, issuer submissions and search pages.

The core tracker routes are open to everyone once the hub is released
(deploy/site-release.json, see app/hub/release.py), and sit behind the
preview password before that (`require_preview_unless_released`). The
missing-offer form is open once released too; a submission is only saved as
a Draft and sends nothing (`require_submissions_open`). The other attention
engine routes (search pages, forwarding) stay behind the preview password and
are switched off by default.
"""

import hashlib
import re
import secrets
import time
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.hub import brevo as brevo_mod
from app.collections import email_check, form_guard
from app.hub import buy_routes, checks, demand, emails, how_to_buy, intros, pages, service, settings_store, trends
from app.hub import instruments as ins
from app.hub.models import (HubDemand, HubForwardVisit, HubIntroRequest, HubInvestAnswer, HubOffer, HubPartner, HubRoute,
                            HubSubscriber, IntroStatus, OfferStatus, SubscriberStatus)
from app.hub.preview_auth import (require_preview, require_preview_html, require_preview_unless_released,
                                  require_submissions_open)
from app.hub.reports import INVESTOR_TYPES, SIZE_BANDS
from app.hub import timeutil
from app.hub.timeutil import EDITION_TIMING, EDITION_WEEKDAY_NAME, next_edition_date

router = APIRouter(prefix="/hub/public", tags=["hub"], dependencies=[Depends(require_preview_unless_released)])
submissions_router = APIRouter(prefix="/hub/public", tags=["hub"], dependencies=[Depends(require_submissions_open)])
engine_router = APIRouter(prefix="/hub/public", tags=["hub"], dependencies=[Depends(require_preview)])
pages_router = APIRouter(prefix="/hub/pages", tags=["hub"], dependencies=[Depends(require_preview_html)])
# Route links: public (a plain link cannot send the preview password), and
# they only ever redirect to a stored, active route URL.
go_router = APIRouter(tags=["hub"])

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[a-zA-Z]{2,}$")

# --- simple per-address limit on public forms (in memory, per process) -----
_HITS: dict[tuple[str, str], list[float]] = {}
FORM_LIMIT_PER_HOUR = 10


def reset_rate_limits() -> None:
    _HITS.clear()


def _limit(request: Request, form: str) -> None:
    ip = request.client.host if request.client else "?"
    now = time.time()
    hits = [t for t in _HITS.get((form, ip), []) if now - t < 3600]
    if len(hits) >= FORM_LIMIT_PER_HOUR:
        raise HTTPException(429, "Too many attempts. Please try again later.")
    hits.append(now)
    _HITS[(form, ip)] = hits


def today() -> date:
    return timeutil.lagos_today()  # looked up at call time so tests can fix the date


def require_feature(name: str):
    def dep(db: Session = Depends(get_db)) -> None:
        if not settings_store.feature_on(db, name):
            raise HTTPException(404, "This preview feature is switched off.")
    return dep


# --- tracker --------------------------------------------------------------

@router.get("/config")
def config(db: Session = Depends(get_db)):
    t = today()
    return {
        "notice": service.NOTICE,
        "not_published": service.NOT_PUBLISHED,
        "edition": {"weekday": EDITION_WEEKDAY_NAME, "timing": EDITION_TIMING, "next_date": next_edition_date(t).isoformat()},
        "today_lagos": t.isoformat(),
        "features": settings_store.get(db, "features"),
        "public_release": settings_store.get(db, "public_release"),
        "sending_enabled": brevo_mod.SENDING_ENABLED,
        "investor_types": INVESTOR_TYPES,
        "size_bands": SIZE_BANDS,
        "tenor_bands": {k: v[0] for k, v in ins.TENOR_BANDS.items()},
        "preferred_tenor_bands": ins.PREFERRED_TENOR_BANDS,
    }


@router.get("/schema")
def schema():
    return {"types": ins.schema(), "rating_owners": ins.RATING_OWNERS}


@router.get("/offers")
def offers(instrument: str | None = None, tenor: str | None = None, max_minimum: int | None = None,
           closing_by: date | None = None, db: Session = Depends(get_db)):
    t = today()
    wording, routes = _wording(db), buy_routes.active_routes(db)
    out = []
    for o in service.current_offers(db, t):
        d = _with_how_to_buy(service.serialize(o, t), wording, routes)
        if instrument and d["instrument_type"] != instrument:
            continue
        if tenor and d["tenor_band"] != tenor:
            continue
        if max_minimum is not None and (d["minimum_subscription_ngn"] is None or d["minimum_subscription_ngn"] > max_minimum):
            continue
        if closing_by and (d["closing_date"] is None or date.fromisoformat(d["closing_date"]) > closing_by):
            continue
        out.append(d)
    return {"today_lagos": t.isoformat(), "offers": out}


@router.get("/closing-soon")
def closing_soon(limit: int = 6, db: Session = Depends(get_db)):
    t = today()
    rows = [o for o in service.current_offers(db, t) if service.time_limited(o) and o.closing_date]
    wording, routes = _wording(db), buy_routes.active_routes(db)
    return {"today_lagos": t.isoformat(),
            "offers": [_with_how_to_buy(service.serialize(o, t), wording, routes) for o in rows[: max(1, min(limit, 20))]]}


@router.get("/trends")
def trends_(db: Session = Depends(get_db)):
    """Headline figures and chart data, from approved rows only. Empty
    blocks mean "leave that chart out"."""
    return trends.build(db, today())


@router.get("/archive")
def archive(db: Session = Depends(get_db)):
    t = today()
    return {"today_lagos": t.isoformat(), "offers": [service.serialize(o, t) for o in service.archived_offers(db, t)]}


@router.get("/offers/{slug}")
def offer_detail(slug: str, db: Session = Depends(get_db)):
    offer = db.scalar(select(HubOffer).where(HubOffer.slug == slug))
    if offer is None or not service.is_public(offer):
        raise HTTPException(404, "Offer not found")
    d = _with_how_to_buy(service.serialize(offer, today()), _wording(db), buy_routes.active_routes(db))
    d["connect"] = intros.connect_block(db, d)
    d["demand"] = demand.block(d["connect"] is not None)
    return d


def _wording(db: Session) -> dict:
    return how_to_buy.effective(settings_store.get(db, "how_to_buy"))


def _with_how_to_buy(d: dict, wording: dict, routes: list[HubRoute]) -> dict:
    """Named routes ("Where you can buy this") when any active route covers
    the offer; otherwise the generic how-to-buy line, as a fallback."""
    d["routes"] = buy_routes.for_offer(routes, d)
    d["route_firms"] = len({r["firm"].casefold() for r in d["routes"]})
    d["how_to_buy"] = None if d["routes"] else how_to_buy.for_offer(d, wording)
    return d


# --- route links: /go/<route_id>?offer=<slug> --------------------------------

@go_router.get("/go/{route_id}")
def go(route_id: str, request: Request, offer: str | None = None, s: str | None = None, db: Session = Depends(get_db)):
    """Logs one click (no IP, user agent or personal data; bots are not
    counted) and redirects to the route's stored URL with the UTM
    parameters. Only a stored, active route URL is ever the target: there
    is no way to pass another address."""
    route = db.get(HubRoute, route_id) if len(route_id) <= 36 else None
    if route is None or not route.active:
        raise HTTPException(404, "This link is not available. Go back to the offer page.")
    o = db.scalar(select(HubOffer).where(HubOffer.slug == offer)) if offer and len(offer) <= 200 else None
    if o is not None and not service.is_public(o):
        o = None
    instrument = buy_routes.campaign_for(route, o)
    if not buy_routes.is_bot(request.headers.get("user-agent")):
        buy_routes.log_click(db, route, o, instrument, request.headers.get("referer"), s, service.now())
        db.commit()
    return RedirectResponse(buy_routes.target_url(route.url, instrument), status_code=302,
                            headers={"Cache-Control": "no-store", "Referrer-Policy": "strict-origin",
                                     "X-Robots-Tag": "noindex, nofollow"})


# --- "I want to buy this" ------------------------------------------------------

class DemandIn(BaseModel):
    """Three tap answers, an optional email and consent. Any other field
    (a BVN, bank account, ID) is refused."""

    model_config = ConfigDict(extra="forbid")

    offer_slug: str = Field(min_length=1, max_length=200)
    amount_range: str = Field(max_length=20)
    timing: str = Field(max_length=20)
    preferred_route: str = Field(max_length=20)
    email: str | None = Field(default=None, max_length=320)
    consent: bool = False
    session: str = Field(min_length=16, max_length=64)
    website: str | None = None  # honeypot: people leave it empty
    turnstile_token: str | None = Field(default=None, max_length=2048)


@router.post("/demand")
def demand_answer(body: DemandIn, request: Request, db: Session = Depends(get_db)):
    """Stores one set of answers with the offer. Sends nothing. The reply
    says whether to show "Connect me with this firm" next."""
    _limit(request, "demand")
    offer = db.scalar(select(HubOffer).where(HubOffer.slug == body.offer_slug))
    if offer is None or not service.is_public(offer):
        raise HTTPException(404, "Offer not found")
    d = service.serialize(offer, today())
    reply = {"message": demand.REPLY, "connect": intros.connect_block(db, d) is not None}
    if body.website:
        return reply
    if body.amount_range not in demand.AMOUNT_RANGES:
        raise HTTPException(422, "Choose an amount range.")
    if body.timing not in demand.TIMINGS:
        raise HTTPException(422, "Choose when you might buy.")
    if body.preferred_route not in demand.ROUTES:
        raise HTTPException(422, "Choose how you would like to buy.")
    session = buy_routes.session_hash(body.session)
    if session is None:
        raise HTTPException(422, "Reload the page and try again.")
    email = (body.email or "").strip().lower() or None
    if email:
        if not EMAIL_RE.match(email) or not email_check.syntax_ok(email):
            raise HTTPException(422, "Enter a valid email address, or leave it empty.")
        if not body.consent:
            raise HTTPException(422, "Tick the box to agree, or leave the email empty.")
    now = service.now()
    if demand.answered(db, session, offer.slug):
        return reply
    if email:
        # PR #112's guard: a failed Turnstile check, a repeat or the hourly
        # cap store nothing and get the same answer.
        if not form_guard.turnstile_ok(body.turnstile_token):
            return reply
        if demand.repeat_email(db, email, offer.slug, now) or demand.over_hourly_cap(db, now):
            return reply
        if email_check.problem(email):
            raise HTTPException(422, "Enter an email address that can receive mail, or leave it empty.")
    db.add(HubDemand(offer_id=offer.id, offer_slug=offer.slug, offer_title=_offer_title(d), instrument_type=offer.instrument_type,
                     amount_range=body.amount_range, timing=body.timing, preferred_route=body.preferred_route,
                     email=email, consent_text=demand.CONSENT_TEXT if email else None, consent_at=now if email else None,
                     session_hash=session, created_at=now))
    db.commit()
    return reply


# --- homepage question: "How do you invest today?" -------------------------------

class InvestIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer: str = Field(max_length=30)
    session: str = Field(min_length=16, max_length=64)
    website: str | None = None  # honeypot


@router.get("/invest-question")
def invest_question():
    return {"question": demand.INVEST_QUESTION, "answers": demand.INVEST_ANSWERS}


@router.post("/invest-question")
def invest_answer(body: InvestIn, request: Request, db: Session = Depends(get_db)):
    """One answer per session; a second one is not stored."""
    _limit(request, "invest_question")
    reply = {"message": demand.INVEST_REPLY}
    if body.website:
        return reply
    if body.answer not in demand.INVEST_ANSWERS:
        raise HTTPException(422, "Choose one of the answers.")
    session = buy_routes.session_hash(body.session)
    if session is None:
        raise HTTPException(422, "Reload the page and try again.")
    if db.scalar(select(HubInvestAnswer.id).where(HubInvestAnswer.session_hash == session)) is None:
        try:
            with db.begin_nested():
                db.add(HubInvestAnswer(answer=body.answer, session_hash=session, created_at=service.now()))
            db.commit()
        except IntegrityError:  # the same session answered twice at once: keep the first
            db.rollback()
    return reply


# --- "Connect me with this firm" -------------------------------------------

class IntroIn(BaseModel):
    """Name, email, optional phone and amount range, and consent. Any other
    field (a BVN, bank details, ID) is refused."""

    model_config = ConfigDict(extra="forbid")

    offer_slug: str = Field(min_length=1, max_length=200)
    partner_id: str | None = Field(default=None, max_length=36)
    name: str = Field(min_length=1, max_length=200)
    email: str = Field(min_length=3, max_length=320)
    phone: str | None = Field(default=None, max_length=40)
    amount_range: str | None = None
    consent: bool = False
    website: str | None = None  # honeypot: people leave it empty
    turnstile_token: str | None = Field(default=None, max_length=2048)


INTRO_REPLY = ("Thank you. We will pass your details to {partner}, who will contact you. "
               "Waterline does not hold money or give advice.")
INTRO_NOTE = "Email sending is switched off for now, so we pass on your details by hand."


@router.post("/intro-requests")
def intro_request(body: IntroIn, request: Request, db: Session = Depends(get_db),
                  brevo: brevo_mod.BrevoClient = Depends(brevo_mod.get_brevo_client)):
    """Stores one request to be connected with the partner covering this
    offer. Sends nothing while sending is off; admin forwards it by hand."""
    _limit(request, "intro")
    offer = db.scalar(select(HubOffer).where(HubOffer.slug == body.offer_slug))
    if offer is None or not service.is_public(offer):
        raise HTTPException(404, "Offer not found")
    t = today()
    d = service.serialize(offer, t)
    block = intros.connect_block(db, d)
    if block is None:
        raise HTTPException(404, "No licensed firm is available for this offer.")
    partner = block["partner"]
    if body.partner_id and body.partner_id != partner["id"]:
        raise HTTPException(409, "The firm for this offer has changed. Reload the page and check the details.")
    reply = {"message": INTRO_REPLY.format(partner=partner["name"]),
             "preview_note": None if intros.sending_possible() else INTRO_NOTE}
    if body.website:
        return reply
    name = " ".join(body.name.split())
    email = body.email.strip().lower()
    phone = " ".join((body.phone or "").split()) or None
    if not name:
        raise HTTPException(422, "Enter your name.")
    if not EMAIL_RE.match(email) or not email_check.syntax_ok(email):
        raise HTTPException(422, "Enter a valid email address.")
    if phone and (not intros.PHONE_RE.match(phone) or sum(c.isdigit() for c in phone) < 7):
        raise HTTPException(422, "Enter a valid phone number, or leave it empty.")
    if body.amount_range and body.amount_range not in intros.AMOUNT_RANGES:
        raise HTTPException(422, "Choose an amount range from the list, or leave it empty.")
    if not body.consent:
        raise HTTPException(422, "Tick the box to agree before we pass on your details.")
    # PR #112's guard: a failed Turnstile check, a repeat or the hourly cap
    # store nothing and get the same answer.
    if not form_guard.turnstile_ok(body.turnstile_token):
        return reply
    now = service.now()
    if intros.repeat_request(db, email, offer.slug, now) or intros.over_hourly_cap(db, now):
        return reply
    if email_check.problem(email):
        raise HTTPException(422, "Enter an email address that can receive mail.")
    p = db.get(HubPartner, partner["id"])
    r = HubIntroRequest(offer_id=offer.id, offer_slug=offer.slug, offer_title=_offer_title(d), instrument_type=offer.instrument_type,
                        partner_id=p.id, partner_name=p.name, name=name, email=email, phone=phone,
                        amount_range=body.amount_range or None, consent_text=block["consent_text"], consent_at=now,
                        status=IntroStatus.NEW, created_at=now)
    db.add(r)
    db.flush()
    sent = intros.send_if_possible(db, r, p, brevo, _sender(db))
    service.log(db, "intro_request", request_id=r.id, offer_id=offer.id, partner_id=p.id, sent=sent)
    db.commit()
    return reply


def _offer_title(d: dict) -> str:
    return " ".join(x for x in (d.get("name"), d.get("series"), d.get("tranche")) if x)[:400]


# --- sign-up, confirmation, preferences, unsubscribe -----------------------

class SignupIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    email: str = Field(min_length=3, max_length=320)
    investor_type: str
    organisation_role: str | None = Field(default=None, max_length=300)
    investment_size: str
    preferred_tenor: str | None = None
    weekly_consent: bool = False
    alert_consent: bool = False
    alert_instruments: list[str] = []
    alert_tenor_bands: list[str] = []
    forward_code: str | None = Field(default=None, max_length=32)
    website: str | None = None  # honeypot: people leave it empty


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _clean_alerts(instruments_: list[str], bands: list[str]) -> tuple[list[str], list[str]]:
    bad = [i for i in instruments_ if i not in ins.TYPES] + [b for b in bands if b not in ins.TENOR_BANDS]
    if bad:
        raise HTTPException(422, f"Unknown alert choice: {', '.join(bad)}")
    return sorted(set(instruments_)), sorted(set(bands))


SIGNUP_REPLY = ("Thank you. Check your inbox for a confirmation link. "
                "You will only get the weekly list after you confirm.")
PREVIEW_NOTE = "Preview: sending is switched off, so no email was sent."


@router.post("/signup")
def signup(body: SignupIn, request: Request, db: Session = Depends(get_db),
           brevo: brevo_mod.BrevoClient = Depends(brevo_mod.get_brevo_client)):
    _limit(request, "signup")
    reply = {"message": SIGNUP_REPLY, "preview_note": None if brevo_mod.SENDING_ENABLED else PREVIEW_NOTE}
    if body.website:
        return reply
    email = body.email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(422, "Enter a valid email address.")
    if body.investor_type not in INVESTOR_TYPES:
        raise HTTPException(422, "Choose an investor type.")
    if body.investment_size not in SIZE_BANDS:
        raise HTTPException(422, "Choose your usual investment size.")
    if body.preferred_tenor and body.preferred_tenor not in ins.PREFERRED_TENOR_BANDS:
        raise HTTPException(422, "Choose a preferred tenor from the list.")
    if not body.weekly_consent:
        raise HTTPException(422, "Tick the box to agree to the weekly email.")
    alerts_on = settings_store.feature_on(db, "alerts")
    inst, bands = _clean_alerts(body.alert_instruments, body.alert_tenor_bands) if alerts_on else ([], [])
    alert_consent = bool(body.alert_consent) and alerts_on
    referred = None
    if body.forward_code and settings_store.feature_on(db, "forwarding"):
        if db.scalar(select(HubSubscriber.id).where(HubSubscriber.forward_code == body.forward_code)):
            referred = body.forward_code

    sub = db.scalar(select(HubSubscriber).where(HubSubscriber.email == email))
    if sub is not None and sub.status == SubscriberStatus.CONFIRMED:
        return reply  # same answer either way: no way to test who is on the list
    now = service.now()
    if sub is None:
        sub = HubSubscriber(email=email, manage_token=secrets.token_urlsafe(24),
                            forward_code=secrets.token_urlsafe(8).replace("-", "a").replace("_", "b")[:10])
        db.add(sub)
    sub.name = body.name.strip()
    sub.investor_type = body.investor_type
    sub.organisation_role = (body.organisation_role or "").strip() or None if body.investor_type != "individual" else None
    sub.investment_size = body.investment_size
    sub.preferred_tenor = body.preferred_tenor or None
    sub.status = SubscriberStatus.PENDING
    sub.weekly_consent = True
    sub.weekly_consent_at = now
    sub.consent_method = "Weekly email box ticked on the sign-up form"
    sub.alert_consent = alert_consent
    sub.alert_consent_at = now if alert_consent else None
    sub.alert_instruments, sub.alert_tenor_bands = inst, bands
    sub.referred_by_code = referred or sub.referred_by_code
    sub.unsubscribed_at = None
    token = secrets.token_urlsafe(32)
    sub.confirm_token_hash = _hash(token)
    db.flush()

    brevo.upsert_contact(subscriber_id=sub.id, email=email, list_ids=[],
                         attributes={"FIRSTNAME": sub.name, "INVESTOR_TYPE": sub.investor_type,
                                     "INVESTMENT_SIZE": sub.investment_size, "CONFIRMED": False})
    subject, text, html = emails.confirmation(sub.name, token, sub.manage_token)
    brevo.send_email(subscriber_id=sub.id, to_email=email, to_name=sub.name, kind="confirmation",
                     subject=subject, html=html, text=text, sender=_sender(db))
    db.commit()
    return reply


def _sender(db: Session) -> dict:
    return {"email": settings_store.get(db, "sender_email") or None, "name": settings_store.get(db, "sender_name")}


class TokenIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)


@router.post("/confirm")
def confirm(body: TokenIn, db: Session = Depends(get_db),
            brevo: brevo_mod.BrevoClient = Depends(brevo_mod.get_brevo_client)):
    sub = db.scalar(select(HubSubscriber).where(HubSubscriber.confirm_token_hash == _hash(body.token)))
    if sub is None or sub.status != SubscriberStatus.PENDING:
        raise HTTPException(404, "This confirmation link is not valid or has already been used.")
    sub.status = SubscriberStatus.CONFIRMED
    sub.confirmed_at = service.now()
    sub.confirm_token_hash = None
    list_id = settings_store.get(db, "brevo_list_id")
    brevo.upsert_contact(subscriber_id=sub.id, email=sub.email, list_ids=[int(list_id)] if str(list_id).isdigit() else [],
                         attributes={"CONFIRMED": True})
    db.commit()
    return {"message": "Thank you. Your email is confirmed.", "manage_token": sub.manage_token}


def _by_manage(db: Session, token: str) -> HubSubscriber:
    sub = db.scalar(select(HubSubscriber).where(HubSubscriber.manage_token == token))
    if sub is None:
        raise HTTPException(404, "This link is not valid.")
    return sub


def _mask(email: str) -> str:
    local, _, domain = email.partition("@")
    return (local[:1] + "•••@" + domain) if local else email


@router.get("/preferences")
def preferences(t: str, db: Session = Depends(get_db)):
    sub = _by_manage(db, t)
    return {
        "name": sub.name, "email": _mask(sub.email), "status": sub.status,
        "weekly_consent": sub.weekly_consent, "alert_consent": sub.alert_consent,
        "alert_instruments": sub.alert_instruments, "alert_tenor_bands": sub.alert_tenor_bands,
        "alerts_available": settings_store.feature_on(db, "alerts"),
    }


class PreferencesIn(BaseModel):
    token: str
    alert_consent: bool = False
    alert_instruments: list[str] = []
    alert_tenor_bands: list[str] = []


@router.post("/preferences")
def update_preferences(body: PreferencesIn, db: Session = Depends(get_db)):
    if not settings_store.feature_on(db, "alerts"):
        raise HTTPException(404, "Alerts are switched off in this preview.")
    sub = _by_manage(db, body.token)
    if sub.status == SubscriberStatus.UNSUBSCRIBED:
        raise HTTPException(409, "You have unsubscribed. Sign up again to get emails.")
    inst, bands = _clean_alerts(body.alert_instruments, body.alert_tenor_bands)
    if body.alert_consent and not sub.alert_consent:
        sub.alert_consent_at = service.now()
    if not body.alert_consent:
        sub.alert_consent_at = None
    sub.alert_consent = body.alert_consent
    sub.alert_instruments, sub.alert_tenor_bands = inst, bands
    db.commit()
    return {"message": "Your alert choices are saved." if body.alert_consent else "Alerts are stopped."}


@router.post("/unsubscribe")
def unsubscribe(body: TokenIn, db: Session = Depends(get_db),
                brevo: brevo_mod.BrevoClient = Depends(brevo_mod.get_brevo_client)):
    sub = _by_manage(db, body.token)
    if sub.status != SubscriberStatus.UNSUBSCRIBED:
        sub.status = SubscriberStatus.UNSUBSCRIBED
        sub.unsubscribed_at = service.now()
        sub.weekly_consent = False
        sub.alert_consent = False
        sub.confirm_token_hash = None
        brevo.unsubscribe_contact(subscriber_id=sub.id, email=sub.email)
        db.commit()
    return {"message": "You are unsubscribed. No more emails will be sent to you."}


# --- attention engine: forwarding and issuer submissions ------------------

@engine_router.post("/forward/{code}/visit", status_code=204, dependencies=[Depends(require_feature("forwarding"))])
def forward_visit(code: str, db: Session = Depends(get_db)):
    """Counts a visit from a forwarding link. Stores the code and time only."""
    if len(code) <= 32 and db.scalar(select(HubSubscriber.id).where(HubSubscriber.forward_code == code)):
        db.add(HubForwardVisit(code=code))
        db.commit()
    return Response(status_code=204)


class SubmissionIn(BaseModel):
    instrument_type: str
    name: str = Field(min_length=1, max_length=300)
    series: str | None = Field(default=None, max_length=200)
    tranche: str | None = Field(default=None, max_length=200)
    opening_date: str | None = None
    closing_date: str | None = None
    fields: dict = {}
    source_url: str | None = None
    website: str | None = None  # honeypot


@submissions_router.post("/submissions")
def submit_offer(body: SubmissionIn, request: Request, db: Session = Depends(get_db)):
    """'Is your offer missing?' Free; offer facts and a source link only.
    Saved as a Draft; nothing appears until Richard approves it."""
    _limit(request, "submission")
    reply = {"message": "Thank you. We will check the source. Nothing is published until it has been checked and approved."}
    if body.website:
        return reply
    if not body.source_url or not body.source_url.strip():
        raise HTTPException(422, "Add a link to the official source. Submissions without a source are not accepted.")
    offer = build_offer(db, body.model_dump(exclude={"website"}), origin="issuer_submission")
    t = today()
    key = checks.identity_key(offer.instrument_type, offer.name, offer.series, offer.tranche, offer.fields)
    for other in db.scalars(select(HubOffer).where(HubOffer.instrument_type == offer.instrument_type)).all():
        if other.id != offer.id and checks.identity_key(other.instrument_type, other.name, other.series, other.tranche, other.fields or {}) == key:
            offer.duplicate_of = other.id
            break
    service.log(db, "submission_received", offer_id=offer.id, duplicate=bool(offer.duplicate_of), date=t.isoformat())
    db.commit()
    return reply


def build_offer(db: Session, data: dict, origin: str, offer: HubOffer | None = None) -> HubOffer:
    """Create or update a row from input. Always leaves it as a Draft."""
    itype = ins.get_type(data.get("instrument_type") or "")
    if itype is None:
        raise HTTPException(422, "This instrument type is not included. Private deals cannot be added.")
    try:
        fields = checks.clean_fields(itype, data.get("fields") or {})
        source = checks.clean_url(data.get("source_url"), "Source")
        opening = checks.clean_date(data.get("opening_date"), "Opening date")
        closing = checks.clean_date(data.get("closing_date"), "Closing date")
        checked = checks.clean_date(data.get("source_checked_on"), "Date checked")
    except checks.InputError as e:
        raise HTTPException(422, str(e)) from None
    name = (data.get("name") or "").strip()
    if not name:
        raise HTTPException(422, f"{itype.name_label} is required.")
    new = offer is None
    if new:
        offer = HubOffer(origin=origin, status=OfferStatus.DRAFT)
    offer.instrument_type = itype.key
    offer.name = name
    offer.series = (data.get("series") or "").strip() or None
    offer.tranche = (data.get("tranche") or "").strip() or None
    offer.opening_date = date.fromisoformat(opening) if opening else None
    offer.closing_date = date.fromisoformat(closing) if closing else None
    offer.fields = fields
    offer.source_url = source
    offer.source_checked_on = date.fromisoformat(checked) if checked else None
    offer.status = OfferStatus.DRAFT
    offer.approved_at = None
    if not offer.slug:
        with db.no_autoflush:
            offer.slug = service.unique_slug(db, offer)
    if new:
        db.add(offer)
    db.flush()
    return offer


# --- attention engine: search pages ---------------------------------------

def _search_site(db: Session) -> dict[str, str]:
    t = today()
    return pages.site([service.serialize(o, t) for o in service.public_offers(db)], preview=True)


def _html(body: str) -> HTMLResponse:
    return HTMLResponse(body, headers={"X-Robots-Tag": "noindex, nofollow, noarchive"})


@pages_router.get("/sitemap.xml", dependencies=[Depends(require_feature("search_pages"))])
def search_sitemap(db: Session = Depends(get_db)):
    return Response(pages.sitemap(list(_search_site(db))), media_type="application/xml",
                    headers={"X-Robots-Tag": "noindex"})


@pages_router.get("/{kind}/{slug}/", response_class=HTMLResponse, dependencies=[Depends(require_feature("search_pages"))])
def search_page(kind: str, slug: str, db: Session = Depends(get_db)):
    if kind not in ("offers", "issuers", "instruments"):
        raise HTTPException(404, "Not found")
    page = _search_site(db).get(f"/{kind}/{slug}/")
    if page is None:
        raise HTTPException(404, "Not found")
    return _html(page)
