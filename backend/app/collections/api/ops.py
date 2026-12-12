"""Waterline ops API: approvals, the manual outreach queue, replies,
invoices, templates, config and audit export. Separate auth (password +
TOTP) from clients; ops can never confirm a payment on a client's behalf —
there is deliberately no endpoint for it."""

import csv
import io
import json
from datetime import date, time, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.collections import (
    audit,
    billing,
    crypto,
    fees,
    leads_digest,
    outreach,
    proposal_letter,
    prospects,
    sales_docs,
    segments,
    serialize,
    service,
    settings_store,
    templates,
    totp,
    whatsapp,
)
from app.collections.auth import OpsContext, create_session, end_all_sessions, end_session, require_ops, require_ops_admin
from app.collections.models import (
    AuditLog,
    Client,
    ClientStatus,
    ClientUser,
    DebtorAccount,
    DebtorPayment,
    FeeProposal,
    FeeTrackerDownload,
    InboundMessage,
    Invoice,
    MessageTemplate,
    OpsUser,
    OutreachItem,
    Prospect,
    ProspectList,
    ProspectTouch,
    SegmentSetting,
    UploadBatch,
    WaitlistEntry,
    WaMessage,
    WaTemplate,
)
from app.collections.passwords import hash_password, password_problem, verify_password
from app.collections.phone import normalise_phone
from app.collections.upload import EMAIL_RE
from app.collections.timeutil import (
    in_contact_window,
    lagos_date,
    lagos_datetime,
    utcnow,
)
from app.db import get_db

router = APIRouter(prefix="/collections/ops", tags=["collections-ops"])



def _checklist(client: Client) -> list[str]:
    return [k for k, _ in segments.get(client.segment).checklist]


def _act(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except (service.ActionError, outreach.OutreachRefused, templates.TemplateRejected, fees.ProposalError) as exc:
        raise HTTPException(409, str(exc)) from exc


def _get(db: Session, model, entity_id: str):
    row = db.get(model, entity_id)
    if row is None:
        raise HTTPException(404, "Not found.")
    return row


@router.get("/me")
def me(ctx: OpsContext = Depends(require_ops)):
    return {"id": ctx.user.id, "name": ctx.user.name, "email": ctx.user.email, "role": ctx.user.role}


# ---------------------------------------------------------------- team (ops users)


def _ops_user_out(u: OpsUser) -> dict:
    return {"id": u.id, "name": u.name, "email": u.email, "role": u.role,
            "has_2fa": bool(u.totp_secret), "is_active": u.is_active, "created_at": u.created_at}


class OpsUserIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    email: str = Field(max_length=254)
    role: str = "Ops"
    password: str
    require_2fa: bool = False


@router.get("/team")
def team_list(ctx: OpsContext = Depends(require_ops_admin), db: Session = Depends(get_db)):
    rows = db.execute(select(OpsUser).order_by(OpsUser.created_at)).scalars()
    return [_ops_user_out(u) for u in rows]


@router.post("/team")
def team_create(body: OpsUserIn, ctx: OpsContext = Depends(require_ops_admin), db: Session = Depends(get_db)):
    email = body.email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(422, "Enter a valid email address.")
    if body.role not in ("Ops", "Admin"):
        raise HTTPException(422, "Role must be Ops or Admin.")
    problem = password_problem(body.password)
    if problem:
        raise HTTPException(422, problem)
    if db.execute(select(OpsUser).where(OpsUser.email == email)).scalar_one_or_none():
        raise HTTPException(409, "There is already an ops user with that email.")
    secret = totp.new_secret() if body.require_2fa else ""
    user = OpsUser(name=body.name.strip(), email=email, password_hash=hash_password(body.password),
                   role=body.role, totp_secret=secret)
    db.add(user)
    db.flush()
    audit.record(db, ctx.actor, "ops_user.created", "OpsUser", user.id,
                 after={"email": email, "role": body.role, "has_2fa": bool(secret)})
    db.commit()
    out = _ops_user_out(user)
    if secret:  # shown once, never returned again
        out["totp_secret"] = secret
        out["otpauth_uri"] = totp.provisioning_uri(secret, email)
    return out


class OpsUserActiveIn(BaseModel):
    is_active: bool


@router.put("/team/{user_id}/active")
def team_set_active(user_id: str, body: OpsUserActiveIn, ctx: OpsContext = Depends(require_ops_admin),
                    db: Session = Depends(get_db)):
    user = _get(db, OpsUser, user_id)
    if user.id == ctx.user.id:
        raise HTTPException(409, "You can't deactivate your own account.")
    user.is_active = body.is_active
    if not body.is_active:
        end_all_sessions(db, "ops", user.id)
    audit.record(db, ctx.actor, "ops_user.activated" if body.is_active else "ops_user.deactivated", "OpsUser", user.id)
    db.commit()
    return _ops_user_out(user)


class OpsPasswordIn(BaseModel):
    current_password: str
    new_password: str


@router.post("/me/password")
def change_my_password(body: OpsPasswordIn, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    if not verify_password(body.current_password, ctx.user.password_hash):
        raise HTTPException(403, "Your current password is incorrect.")
    problem = password_problem(body.new_password)
    if problem:
        raise HTTPException(422, problem)
    ctx.user.password_hash = hash_password(body.new_password)
    # A password change ends every existing session for this user (other browsers,
    # long-lived Ops sessions, this one too). The caller gets a fresh session so the
    # tab they changed it from stays signed in.
    end_all_sessions(db, "ops", ctx.user.id)
    db.flush()
    token = create_session(db, "ops", ctx.user.id, ctx.actor.ip)
    audit.record(db, ctx.actor, "ops_user.password_changed", "OpsUser", ctx.user.id)
    db.commit()
    return {"ok": True, "token": token, "persistent": ctx.user.role == "Ops"}


@router.post("/logout")
def logout(request: Request, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    end_session(db, request)
    db.commit()
    return {"ok": True}


@router.get("/overview")
def overview(ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    now = utcnow()
    today = lagos_date(now)
    pending = db.execute(select(func.count()).select_from(Client).where(Client.status == ClientStatus.PENDING)).scalar_one()
    flagged = db.execute(select(func.count()).select_from(Client).where(Client.flagged_at.is_not(None))).scalar_one()
    return {
        "today": today,
        "in_contact_window": in_contact_window(now, settings_store.holidays(db)),
        "contact_window_enforced": bool(settings_store.get(db, "enforce_contact_window")),
        "pending_approvals": pending,
        "flagged_clients": flagged,
        "queue_remaining": outreach.queue_count(db, today),
        "overdue_confirmations": len(billing.overdue_confirmations(db, today)),
        "stale_disputes": len(billing.stale_disputes(db, today)),
        "draft_invoices": db.execute(select(func.count()).select_from(Invoice).where(Invoice.status == "Draft")).scalar_one(),
        "pending_fee_proposals": db.execute(
            select(func.count()).select_from(FeeProposal).where(FeeProposal.status == "Pending")).scalar_one(),
        "new_waitlist": db.execute(
            select(func.count()).select_from(WaitlistEntry).where(WaitlistEntry.status == "New")).scalar_one(),
        "new_prospects_today": len(leads_digest.todays_leads(db, now)),
        "inbox_needs_reply": _inbox_needs_reply(db),
        "fee_tracker_downloads_7d": db.execute(
            select(func.count()).select_from(FeeTrackerDownload)
            .where(FeeTrackerDownload.created_at >= now - timedelta(days=7))).scalar_one(),
    }


def _inbox_needs_reply(db: Session) -> int:
    """People with a message we haven't answered or marked done (the Inbox's Needs reply count)."""
    rows = db.execute(select(InboundMessage.party_type, InboundMessage.party_id, InboundMessage.from_index)
                      .where(InboundMessage.handled_at.is_(None)).distinct()).all()
    return len({(t, i) if t else ("from", f) for t, i, f in rows})


# ---------------------------------------------------------------- clients + approvals


def _client_stats(db: Session, client_id: str) -> dict:
    accounts = db.execute(select(func.count()).select_from(DebtorAccount).where(DebtorAccount.client_id == client_id)).scalar_one()
    recovered = db.execute(
        select(func.coalesce(func.sum(DebtorPayment.amount_confirmed), 0)).where(DebtorPayment.client_id == client_id, DebtorPayment.status == "Confirmed")
    ).scalar_one()
    return {"accounts": accounts, "recovered": int(recovered)}


@router.get("/clients")
def clients(status: str | None = None, flagged: bool = False, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    stmt = select(Client).order_by(Client.created_at.desc())
    if status:
        stmt = stmt.where(Client.status == status)
    if flagged:
        stmt = stmt.where(Client.flagged_at.is_not(None))
    out = []
    for c in db.execute(stmt).scalars():
        row = serialize.client_for_ops(c)
        row.update(_client_stats(db, c.id))
        out.append(row)
    return out


@router.get("/clients/{client_id}")
def client_detail(client_id: str, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    c = _get(db, Client, client_id)
    users = db.execute(select(ClientUser).where(ClientUser.client_id == c.id)).scalars()
    batches = db.execute(select(UploadBatch).where(UploadBatch.client_id == c.id).order_by(UploadBatch.created_at.desc())).scalars()
    row = serialize.client_for_ops(c)
    row.update(_client_stats(db, c.id))
    seg = segments.get(c.segment)
    proposal = fees.pending(db, c.id)
    return {"client": row, "users": [serialize.user(u) for u in users], "batches": [serialize.batch(b) for b in batches],
            "checklist_items": [{"key": k, "label": label} for k, label in seg.checklist],
            "pending_fee_proposal": fees.proposal_view(proposal) if proposal else None}


class VerificationIn(BaseModel):
    notes: str | None = Field(default=None, max_length=5000)
    checklist: dict[str, bool] = {}


@router.put("/clients/{client_id}/verification")
def record_verification(client_id: str, body: VerificationIn, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    c = _get(db, Client, client_id)
    unknown = set(body.checklist) - set(_checklist(c))
    if unknown:
        raise HTTPException(422, f"Unknown checklist items: {', '.join(sorted(unknown))}")
    before = {"notes": c.verification_notes, "checklist": c.verification_checklist}
    c.verification_notes = body.notes
    c.verification_checklist = json.dumps(body.checklist)
    audit.record(db, ctx.actor, "client.verification_recorded", "Client", c.id, client_id=c.id,
                 before=before, after={"notes": body.notes, "checklist": body.checklist})
    db.commit()
    return serialize.client_for_ops(c)


class StatusIn(BaseModel):
    status: str  # Approved / Rejected / Suspended
    reason: str | None = Field(default=None, max_length=1000)


@router.post("/clients/{client_id}/status")
def set_client_status(client_id: str, body: StatusIn, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    c = _get(db, Client, client_id)
    allowed = {
        ClientStatus.APPROVED: {ClientStatus.PENDING, ClientStatus.SUSPENDED, ClientStatus.REJECTED},
        ClientStatus.REJECTED: {ClientStatus.PENDING},
        ClientStatus.SUSPENDED: {ClientStatus.APPROVED},
    }
    if body.status not in allowed or c.status not in allowed[body.status]:
        raise HTTPException(409, f"Can't move a {c.status} client to {body.status}.")
    if body.status in (ClientStatus.REJECTED, ClientStatus.SUSPENDED) and not (body.reason or "").strip():
        raise HTTPException(422, "Give a reason.")
    if body.status == ClientStatus.APPROVED and c.status == ClientStatus.PENDING:
        checklist = json.loads(c.verification_checklist or "{}")
        missing = [k for k in _checklist(c) if not checklist.get(k)]
        if missing:
            raise HTTPException(409, f"Complete the verification checklist first ({', '.join(missing)}).")
    before = c.status
    c.status = body.status
    c.status_reason = (body.reason or "").strip() or None
    if body.status == ClientStatus.APPROVED:
        c.approved_by, c.approved_at = ctx.user.id, utcnow()
    withdrawn = 0
    if body.status == ClientStatus.SUSPENDED:
        # suspension stops outreach immediately, including today's queue
        for item in db.execute(select(OutreachItem).where(OutreachItem.client_id == c.id, OutreachItem.status == "Queued")).scalars():
            item.status, item.skip_reason = "Skipped", "Client suspended"
            withdrawn += 1
    audit.record(db, ctx.actor, f"client.{body.status.lower()}", "Client", c.id, client_id=c.id,
                 before={"status": before}, after={"status": c.status, "reason": c.status_reason, "queue_items_withdrawn": withdrawn})
    messages = {
        ClientStatus.APPROVED: ("Your business is verified", "Good news — we've verified your business. "
                                "Outreach to your uploaded balances will start on each batch's campaign start date."),
        ClientStatus.REJECTED: ("About your Waterline Collections application",
                                f"We weren't able to verify your business. Reason: {c.status_reason}\n\nReply to this email if you'd like to discuss it."),
        ClientStatus.SUSPENDED: ("Your Waterline Collections outreach is paused",
                                 f"We've paused all outreach for your account. Reason: {c.status_reason}\n\nReply to this email to sort it out."),
    }
    subject, text = messages[body.status]
    service.notify_client(db, c.id, subject, text, f"client_{body.status.lower()}")
    db.commit()
    return serialize.client_for_ops(c)


class LimitsIn(BaseModel):
    upload_row_cap: int | None = Field(default=None, ge=1, le=100000)
    fee_schedule: dict | None = None  # see segments.validate_fee_schedule
    attribution_days: int | None = Field(default=None, ge=1, le=365)
    clear_flag: bool = False


@router.put("/clients/{client_id}/limits")
def set_limits(client_id: str, body: LimitsIn, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    c = _get(db, Client, client_id)
    changes = body.model_dump(exclude_unset=True, exclude={"clear_flag"})
    if ("fee_schedule" in changes or "attribution_days" in changes) and ctx.user.role != "Admin":
        raise HTTPException(403, "Only Waterline Admin can change fees.")
    if "fee_schedule" in changes:
        try:
            changes["fee_schedule"] = json.dumps(segments.validate_fee_schedule(changes["fee_schedule"]))
        except segments.FeeInvalid as exc:
            raise HTTPException(422, str(exc)) from exc
    before = {k: getattr(c, k) for k in changes}
    for k, v in changes.items():
        setattr(c, k, v)
    if body.clear_flag:
        before["flagged_reason"] = c.flagged_reason
        c.flagged_reason = c.flagged_at = None
    audit.record(db, ctx.actor, "client.limits_changed", "Client", c.id, client_id=c.id, before=before,
                 after={**changes, "flag_cleared": body.clear_flag})
    db.commit()
    return serialize.client_for_ops(c)


@router.post("/clients/{client_id}/anonymise")
def anonymise_client_data(client_id: str, ctx: OpsContext = Depends(require_ops_admin), db: Session = Depends(get_db)):
    """Honour a client's deletion request: anonymise every debtor account."""
    c = _get(db, Client, client_id)
    rows = db.execute(select(DebtorAccount).where(DebtorAccount.client_id == c.id)).scalars().all()
    for account in rows:
        billing.anonymise_account(db, account, ctx.actor, "client deletion request")
    audit.record(db, ctx.actor, "client.data_deleted", "Client", c.id, client_id=c.id, after={"accounts": len(rows)})
    db.commit()
    return {"anonymised": len(rows)}


# ---------------------------------------------------------------- queue


def _queue_row(db: Session, item: OutreachItem, account: DebtorAccount, client: Client) -> dict:
    row = serialize.outreach_item(item)
    row.update({
        "debtor_name": account.debtor_name, "phone": account.phone, "has_email": bool(account.email),
        "reference_code": account.reference_code, "client_name": client.business_name, "account_status": account.status,
    })
    if account.phone and item.status == "Queued":
        # SMS only: WhatsApp goes out from the portal (Send on WhatsApp), never a wa.me link
        row["links"] = {"sms": outreach.links(account.phone, item.rendered_text)["sms"]}
    return row


@router.post("/queue/build")
def build_queue(ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    result = outreach.build_queue(db)
    db.commit()
    return result


@router.get("/queue")
def queue(day: date | None = None, status: str | None = None, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    now = utcnow()
    day = day or lagos_date(now)
    stmt = (
        select(OutreachItem, DebtorAccount, Client)
        .join(DebtorAccount, DebtorAccount.id == OutreachItem.account_id)
        .join(Client, Client.id == OutreachItem.client_id)
        .where(OutreachItem.queue_date == day)
        .order_by(Client.business_name, OutreachItem.created_at)
    )
    if status:
        stmt = stmt.where(OutreachItem.status == status)
    rows = db.execute(stmt).all()
    wa_on = whatsapp.connected(db)
    approved = whatsapp.approved_set(db) if wa_on else set()
    wa_status = {w.outreach_item_id: w for w in db.execute(select(WaMessage).where(
        WaMessage.outreach_item_id.in_([i.id for i, _, _ in rows]))).scalars()} if rows else {}
    items = []
    for i, a, c in rows:
        row = _queue_row(db, i, a, c)
        values = json.loads(i.render_values) if i.render_values else None
        row["wa_ready"] = bool(wa_on and values is not None and a.phone and (
            c.segment, i.template_key, i.template_version, whatsapp.variant_for(values)) in approved)
        row["wa_blocked"] = None if row["wa_ready"] else _wa_blocked(wa_on, values, a, c, i)
        w = wa_status.get(i.id)
        row["wa_status"] = w.status if w else None
        row["wa_error"] = w.error if w else None
        items.append(row)
    return {
        "date": day,
        "whatsapp_connected": wa_on,
        "in_contact_window": in_contact_window(now, settings_store.holidays(db)),
        "contact_window_enforced": bool(settings_store.get(db, "enforce_contact_window")),
        "items": items,
        "skip_reasons": outreach.SKIP_REASONS,
        "reply_categories": outreach.REPLY_CATEGORIES,
    }


def _wa_blocked(wa_on: bool, values, account: DebtorAccount, client: Client, item: OutreachItem) -> str:
    """Why a queued message can't go on WhatsApp from the portal yet."""
    if not wa_on:
        return "WhatsApp isn't connected yet."
    if not account.phone:
        return "There's no phone number for this person."
    if values is None:
        return "This message was queued before WhatsApp sending existed, so it can't go on WhatsApp."
    name = whatsapp._meta_name(client.segment, item.template_key, item.template_version, whatsapp.variant_for(values))
    return f"WhatsApp hasn't approved this message's template ({name}) yet."


class SentIn(BaseModel):
    channel: str


def _commit_then_raise(db: Session, fn, *args, **kwargs):
    """Rule refusals may still have changed state (an ineligible item gets
    pulled from the queue), so keep that before reporting the refusal."""
    try:
        result = fn(*args, **kwargs)
    except outreach.OutreachRefused as exc:
        db.commit()
        raise HTTPException(409, str(exc)) from exc
    db.commit()
    return result


@router.post("/queue/{item_id}/sent")
def mark_sent(item_id: str, body: SentIn, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    item = _get(db, OutreachItem, item_id)
    _commit_then_raise(db, outreach.mark_sent, db, item, body.channel, ctx.actor)
    return _queue_row(db, item, db.get(DebtorAccount, item.account_id), db.get(Client, item.client_id))


class SkipIn(BaseModel):
    reason: str
    note: str | None = None


@router.post("/queue/{item_id}/skip")
def skip(item_id: str, body: SkipIn, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    item = _get(db, OutreachItem, item_id)
    _commit_then_raise(db, outreach.skip, db, item, body.reason, body.note, ctx.actor)
    return _queue_row(db, item, db.get(DebtorAccount, item.account_id), db.get(Client, item.client_id))


class ReplyIn(BaseModel):
    category: str
    note: str | None = None


@router.post("/queue/{item_id}/reply")
def log_reply(item_id: str, body: ReplyIn, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    item = _get(db, OutreachItem, item_id)
    _act(outreach.log_reply, db, item, body.category, body.note, ctx.actor)
    db.commit()
    return _queue_row(db, item, db.get(DebtorAccount, item.account_id), db.get(Client, item.client_id))


@router.get("/replies")
def replies(days: int = 14, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    since = utcnow() - timedelta(days=days)
    rows = db.execute(
        select(OutreachItem, DebtorAccount, Client)
        .join(DebtorAccount, DebtorAccount.id == OutreachItem.account_id)
        .join(Client, Client.id == OutreachItem.client_id)
        .where(OutreachItem.replied_at >= since)
        .order_by(OutreachItem.replied_at.desc())
    ).all()
    return [_queue_row(db, i, a, c) for i, a, c in rows]


@router.get("/accounts/search")
def search_accounts(q: str, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    """Find a debtor by reference code or phone (e.g. to log a reply that came
    in later). Reference codes and phone blind indexes are exact matches."""
    q = q.strip()
    conditions = [DebtorAccount.reference_code == q.upper()]
    try:
        conditions.append(DebtorAccount.phone_index == crypto.blind_index(normalise_phone(q)))
    except ValueError:
        pass
    rows = db.execute(select(DebtorAccount).where(or_(*conditions)).limit(50)).scalars().all()
    out = []
    for a in rows:
        row = serialize.account(a, ops=True)
        row["client_name"] = a.client.business_name
        last = db.execute(
            select(OutreachItem).where(OutreachItem.account_id == a.id, OutreachItem.status == "Sent")
            .order_by(OutreachItem.sent_at.desc())
        ).scalars().first()
        row["last_sent_item_id"] = last.id if last else None
        out.append(row)
    return out


@router.post("/accounts/{account_id}/reissue-link")
def reissue_link(account_id: str, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    account = _get(db, DebtorAccount, account_id)
    if account.anonymised_at:
        raise HTTPException(409, "This account has been anonymised.")
    service.reissue_token(db, account, ctx.actor)
    db.commit()
    return {"link": outreach.debtor_link(account)}


# ---------------------------------------------------------------- follow-ups


@router.get("/follow-ups")
def follow_ups(ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    today = lagos_date(utcnow())

    def with_account(row: dict, account_id: str) -> dict:
        a = db.get(DebtorAccount, account_id)
        row["reference_code"], row["client_name"] = a.reference_code, a.client.business_name
        return row

    overdue = [with_account(serialize.payment(p, with_proof=False), p.account_id) for p in billing.overdue_confirmations(db, today)]
    stale = [with_account(serialize.dispute(d), d.account_id) for d in billing.stale_disputes(db, today)]
    rejected = db.execute(
        select(DebtorPayment).where(DebtorPayment.status == "Rejected", DebtorPayment.updated_at >= utcnow() - timedelta(days=14))
        .order_by(DebtorPayment.updated_at.desc())
    ).scalars().all()
    return {
        "overdue_confirmations": overdue,
        "stale_disputes": stale,
        "recent_rejections": [with_account(serialize.payment(p, with_proof=False), p.account_id) for p in rejected],
    }


# ---------------------------------------------------------------- invoices


@router.get("/invoices")
def invoices(status: str | None = None, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    stmt = select(Invoice).order_by(Invoice.period_start.desc(), Invoice.created_at.desc())
    if status:
        stmt = stmt.where(Invoice.status == status)
    out = []
    for inv in db.execute(stmt).scalars():
        row = serialize.invoice(inv)
        row["client_name"] = db.get(Client, inv.client_id).business_name
        out.append(row)
    return out


@router.get("/invoices/{invoice_id}")
def invoice_detail(invoice_id: str, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    inv = _get(db, Invoice, invoice_id)
    row = serialize.invoice(inv, lines=True)
    row["client_name"] = db.get(Client, inv.client_id).business_name
    return row


class DraftIn(BaseModel):
    month: date  # any day in the month to invoice


@router.post("/invoices/draft")
def draft(body: DraftIn, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    drafted = billing.draft_invoices(db, body.month, ctx.actor)
    db.commit()
    return [serialize.invoice(i) for i in drafted]


@router.post("/invoices/{invoice_id}/issue")
def issue(invoice_id: str, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    inv = _get(db, Invoice, invoice_id)
    _act(billing.issue_invoice, db, inv, ctx.actor, lagos_date(utcnow()))
    db.commit()
    return serialize.invoice(inv)


@router.post("/invoices/{invoice_id}/paid")
def paid(invoice_id: str, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    inv = _get(db, Invoice, invoice_id)
    _act(billing.mark_invoice_paid, db, inv, ctx.actor)
    db.commit()
    return serialize.invoice(inv)


# ---------------------------------------------------------------- templates + config (Admin)


@router.get("/templates")
def list_templates(segment: str | None = None, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    templates.ensure_defaults(db)
    db.commit()
    stmt = select(MessageTemplate).order_by(MessageTemplate.segment, MessageTemplate.key, MessageTemplate.language,
                                             MessageTemplate.version.desc())
    if segment:
        stmt = stmt.where(MessageTemplate.segment == segment)
    return [{"id": t.id, "segment": t.segment, "key": t.key, "language": t.language, "version": t.version,
             "body": t.body, "is_active": t.is_active, "created_by": t.created_by, "created_at": t.created_at}
            for t in db.execute(stmt).scalars()]


class TemplateIn(BaseModel):
    body: str = Field(min_length=20, max_length=1000)
    language: str = "en"


@router.post("/templates/{segment}/{key}")
def save_template(segment: str, key: str, body: TemplateIn, ctx: OpsContext = Depends(require_ops_admin),
                  db: Session = Depends(get_db)):
    tpl = _act(templates.new_version, db, segment, key, body.body.strip(), body.language, ctx.user.id)
    audit.record(db, ctx.actor, "template.versioned", "MessageTemplate", tpl.id,
                 after={"segment": segment, "key": key, "version": tpl.version})
    db.commit()
    return {"id": tpl.id, "segment": tpl.segment, "key": tpl.key, "version": tpl.version}


# ---------------------------------------------------------------- segments (switch on/off, Admin)


def _segment_row(db: Session, seg: segments.Segment) -> dict:
    row = segments.setting(db, seg.key)
    clients = db.execute(select(func.count()).select_from(Client).where(Client.segment == seg.key)).scalar_one()
    waiting = db.execute(
        select(func.count()).select_from(WaitlistEntry).where(WaitlistEntry.segment == seg.key, WaitlistEntry.status == "New")
    ).scalar_one()
    fee = segments.default_fee_schedule(db, seg.key)
    return {
        "key": seg.key, "name": seg.name, "tagline": seg.tagline, "status": segments.status(db, seg.key),
        "default_status": seg.default_status, "client_types": list(seg.client_types), "terms": seg.terms,
        "columns": [{"name": c.name, "required": c.required, "label": c.label} for c in seg.columns],
        "checklist": [{"key": k, "label": label} for k, label in seg.checklist],
        "base_policy": seg.policy, "policy": segments.policy(db, seg.key),
        "policy_overrides": json.loads(row.policy_overrides) if row and row.policy_overrides else {},
        "default_fee": fee, "default_fee_text": segments.describe_fee(fee),
        "requires_policy_review": seg.requires_policy_review,
        "policy_reviewed_at": row.policy_reviewed_at if row else None,
        "clients": clients, "waitlist_new": waiting,
    }


@router.get("/segments")
def list_segments(ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    return [_segment_row(db, seg) for seg in segments.SEGMENTS.values()]


class SegmentIn(BaseModel):
    status: str | None = None  # hidden / waitlist / live
    policy_overrides: dict | None = None  # stricter-only; {} clears
    default_fee_schedule: dict | None = None
    confirm_policy_review: bool = False  # Admin confirms counsel has reviewed this segment's conduct policy


@router.put("/segments/{key}")
def update_segment(key: str, body: SegmentIn, ctx: OpsContext = Depends(require_ops_admin), db: Session = Depends(get_db)):
    """Switch a segment on (live), to a waitlist, or hide it, and tune its
    policy/fee. Existing clients of a segment keep working whatever its
    status — status only controls the landing page and new sign-ups."""
    if key not in segments.SEGMENTS:
        raise HTTPException(404, "Not found.")
    seg = segments.get(key)
    row = segments.setting(db, key)
    before = _segment_row(db, seg)
    if row is None:
        row = SegmentSetting(key=key, status=seg.default_status)
        db.add(row)
    if body.confirm_policy_review:
        row.policy_reviewed_at, row.policy_reviewed_by = utcnow(), ctx.user.id
    if body.policy_overrides is not None:
        try:
            clean = segments.validate_policy_override(seg, body.policy_overrides)
        except segments.PolicyInvalid as exc:
            raise HTTPException(422, str(exc)) from exc
        row.policy_overrides = json.dumps(clean) if clean else None
    if body.default_fee_schedule is not None:
        try:
            row.default_fee_schedule = json.dumps(segments.validate_fee_schedule(body.default_fee_schedule))
        except segments.FeeInvalid as exc:
            raise HTTPException(422, str(exc)) from exc
    if body.status is not None:
        if body.status not in segments.STATUSES:
            raise HTTPException(422, "Status must be hidden, waitlist or live.")
        if body.status == segments.STATUS_LIVE and seg.requires_policy_review and not row.policy_reviewed_at:
            raise HTTPException(409, f"{seg.name} can't go live until an Admin confirms its conduct policy and "
                                     "templates have been reviewed (by counsel).")
        row.status = body.status
    row.updated_by = ctx.user.id
    db.flush()
    after = _segment_row(db, seg)
    keys = ("status", "policy_overrides", "default_fee")
    audit.record(db, ctx.actor, "segment.updated", "Segment", key,
                 before={k: before[k] for k in keys},
                 after={**{k: after[k] for k in keys}, "policy_review_confirmed": body.confirm_policy_review})
    db.commit()
    return after


# ---------------------------------------------------------------- fee proposals (Admin decides)


@router.get("/fee-proposals")
def fee_proposals(status: str = "Pending", ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    stmt = select(FeeProposal).order_by(FeeProposal.created_at.desc())
    if status != "All":
        stmt = stmt.where(FeeProposal.status == status)
    out = []
    for p in db.execute(stmt).scalars():
        row = fees.proposal_view(p)
        client = db.get(Client, p.client_id)
        current = fees.schedule(client)
        row.update(client_name=client.business_name, segment=client.segment,
                   current=current, current_text=segments.describe_fee(current))
        out.append(row)
    return out


class DecisionIn(BaseModel):
    approve: bool
    note: str | None = Field(default=None, max_length=1000)


@router.post("/fee-proposals/{proposal_id}/decide")
def decide_fee(proposal_id: str, body: DecisionIn, ctx: OpsContext = Depends(require_ops_admin),
               db: Session = Depends(get_db)):
    proposal = _get(db, FeeProposal, proposal_id)
    _act(fees.decide, db, proposal, body.approve, body.note, ctx.actor)
    db.commit()
    return fees.proposal_view(proposal)


# ---------------------------------------------------------------- waitlist


@router.get("/waitlist")
def waitlist(segment: str | None = None, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    stmt = select(WaitlistEntry).order_by(WaitlistEntry.created_at.desc())
    if segment:
        stmt = stmt.where(WaitlistEntry.segment == segment)
    return [{"id": w.id, "segment": w.segment, "business_name": w.business_name, "business_type": w.business_type,
             "contact_name": w.contact_name, "email": w.email, "phone": w.phone, "note": w.note, "status": w.status,
             "created_at": w.created_at} for w in db.execute(stmt).scalars()]


class WaitlistStatusIn(BaseModel):
    status: str  # New / Contacted / Invited


@router.post("/waitlist/{entry_id}/status")
def waitlist_status(entry_id: str, body: WaitlistStatusIn, ctx: OpsContext = Depends(require_ops),
                    db: Session = Depends(get_db)):
    if body.status not in ("New", "Contacted", "Invited"):
        raise HTTPException(422, "Status must be New, Contacted or Invited.")
    entry = _get(db, WaitlistEntry, entry_id)
    before = entry.status
    entry.status = body.status
    audit.record(db, ctx.actor, "waitlist.status_changed", "WaitlistEntry", entry.id,
                 before={"status": before}, after={"status": body.status})
    db.commit()
    return {"id": entry.id, "status": entry.status}


# ---------------------------------------------------------------- free School Fee Tracker downloads


@router.get("/fee-tracker-downloads")
def fee_tracker_downloads(ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    """Every download of the tracker's offline copy from /fee-tracker/, newest first,
    with the email given. `returning` marks an address that had downloaded before."""
    rows = db.execute(select(FeeTrackerDownload)
                      .order_by(FeeTrackerDownload.created_at, FeeTrackerDownload.id)).scalars().all()
    seen: set[str] = set()
    out = []
    for r in rows:
        out.append({"id": r.id, "email": r.email, "file": r.file, "created_at": r.created_at,
                    "returning": r.email_index in seen})
        seen.add(r.email_index)
    out.reverse()
    week_ago = utcnow() - timedelta(days=7)
    return {
        "total": len(rows),
        "unique_emails": len(seen),
        "html": sum(1 for r in rows if r.file == "html"),
        "zip": sum(1 for r in rows if r.file == "zip"),
        "last_7_days": sum(1 for r in rows if r.created_at and r.created_at >= week_ago),
        "downloads": out[:1000],
    }


# ---------------------------------------------------------------- prospects (Waterline's own sales outreach)


def _prospect_row(db: Session, p: Prospect) -> dict:
    wa = prospects.whatsapp_number(p)
    return {
        "id": p.id, "list_id": p.list_id, "segment": p.segment, "org_name": p.org_name, "org_type": p.org_type,
        "city": p.city, "address": p.address, "contact_name": p.contact_name, "contact_role": p.contact_role,
        "contact_confirmed": p.contact_confirmed, "email": p.email, "phone": p.phone, "phone_note": p.phone_note,
        "whatsapp": wa, "fit": p.fit, "fit_note": p.fit_note, "source": p.source, "status": p.status,
        "notes": p.notes, "next_follow_up": p.next_follow_up, "last_contacted_at": p.last_contacted_at,
        "unanswered": prospects.unanswered_count(db, p), "created_at": p.created_at,
        "pack_available": sales_docs.available(p.segment), "pack_url": sales_docs.link_of(p),
        "pack_viewed_at": p.doc_viewed_at,
    }


def _touch_row(t: ProspectTouch, names: dict, wa: dict | None = None) -> dict:
    w = (wa or {}).get(t.wa_message_id) if t.wa_message_id else None
    return {"id": t.id, "channel": t.channel, "template_key": t.template_key, "subject": t.subject, "body": t.body,
            "status": t.status, "error": t.error, "by": names.get(t.ops_user_id), "created_at": t.created_at,
            "wa_status": w.status if w else None, "wa_error": w.error if w else None}


def _prospect_act(db: Session, fn, *args, **kwargs):
    try:
        result = fn(*args, **kwargs)
    except prospects.ProspectRefused as exc:
        db.commit()  # keep a failed-send record
        raise HTTPException(409, str(exc)) from exc
    return result


NO_LIST = "none"  # list_id filter value for prospects on no list (e.g. added by hand)


@router.get("/prospects")
def list_prospects(list_id: str | None = None, status: str | None = None, segment: str | None = None,
                   sort: str = "newest", ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    """Newest first by default (date added), so new leads are on top;
    sort=fit orders by fit, then name. list_id=none: prospects on no list."""
    lists = db.execute(select(ProspectList).order_by(ProspectList.created_at)).scalars().all()
    stmt = select(Prospect)
    if list_id == NO_LIST:
        stmt = stmt.where(Prospect.list_id.is_(None))
    elif list_id:
        stmt = stmt.where(Prospect.list_id == list_id)
    if status:
        stmt = stmt.where(Prospect.status == status)
    if segment:
        stmt = stmt.where(Prospect.segment == segment)
    if sort == "fit":
        fit_order = {"High": 0, "Medium": 1, "Low": 2}
        rows = sorted(db.execute(stmt).scalars(), key=lambda p: (fit_order.get(p.fit or "", 3), p.org_name.lower()))
    else:
        rows = db.execute(stmt.order_by(Prospect.created_at.desc(), Prospect.org_name)).scalars().all()
    return {
        "lists": [{"id": pl.id, "name": pl.name, "description": pl.description} for pl in lists],
        "statuses": list(prospects.STATUSES),
        "prospects": [_prospect_row(db, p) for p in rows],
    }


class ProspectIn(BaseModel):
    list_id: str | None = None
    segment: str
    org_name: str = Field(min_length=2, max_length=200)
    org_type: str | None = Field(None, max_length=300)
    city: str | None = Field(None, max_length=80)
    address: str | None = Field(None, max_length=300)
    contact_name: str | None = Field(None, max_length=160)
    contact_role: str | None = Field(None, max_length=120)
    contact_confirmed: bool = False
    email: str | None = Field(None, max_length=254)
    phone: str | None = Field(None, max_length=30)
    phone_note: str | None = Field(None, max_length=120)
    fit: str | None = None
    fit_note: str | None = Field(None, max_length=300)
    source: str | None = Field(None, max_length=300)
    status: str = "New"
    notes: str | None = Field(None, max_length=4000)
    next_follow_up: date | None = None


def _apply_prospect(db: Session, p: Prospect, body: ProspectIn) -> None:
    data = body.model_dump()
    for k in ("org_type", "city", "address", "contact_name", "contact_role", "email", "phone", "phone_note",
              "fit_note", "source", "notes"):
        data[k] = (data[k] or "").strip() or None
    if data["segment"] not in segments.SEGMENTS:
        raise HTTPException(422, "Unknown segment.")
    if data["status"] not in prospects.STATUSES:
        raise HTTPException(422, "Unknown status.")
    if data["fit"] not in (None, "", *prospects.FITS):
        raise HTTPException(422, "Fit must be High, Medium or Low.")
    data["fit"] = data["fit"] or None
    if data["email"]:
        data["email"] = data["email"].lower()
        if not EMAIL_RE.match(data["email"]):
            raise HTTPException(422, "That email address doesn't look right.")
    if data["phone"]:
        try:
            data["phone"] = normalise_phone(data["phone"])
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    if data["list_id"] and db.get(ProspectList, data["list_id"]) is None:
        raise HTTPException(422, "Unknown list.")
    for k, v in data.items():
        setattr(p, k, v)


@router.post("/prospects", status_code=201)
def create_prospect(body: ProspectIn, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    p = Prospect()
    _apply_prospect(db, p, body)
    db.add(p)
    db.flush()
    audit.record(db, ctx.actor, "prospect.created", "Prospect", p.id, after={"org_name": p.org_name})
    db.commit()
    return _prospect_row(db, p)


@router.put("/prospects/{prospect_id}")
def update_prospect(prospect_id: str, body: ProspectIn, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    p = _get(db, Prospect, prospect_id)
    before = {"status": p.status, "contact_confirmed": p.contact_confirmed}
    _apply_prospect(db, p, body)
    audit.record(db, ctx.actor, "prospect.updated", "Prospect", p.id, before=before,
                 after={"status": p.status, "contact_confirmed": p.contact_confirmed})
    db.commit()
    return _prospect_row(db, p)


@router.delete("/prospects/{prospect_id}")
def delete_prospect(prospect_id: str, ctx: OpsContext = Depends(require_ops_admin), db: Session = Depends(get_db)):
    """Erase an organisation and its history (e.g. on request). To stop
    contact but remember not to try again, set "Do not contact" instead."""
    p = _get(db, Prospect, prospect_id)
    db.execute(ProspectTouch.__table__.delete().where(ProspectTouch.prospect_id == p.id))
    db.delete(p)
    audit.record(db, ctx.actor, "prospect.deleted", "Prospect", prospect_id)
    db.commit()
    return {"deleted": prospect_id}


@router.get("/prospects/{prospect_id}")
def get_prospect(prospect_id: str, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    p = _get(db, Prospect, prospect_id)
    touches = db.execute(select(ProspectTouch).where(ProspectTouch.prospect_id == p.id)
                         .order_by(ProspectTouch.created_at.desc())).scalars().all()
    names = {u.id: u.name for u in db.execute(select(OpsUser)).scalars()}
    blocked = {}
    for channel in prospects.OUTBOUND:
        try:
            prospects.check_can_message(db, p, channel)
        except prospects.ProspectRefused as exc:
            blocked[channel] = str(exc)
    wa_ids = [t.wa_message_id for t in touches if t.wa_message_id]
    wa = {w.id: w for w in db.execute(select(WaMessage).where(WaMessage.id.in_(wa_ids))).scalars()} if wa_ids else {}
    return {"prospect": _prospect_row(db, p), "touches": [_touch_row(t, names, wa) for t in touches],
            "drafts": prospects.drafts(db, p, ctx.user.name), "blocked": blocked,
            "whatsapp": prospects.wa_status(db, p)}


@router.get("/prospects/{prospect_id}/letter")
def prospect_letter_draft(prospect_id: str, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    """A proposal letter pre-filled for this organisation, for ops to edit."""
    p = _get(db, Prospect, prospect_id)
    return {"prospect": _prospect_row(db, p), "letter": proposal_letter.draft(db, p, ctx.user.name, lagos_date(utcnow()))}


class LetterIn(BaseModel):
    date: str = ""
    recipient: str = ""
    subject: str = ""
    body: str = ""
    signoff: str = ""


def _letter(body: LetterIn) -> dict:
    try:
        return proposal_letter.clean(body.model_dump())
    except proposal_letter.LetterError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/prospects/{prospect_id}/letter.docx")
def prospect_letter_docx(prospect_id: str, body: LetterIn, ctx: OpsContext = Depends(require_ops),
                         db: Session = Depends(get_db)):
    """The edited letter as a Word document; kept in the prospect's History."""
    p = _get(db, Prospect, prospect_id)
    letter = _letter(body)
    data = proposal_letter.to_docx(db, letter)
    proposal_letter.record(db, p, letter, "Downloaded as Word", ctx.user.id)
    audit.record(db, ctx.actor, "prospect.letter", "Prospect", p.id, after={"format": "docx"})
    db.commit()
    name = proposal_letter.filename(p, lagos_date(utcnow()))
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/prospects/{prospect_id}/letter/printed")
def prospect_letter_printed(prospect_id: str, body: LetterIn, ctx: OpsContext = Depends(require_ops),
                            db: Session = Depends(get_db)):
    """Printing / Save as PDF happens in the browser; this keeps the text in History."""
    p = _get(db, Prospect, prospect_id)
    letter = _letter(body)
    proposal_letter.record(db, p, letter, "Printed or saved as PDF", ctx.user.id)
    audit.record(db, ctx.actor, "prospect.letter", "Prospect", p.id, after={"format": "print"})
    db.commit()
    return {"ok": True}


# ---------------------------------------------------------------- sales documents (document packs)


def _pack_segment(segment: str) -> str:
    if not sales_docs.available(segment):
        raise HTTPException(404, "There's no document pack for that segment.")
    return segment


@router.get("/sales-docs")
def sales_docs_library(ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    """The document library: one pack per segment, with its fee and the
    WhatsApp document template's approval status."""
    have = {(r.segment, r.key): r.status for r in db.execute(select(WaTemplate)).scalars()}
    out = []
    for seg in sales_docs.SEGMENTS:
        fee = sales_docs.fee_info(db, seg)
        out.append({"segment": seg, "name": segments.get(seg).name, "pages": list(sales_docs.PAGES), "fee_text": fee["text"],
                    "segment_status": segments.status(db, seg),
                    "wa_template": {"name": prospects.wa_template_name(seg, prospects.PACK_KEY),
                                    "status": have.get((prospects.wa_segment(seg), prospects.PACK_KEY), "NOT_SUBMITTED")}})
    return {"packs": out}


@router.get("/sales-docs/{segment}/preview")
def sales_docs_preview(segment: str, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    seg = _pack_segment(segment)
    return {"html": sales_docs.render_html(db, seg), "title": sales_docs.title(sales_docs.SAMPLE_ORG[seg])}


@router.get("/sales-docs/{segment}/pack.pdf")
def sales_docs_sample_pdf(segment: str, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    name, data = sales_docs.sample_pdf(db, _pack_segment(segment))
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"'})


def _prospect_pack(db: Session, prospect_id: str) -> Prospect:
    p = _get(db, Prospect, prospect_id)
    if not sales_docs.available(p.segment):
        raise HTTPException(409, "There's no document pack for this kind of organisation yet.")
    return p


@router.get("/prospects/{prospect_id}/pack")
def prospect_pack(prospect_id: str, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    """The pack filled in for this organisation, for the preview page."""
    p = _prospect_pack(db, prospect_id)
    return {"prospect": _prospect_row(db, p), "html": sales_docs.render_html(db, p.segment, p.org_name),
            "title": sales_docs.title(p.org_name), "filename": sales_docs.filename(p.org_name),
            "pages": list(sales_docs.PAGES), "fee_text": sales_docs.fee_info(db, p.segment)["text"]}


@router.get("/prospects/{prospect_id}/pack.pdf")
def prospect_pack_pdf(prospect_id: str, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    """The PDF that's attached to emails and WhatsApp. Kept in History."""
    p = _prospect_pack(db, prospect_id)
    name, data = sales_docs.prospect_pdf(db, p)
    sales_docs.record_printed(db, p, ctx.user.id, "Downloaded the PDF")
    audit.record(db, ctx.actor, "prospect.pack", "Prospect", p.id, after={"format": "pdf"})
    db.commit()
    return Response(data, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.post("/prospects/{prospect_id}/pack/printed")
def prospect_pack_printed(prospect_id: str, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    """Printing / Save as PDF happens in the browser; this keeps a note in History."""
    p = _prospect_pack(db, prospect_id)
    sales_docs.record_printed(db, p, ctx.user.id, "Printed or saved as PDF")
    audit.record(db, ctx.actor, "prospect.pack", "Prospect", p.id, after={"format": "print"})
    db.commit()
    return {"ok": True}


@router.post("/prospects/{prospect_id}/pack/link")
def prospect_pack_link(prospect_id: str, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    """The organisation's unlisted link to its pack (made the first time)."""
    p = _prospect_pack(db, prospect_id)
    created = not p.doc_token
    url = sales_docs.ensure_link(db, p)
    if created:
        audit.record(db, ctx.actor, "prospect.pack_link_created", "Prospect", p.id)
    db.commit()
    return {"url": url, "created": created}


@router.delete("/prospects/{prospect_id}/pack/link")
def prospect_pack_link_off(prospect_id: str, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    """Turn the link off: it stops working at once. A new one (a different
    address) is made the next time it's needed."""
    p = _get(db, Prospect, prospect_id)
    sales_docs.turn_off_link(db, p)
    audit.record(db, ctx.actor, "prospect.pack_link_off", "Prospect", p.id)
    db.commit()
    return {"url": None}


class ProspectEmailIn(BaseModel):
    subject: str
    body: str
    template_key: str = "custom"
    attach_pack: bool = False  # the document pack as a PDF attachment
    include_link: bool = False  # a line with the organisation's pack link
    ai_assisted: bool = False  # the text started as a "Draft with AI" draft (then edited by ops)


@router.post("/prospects/{prospect_id}/email")
def email_prospect(prospect_id: str, body: ProspectEmailIn, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    p = _get(db, Prospect, prospect_id)
    touch = _prospect_act(db, prospects.send_email, db, p, subject=body.subject, body=body.body,
                          key=body.template_key[:20], ops_user_id=ctx.user.id, attach_pack=body.attach_pack,
                          include_link=body.include_link)
    audit.record(db, ctx.actor, "prospect.emailed", "Prospect", p.id,
                 after={"subject": touch.subject, "pack_attached": body.attach_pack, "pack_link": body.include_link,
                        "ai_assisted": body.ai_assisted})
    db.commit()
    return {"touch_id": touch.id, "status": p.status}


class ProspectWhatsAppIn(BaseModel):
    body: str
    template_key: str = "custom"
    attach_pack: bool = False  # outside the 24-hour window: the approved document-pack template
    include_link: bool = False  # only inside the window (typed text)
    ai_assisted: bool = False  # the typed text started as a "Draft with AI" draft


@router.post("/prospects/{prospect_id}/whatsapp")
def prospect_whatsapp(prospect_id: str, body: ProspectWhatsAppIn, ctx: OpsContext = Depends(require_ops),
                      db: Session = Depends(get_db)):
    """Send on WhatsApp from the portal: the approved intro/follow-up template,
    or typed text while their 24-hour window is open. Kept in History."""
    p = _get(db, Prospect, prospect_id)
    touch = _prospect_act(db, prospects.send_whatsapp, db, p, body=body.body, key=body.template_key[:20],
                          sender_name=ctx.user.name, ops_user_id=ctx.user.id, attach_pack=body.attach_pack,
                          include_link=body.include_link)
    audit.record(db, ctx.actor, "prospect.whatsapp_sent", "Prospect", p.id,
                 after={"touch": touch.id, "wa_message": touch.wa_message_id, "template": touch.template_key,
                        "pack_attached": body.attach_pack, "pack_link": body.include_link,
                        "ai_assisted": body.ai_assisted})
    db.commit()
    return {"touch_id": touch.id, "status": p.status}


class ProspectLogIn(BaseModel):
    channel: str  # Call / Reply / Note
    body: str


@router.post("/prospects/{prospect_id}/log")
def prospect_log(prospect_id: str, body: ProspectLogIn, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    p = _get(db, Prospect, prospect_id)
    touch = _prospect_act(db, prospects.log_touch, db, p, channel=body.channel, body=body.body, ops_user_id=ctx.user.id)
    audit.record(db, ctx.actor, "prospect.logged", "Prospect", p.id, after={"channel": body.channel})
    db.commit()
    return {"touch_id": touch.id, "status": p.status}


@router.get("/config")
def get_config(ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    return settings_store.all_values(db)


class ConfigIn(BaseModel):
    value: object


@router.put("/config/{key}")
def set_config(key: str, body: ConfigIn, ctx: OpsContext = Depends(require_ops_admin), db: Session = Depends(get_db)):
    before = settings_store.get(db, key)
    try:
        value = settings_store.clean_value(key, body.value)
        settings_store.set_value(db, key, value, ctx.user.id)
    except KeyError as exc:
        raise HTTPException(404, "Unknown setting.") from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    audit.record(db, ctx.actor, "config.changed", "Config", key, before=before, after=value)
    db.commit()
    return {"key": key, "value": value}


# ---------------------------------------------------------------- audit + jobs


@router.get("/audit")
def audit_log(client_id: str | None = None, action: str | None = None, limit: int = 200,
              ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    stmt = select(AuditLog).order_by(AuditLog.id.desc()).limit(min(limit, 1000))
    if client_id:
        stmt = stmt.where(AuditLog.client_id == client_id)
    if action:
        stmt = stmt.where(AuditLog.action.like(f"{action}%"))
    return [_audit_row(r) for r in db.execute(stmt).scalars()]


def _audit_row(r: AuditLog) -> dict:
    return {"id": r.id, "created_at": r.created_at, "actor_type": r.actor_type, "actor_id": r.actor_id,
            "client_id": r.client_id, "action": r.action, "entity": r.entity, "entity_id": r.entity_id,
            "before": r.before, "after": r.after, "ip": r.ip}


@router.get("/audit.csv")
def audit_export(client_id: str | None = None, start: date | None = None, end: date | None = None,
                 ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    stmt = select(AuditLog).order_by(AuditLog.id)
    if client_id:
        stmt = stmt.where(AuditLog.client_id == client_id)
    if start:
        stmt = stmt.where(AuditLog.created_at >= lagos_datetime(start, time(0, 0)))
    if end:
        stmt = stmt.where(AuditLog.created_at < lagos_datetime(end + timedelta(days=1), time(0, 0)))
    out = io.StringIO()
    writer = csv.writer(out)
    cols = ["id", "created_at", "actor_type", "actor_id", "client_id", "action", "entity", "entity_id", "before", "after", "ip"]
    writer.writerow(cols)
    for r in db.execute(stmt).scalars():
        row = _audit_row(r)
        writer.writerow([row[c] for c in cols])
    audit.record(db, ctx.actor, "audit.exported", "AuditLog", None, client_id=client_id,
                 after={"start": start, "end": end})
    db.commit()
    return Response(out.getvalue(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="collections-audit.csv"'})


@router.post("/jobs/daily")
def run_daily(ctx: OpsContext = Depends(require_ops_admin), db: Session = Depends(get_db)):
    result = billing.run_daily(db)
    db.commit()
    return result
