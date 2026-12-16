"""Unauthenticated Collections endpoints: public config (including which
segments are live), upload templates, the waitlist, the free School Fee
Tracker's download sign-up, client sign-up, email
verification, login and password reset, and a prospect's unlisted document
pack (/collections/info/<token> on the site reads it from here)."""

import json
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.collections import (
    audit,
    crypto,
    email_check,
    emailer,
    fees,
    form_guard,
    sales_docs,
    segments,
    service,
    settings_store,
    totp,
    upload,
)
from app.collections.audit import Actor
from app.collections.auth import (
    client_ip,
    create_session,
    end_all_sessions,
    end_session,
    rate_limit,
)
from app.collections.models import (
    AuthToken,
    Client,
    ClientStatus,
    ClientUser,
    FeeTrackerDownload,
    OpsUser,
    WaitlistEntry,
)
from app.collections.passwords import hash_password, password_problem, verify_password
from app.collections.phone import normalise_phone
from app.collections.timeutil import utcnow
from app.db import get_db

router = APIRouter(prefix="/collections/public", tags=["collections-public"])

NIGERIAN_STATES = [
    "Abia", "Adamawa", "Akwa Ibom", "Anambra", "Bauchi", "Bayelsa", "Benue", "Borno", "Cross River", "Delta",
    "Ebonyi", "Edo", "Ekiti", "Enugu", "FCT", "Gombe", "Imo", "Jigawa", "Kaduna", "Kano", "Katsina", "Kebbi",
    "Kogi", "Kwara", "Lagos", "Nasarawa", "Niger", "Ogun", "Ondo", "Osun", "Oyo", "Plateau", "Rivers", "Sokoto",
    "Taraba", "Yobe", "Zamfara",
]
VERIFY_TTL = timedelta(hours=48)
RESET_TTL = timedelta(hours=2)
INVITE_TTL = timedelta(days=7)
GENERIC_LOGIN_ERROR = "Email or password is incorrect."
# The same answer whatever happened (sent, already registered, blocked by an
# abuse check), so these forms never reveal which addresses have accounts.
SIGNUP_ANSWER = ("Check your email for a link to confirm your address. "
                 "If you already have an account, log in or reset your password instead.")
RESEND_ANSWER = ("If that address needs confirming, we've sent a new link. "
                 "Check your spam or junk folder if it isn't in your inbox.")
FORGOT_ANSWER = ("If an account exists for that email, we've sent a reset link. "
                 "Check your spam or junk folder if it isn't in your inbox.")


@router.get("/config")
def public_config(db: Session = Depends(get_db)):
    visible = [segments.public_view(db, seg) for seg in segments.SEGMENTS.values()]
    return {
        "contact_email": settings_store.get(db, "contact_email"),
        "contact_whatsapp": settings_store.get(db, "contact_whatsapp"),
        "turnstile_site_key": form_guard.turnstile_site_key(),  # public; None until Turnstile is set up
        "segments": [v for v in visible if v["status"] != segments.STATUS_HIDDEN],
        "states": NIGERIAN_STATES,
    }


def template_response(seg, mode: str, fmt: str) -> Response:
    if mode not in ("new", "update") or fmt not in ("csv", "xlsx"):
        raise HTTPException(404, "Not found.")
    name = f"waterline-collections-{seg.key}-{'balances' if mode == 'new' else 'balance-updates'}.{fmt}"
    headers = {"Content-Disposition": f'attachment; filename="{name}"'}
    if fmt == "csv":
        return Response(upload.template_csv(seg, mode), media_type="text/csv", headers=headers)
    return Response(upload.template_xlsx(seg, mode),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers=headers)


@router.get("/upload-template.{fmt}")
def public_template(fmt: str, segment: str = "school", mode: str = "new", db: Session = Depends(get_db)):
    if segment not in segments.SEGMENTS or segments.status(db, segment) == segments.STATUS_HIDDEN:
        raise HTTPException(404, "Not found.")
    return template_response(segments.get(segment), mode, fmt)


# ---------------------------------------------------------------- waitlist


class WaitlistIn(BaseModel):
    segment: str
    business_name: str = Field(min_length=2, max_length=200)
    business_type: str | None = Field(default=None, max_length=60)
    contact_name: str = Field(min_length=2, max_length=160)
    email: str = Field(min_length=5, max_length=254)
    phone: str | None = None
    note: str | None = Field(default=None, max_length=1000)


@router.post("/waitlist", status_code=201, dependencies=[Depends(rate_limit("waitlist", 5, 3600))])
def join_waitlist(body: WaitlistIn, request: Request, db: Session = Depends(get_db)):
    if body.segment not in segments.SEGMENTS or segments.status(db, body.segment) == segments.STATUS_HIDDEN:
        raise HTTPException(422, "Choose what kind of business you are.")
    errors = {}
    email = body.email.strip().lower()
    if not upload.EMAIL_RE.match(email):
        errors["email"] = "Enter a valid email address."
    phone = None
    if body.phone and body.phone.strip():
        try:
            phone = normalise_phone(body.phone)
        except ValueError:
            errors["phone"] = "Enter a Nigerian mobile number."
    if errors:
        raise HTTPException(422, {"message": "Please fix the highlighted fields.", "fields": errors})
    entry = WaitlistEntry(segment=body.segment, business_name=body.business_name.strip(),
                          business_type=(body.business_type or "").strip() or None, contact_name=body.contact_name.strip(),
                          email=email, phone=phone, note=(body.note or "").strip() or None)
    db.add(entry)
    db.flush()
    audit.record(db, Actor(type="public", ip=client_ip(request)), "waitlist.joined", "WaitlistEntry", entry.id,
                 after={"segment": body.segment, "business_name": entry.business_name})
    seg = segments.get(body.segment)
    emailer.send(db, service._ops_address(), f"Waitlist: {entry.business_name} ({seg.name})",
                 f"{entry.contact_name} from {entry.business_name} ({entry.business_type or seg.name}) joined the waitlist.",
                 kind="ops_waitlist")
    db.commit()
    return {"message": f"Thanks — we'll be in touch as soon as Waterline Collections opens for {seg.name.lower()}."}


# ---------------------------------------------------------------- free School Fee Tracker downloads

FEE_TRACKER_FILES = ("html", "zip")  # the single-file offline copy / the starter pack zip
# The same address asking for the same file again this soon is one download (a double
# click, a retry after a slow connection), not two.
FEE_TRACKER_REPEAT_WINDOW = timedelta(minutes=10)


class FeeTrackerDownloadIn(BaseModel):
    email: str = Field(max_length=254)
    file: str


@router.post("/fee-tracker/downloads", status_code=201,
             dependencies=[Depends(rate_limit("fee-tracker-download", 20, 3600))])
def fee_tracker_download(body: FeeTrackerDownloadIn, response: Response, db: Session = Depends(get_db)):
    """Record a download of the tracker's offline copy: the email (the page asks
    for nothing else) and which file. The file itself is a static download from
    the site, which the page starts once this answers."""
    email = body.email.strip().lower()
    if not upload.EMAIL_RE.match(email):
        raise HTTPException(422, {"message": "Enter a valid email address.", "fields": {"email": "Enter a valid email address."}})
    if body.file not in FEE_TRACKER_FILES:
        raise HTTPException(422, "Choose the offline copy (html) or the starter pack (zip).")
    index = crypto.blind_index(email)
    earlier = db.execute(select(FeeTrackerDownload.file, FeeTrackerDownload.created_at)
                         .where(FeeTrackerDownload.email_index == index)).all()
    cutoff = utcnow() - FEE_TRACKER_REPEAT_WINDOW
    if any(f == body.file and at is not None and at >= cutoff for f, at in earlier):
        response.status_code = 200
        return {"ok": True, "returning": True, "recorded": False}
    db.add(FeeTrackerDownload(email=email, email_index=index, file=body.file))
    db.commit()
    return {"ok": True, "returning": bool(earlier), "recorded": True}


# ---------------------------------------------------------------- sign-up


class FeeProposalIn(BaseModel):
    schedule: dict  # see segments.validate_fee_schedule
    note: str | None = Field(default=None, max_length=1000)


class SignupIn(BaseModel):
    segment: str = "school"
    business_name: str = Field(min_length=2, max_length=200)
    business_type: str
    contact_name: str = Field(min_length=2, max_length=160)
    role: str = Field(min_length=2, max_length=120)
    email: str = Field(min_length=5, max_length=254)
    phone: str
    state: str
    city: str = Field(min_length=2, max_length=80)
    bank_name: str = Field(min_length=2, max_length=120)
    account_number: str
    account_name: str = Field(min_length=2, max_length=200)
    password: str
    accept_terms: bool
    accept_dpa: bool
    accept_privacy: bool
    client_fields: dict[str, str] = {}  # segment-specific, e.g. a lender's licence number
    proposed_fee_percent: float | None = None  # optional: propose a flat fee instead of the default
    fee_note: str | None = Field(default=None, max_length=1000)
    turnstile_token: str | None = None  # Cloudflare Turnstile widget response


def issue_link(db: Session, user: ClientUser, purpose: str, ttl: timedelta) -> str:
    token = crypto.new_token()
    db.add(AuthToken(token_hash=crypto.hash_token(token), purpose=purpose, user_id=user.id, expires_at=utcnow() + ttl))
    return token


def send_verification(db: Session, user: ClientUser) -> None:
    token = issue_link(db, user, "verify_email", VERIFY_TTL)
    emailer.send(
        db, user.email, "Confirm your email for Waterline Collections",
        f"Hello {user.name.split()[0]},\n\nPlease confirm your email address to finish setting up your account:\n\n"
        f"{emailer.site_url('/collections/verify/?token=' + token)}\n\nThis link expires in 48 hours.",
        kind="client_verify_email", client_id=user.client_id,
    )


def _email_taken(db: Session, email: str) -> bool:
    return db.execute(select(ClientUser.id).where(ClientUser.email_index == crypto.blind_index(email))).first() is not None


@router.post("/signup", status_code=201, dependencies=[Depends(rate_limit("signup", 5, 3600))])
def signup(body: SignupIn, request: Request, db: Session = Depends(get_db)):
    if body.segment not in segments.SEGMENTS:
        raise HTTPException(422, "Choose what kind of business you are.")
    seg = segments.get(body.segment)
    if segments.status(db, seg.key) != segments.STATUS_LIVE:
        raise HTTPException(409, {"message": f"We're not open to {seg.name.lower()} yet — join the waitlist and we'll "
                                             "let you know as soon as we are.", "code": "waitlist", "segment": seg.key})
    errors = {}
    email = body.email.strip().lower()
    if not email_check.syntax_ok(email):
        errors["email"] = "Enter a valid email address."
    elif email_check.problem(email):
        errors["email"] = "We can't send email to this address. Check it for typos, or use another address."
    if body.business_type not in seg.client_types:
        errors["business_type"] = "Choose a business type."
    profile = {}
    for col in seg.client_fields:
        try:
            value = upload._value(col, body.client_fields.get(col.name, ""))
        except ValueError as exc:
            errors[col.name] = f"{col.label} {exc}"
            continue
        if value is not None:
            profile[col.name] = value
    proposed = None
    if body.proposed_fee_percent is not None:
        try:
            proposed = segments.validate_fee_schedule({"type": "flat", "percent": body.proposed_fee_percent})
        except segments.FeeInvalid as exc:
            errors["proposed_fee_percent"] = str(exc)
    if body.state not in NIGERIAN_STATES:
        errors["state"] = "Choose a state."
    try:
        phone = normalise_phone(body.phone)
    except ValueError:
        errors["phone"] = "Enter a Nigerian mobile number."
    account_number = body.account_number.strip()
    if not (account_number.isdigit() and len(account_number) == 10):
        errors["account_number"] = "Account number must be 10 digits (NUBAN)."
    problem = password_problem(body.password)
    if problem:
        errors["password"] = problem
    if not (body.accept_terms and body.accept_dpa and body.accept_privacy):
        errors["accept"] = "Please accept the Terms of Service, Data Processing Agreement and Privacy Policy."
    if errors:
        raise HTTPException(422, {"message": "Please fix the highlighted fields.", "fields": errors})
    # From here on every outcome gets the same 201 answer: a failed Turnstile
    # check, an address that already has an account (it gets no email: a
    # stranger may have typed it) or an abuse limit all store and send nothing.
    if not form_guard.turnstile_ok(body.turnstile_token):
        return {"message": SIGNUP_ANSWER}
    if _email_taken(db, email) or not form_guard.may_email(db, form_guard.SIGNUP, email):
        return {"message": SIGNUP_ANSWER}

    now = utcnow()
    client = Client(
        business_name=body.business_name.strip(), segment=seg.key, business_type=body.business_type, state=body.state,
        city=body.city.strip(), status=ClientStatus.PENDING,
        fee_schedule=json.dumps(segments.default_fee_schedule(db, seg.key)),
        profile_extra=json.dumps(profile) if profile else None,
        attribution_days=settings_store.get(db, "default_attribution_days"),
        upload_row_cap=settings_store.get(db, "first_upload_row_cap"),
        bank_name=body.bank_name.strip(), account_number=account_number, account_name=body.account_name.strip(),
        terms_accepted_at=now, dpa_accepted_at=now, privacy_accepted_at=now,
    )
    db.add(client)
    db.flush()
    user = ClientUser(
        client_id=client.id, name=body.contact_name.strip(), email=email, email_index=crypto.blind_index(email),
        phone=phone, job_title=body.role.strip(), role="Owner", password_hash=hash_password(body.password),
    )
    db.add(user)
    db.flush()
    actor = Actor(type="client", id=user.id, ip=client_ip(request), client_id=client.id)
    audit.record(db, actor, "client.signed_up", "Client", client.id,
                 after={"business_name": client.business_name, "segment": seg.key, "business_type": client.business_type,
                        "terms_accepted_at": now, "dpa_accepted_at": now, "privacy_accepted_at": now})
    if proposed and proposed != fees.schedule(client):
        fees.propose(db, client, proposed, body.fee_note, actor)
    send_verification(db, user)
    form_guard.record_send(db, form_guard.SIGNUP, email)
    emailer.send(db, service._ops_address(), f"New Collections sign-up: {client.business_name}",
                 f"{client.business_name} ({client.business_type}, {client.city}, {client.state}) signed up and is waiting "
                 "for approval in ops: Collection → Clients → Waiting for approval.", kind="ops_new_signup", client_id=client.id)
    db.commit()
    return {"message": SIGNUP_ANSWER}


class TokenIn(BaseModel):
    token: str


def _consume(db: Session, token: str, purpose: str) -> tuple[AuthToken, ClientUser]:
    row = db.execute(select(AuthToken).where(AuthToken.token_hash == crypto.hash_token(token))).scalar_one_or_none()
    if row is None or row.purpose != purpose or row.used_at or row.expires_at < utcnow():
        raise HTTPException(400, "This link is invalid or has expired.")
    row.used_at = utcnow()
    return row, db.get(ClientUser, row.user_id)


@router.post("/verify-email", dependencies=[Depends(rate_limit("verify", 20, 3600))])
def verify_email(body: TokenIn, request: Request, db: Session = Depends(get_db)):
    _, user = _consume(db, body.token, "verify_email")
    user.email_verified_at = user.email_verified_at or utcnow()
    audit.record(db, Actor(type="client", id=user.id, ip=client_ip(request), client_id=user.client_id),
                 "user.email_verified", "ClientUser", user.id)
    token = create_session(db, "client", user.id, client_ip(request))
    db.commit()
    return {"token": token}


class EmailIn(BaseModel):
    email: str = Field(max_length=254)
    turnstile_token: str | None = None  # Cloudflare Turnstile widget response


@router.post("/resend-verification", dependencies=[Depends(rate_limit("resend", 5, 3600))])
def resend_verification(body: EmailIn, db: Session = Depends(get_db)):
    if not form_guard.turnstile_ok(body.turnstile_token):
        return {"message": RESEND_ANSWER}
    email = body.email.strip().lower()
    user = db.execute(
        select(ClientUser).where(ClientUser.email_index == crypto.blind_index(email))
    ).scalar_one_or_none()
    if user and not user.email_verified_at and user.is_active and form_guard.may_email(db, form_guard.RESEND, email):
        send_verification(db, user)
        form_guard.record_send(db, form_guard.RESEND, email)
        db.commit()
    return {"message": RESEND_ANSWER}


class LoginIn(BaseModel):
    email: str
    password: str


@router.post("/login", dependencies=[Depends(rate_limit("login", 10, 900))])
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    user = db.execute(
        select(ClientUser).where(ClientUser.email_index == crypto.blind_index(body.email.strip().lower()))
    ).scalar_one_or_none()
    if user is None or not user.is_active or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, GENERIC_LOGIN_ERROR)
    if not user.email_verified_at:
        raise HTTPException(403, {"message": "Please confirm your email first. We can send a new link.", "code": "unverified"})
    if user.client.status == ClientStatus.REJECTED:
        raise HTTPException(403, "This business account was not approved. Contact us if you think this is a mistake.")
    token = create_session(db, "client", user.id, client_ip(request))
    audit.record(db, Actor(type="client", id=user.id, ip=client_ip(request), client_id=user.client_id),
                 "user.logged_in", "ClientUser", user.id)
    db.commit()
    return {"token": token}


@router.post("/logout")
def logout(request: Request, db: Session = Depends(get_db)):
    end_session(db, request)
    db.commit()
    return {"ok": True}


@router.post("/forgot-password", dependencies=[Depends(rate_limit("forgot", 5, 3600))])
def forgot_password(body: EmailIn, db: Session = Depends(get_db)):
    if not form_guard.turnstile_ok(body.turnstile_token):
        return {"message": FORGOT_ANSWER}
    email = body.email.strip().lower()
    user = db.execute(
        select(ClientUser).where(ClientUser.email_index == crypto.blind_index(email))
    ).scalar_one_or_none()
    if user and user.is_active and form_guard.may_email(db, form_guard.FORGOT, email):
        token = issue_link(db, user, "reset_password", RESET_TTL)
        emailer.send(db, user.email, "Reset your Waterline Collections password",
                     f"Someone asked to reset your password. If that was you, use this link within 2 hours:\n\n"
                     f"{emailer.site_url('/collections/reset/?token=' + token)}\n\nIf it wasn't you, ignore this email.",
                     kind="client_reset_password", client_id=user.client_id)
        form_guard.record_send(db, form_guard.FORGOT, email)
        db.commit()
    return {"message": FORGOT_ANSWER}


class ResetIn(BaseModel):
    token: str
    password: str
    purpose: str = "reset_password"  # or "invite" for a teammate setting their first password


@router.post("/reset-password", dependencies=[Depends(rate_limit("reset", 10, 3600))])
def reset_password(body: ResetIn, request: Request, db: Session = Depends(get_db)):
    if body.purpose not in ("reset_password", "invite"):
        raise HTTPException(400, "This link is invalid or has expired.")
    problem = password_problem(body.password)
    if problem:
        raise HTTPException(422, problem)
    _, user = _consume(db, body.token, body.purpose)
    user.password_hash = hash_password(body.password)
    user.email_verified_at = user.email_verified_at or utcnow()  # the link itself proves the address
    end_all_sessions(db, "client", user.id)
    audit.record(db, Actor(type="client", id=user.id, ip=client_ip(request), client_id=user.client_id),
                 "user.password_set", "ClientUser", user.id, after={"via": body.purpose})
    token = create_session(db, "client", user.id, client_ip(request))
    db.commit()
    return {"token": token}


# ---------------------------------------------------------------- ops login (separate auth + TOTP)


class OpsLoginIn(BaseModel):
    email: str
    password: str
    code: str = ""  # only checked for users who have an authenticator set up


@router.post("/ops-login", dependencies=[Depends(rate_limit("ops-login", 5, 900))])
def ops_login(body: OpsLoginIn, request: Request, db: Session = Depends(get_db)):
    user = db.execute(select(OpsUser).where(OpsUser.email == body.email.strip().lower())).scalar_one_or_none()
    ok = user is not None and user.is_active and verify_password(body.password, user.password_hash)
    # An empty totp_secret means an Admin created this user without 2FA.
    if not ok or (user.totp_secret and not totp.verify(user.totp_secret, body.code)):
        raise HTTPException(401, "Email, password or code is incorrect.")
    token = create_session(db, "ops", user.id, client_ip(request))
    audit.record(db, Actor(type="ops", id=user.id, ip=client_ip(request)), "ops.logged_in", "OpsUser", user.id)
    db.commit()
    # persistent: the browser may keep this token past the tab (30-day Ops session)
    return {"token": token, "name": user.name, "role": user.role, "persistent": user.role == "Ops"}


# ---------------------------------------------------------------- a prospect's document pack (unlisted link)

_PACK_HEADERS = {"Cache-Control": "no-store", "X-Robots-Tag": "noindex, nofollow", "Referrer-Policy": "no-referrer"}


def _pack_prospect(db: Session, token: str):
    p = sales_docs.by_token(db, token)
    if p is None:
        raise HTTPException(404, "This link isn't valid any more.")
    return p


@router.get("/info/{token}.pdf", dependencies=[Depends(rate_limit("pack", 120, 3600))])
def pack_pdf(token: str, db: Session = Depends(get_db)):
    p = _pack_prospect(db, token)
    name, data = sales_docs.prospect_pdf(db, p)
    return Response(data, media_type="application/pdf",
                    headers={**_PACK_HEADERS, "Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/info/{token}", dependencies=[Depends(rate_limit("pack", 120, 3600))])
def pack_page(token: str, db: Session = Depends(get_db)):
    """The pack as HTML, for the static page to show. Opening it notes the
    time on the prospect, so ops can see the link was used."""
    p = _pack_prospect(db, token)
    page = sales_docs.render_html(db, p.segment, p.org_name, toolbar=True, pdf_url=sales_docs.pdf_url(token))
    p.doc_viewed_at = utcnow()
    db.commit()
    return Response(json.dumps({"title": sales_docs.title(p.org_name), "html": page}), media_type="application/json",
                    headers=_PACK_HEADERS)
