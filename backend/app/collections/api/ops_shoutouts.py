"""Ops console: school and estate shoutouts, and client consent records.

Workflow: pick an approved school or estate client → write the post (or
start it with "Draft with AI", /facebook/ai-shoutout) → make the share image
and caption (the image is drawn in the browser and uploaded) → a person
clicks Approve → publish to the Facebook Page through the Facebook flow
(ops_facebook._do_publish, so it shows in the Facebook tab too) and/or
download the pack (image + caption) to post by hand to WhatsApp Status or a
Channel.

Who can approve and publish: the same rule as Facebook posts. Admins always;
Ops only when Config → facebook_posts_need_approval is false.

Consent records never block anything: a shoutout can be drafted, approved
and published without one. Every response carries reminders to get the
client's permission first. Copy naming a debtor, or with any phone number
other than Waterline's own, is refused on every save, approval and publish.
"""

from datetime import date

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.collections import ai_drafts, audit, emailer, facebook, shoutouts, storage
from app.collections.api.ops_facebook import _do_publish, can_publish, need_approval
from app.collections.auth import OpsContext, require_ops
from app.collections.models import Client, ClientConsent, ClientStatus, FbPost, OpsUser, Shoutout
from app.collections.shoutouts import UnsafeShoutout
from app.collections.timeutil import lagos_date, utcnow
from app.db import get_db

router = APIRouter(prefix="/collections/ops", tags=["collections-ops"])

EDITABLE = ("Draft", "Approved", "Failed")
PUBLISHABLE = ("Approved", "Failed")


def _names(db: Session) -> dict:
    return {u.id: u.name for u in db.execute(select(OpsUser)).scalars()}


def _client(db: Session, client_id: str) -> Client:
    c = db.get(Client, client_id)
    if c is None:
        raise HTTPException(404, "Not found.")
    return c


def _get(db: Session, shoutout_id: str) -> Shoutout:
    s = db.get(Shoutout, shoutout_id)
    if s is None:
        raise HTTPException(404, "Not found.")
    return s


def _check(db: Session, *texts) -> None:
    try:
        shoutouts.check_copy(db, *texts)
    except UnsafeShoutout as exc:
        raise HTTPException(422, str(exc)) from exc


def _texts(s: Shoutout) -> tuple:
    return (s.body, s.headline, s.quote, s.quote_by, s.caption)


def _out(db: Session, s: Shoutout, ctx: OpsContext, names: dict, clients: dict | None = None) -> dict:
    c = (clients or {}).get(s.client_id) or db.get(Client, s.client_id)
    consent = shoutouts.current_consent(db, s.client_id)
    fb = db.get(FbPost, s.fb_post_id) if s.fb_post_id else None
    approver = can_publish(db, ctx)
    mine = s.created_by == ctx.user.id or ctx.user.role == "Admin"
    return {
        "id": s.id, "client_id": s.client_id, "client_name": c.business_name if c else None,
        "segment": c.segment if c else None, "body": s.body, "headline": s.headline, "quote": s.quote,
        "quote_by": s.quote_by, "uses_logo": s.uses_logo, "uses_photo": s.uses_photo, "caption": s.caption,
        "image_url": storage.signed_url(s.image_key), "has_image": bool(s.image_key), "ai_assisted": s.ai_assisted,
        "status": s.status, "error": s.error,
        "created_by": names.get(s.created_by), "approved_by": names.get(s.approved_by), "approved_at": s.approved_at,
        "published_by": names.get(s.published_by), "published_at": s.published_at,
        "pack_downloaded_at": s.pack_downloaded_at, "created_at": s.created_at, "updated_at": s.updated_at,
        "facebook": {"status": fb.status, "permalink": fb.permalink} if fb else None,
        "consent_on_record": consent is not None,
        "reminders": shoutouts.reminders(c, consent, uses_logo=s.uses_logo, has_quote=bool(s.quote),
                                         uses_photo=s.uses_photo) if c else [],
        "can_edit": s.status in EDITABLE and mine,
        "can_approve": s.status == "Draft" and approver,
        "can_publish": s.status in PUBLISHABLE and approver,
        "can_download": s.status in ("Approved", "Published"),
        "can_delete": s.status in EDITABLE and mine,
    }


# ---------------------------------------------------------------- consent records


class ConsentIn(BaseModel):
    consented_by: str = Field(min_length=2, max_length=160)
    consented_by_role: str | None = Field(default=None, max_length=120)
    consented_on: date
    how: str | None = None
    allow_name: bool = False
    allow_logo: bool = False
    allow_quote: bool = False
    allow_photo: bool = False
    note: str | None = Field(default=None, max_length=2000)

    @field_validator("how")
    @classmethod
    def _how(cls, v):
        if v in (None, ""):
            return None
        if v not in shoutouts.CONSENT_HOW:
            raise ValueError("Pick how they agreed from the list.")
        return v


@router.get("/clients/{client_id}/consent")
def client_consent(client_id: str, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    c = _client(db, client_id)
    names = _names(db)
    rows = shoutouts.consents(db, c.id)
    return {"current": shoutouts.consent_out(rows[0] if rows else None, names),
            "history": [shoutouts.consent_out(r, names) for r in rows], "how_options": list(shoutouts.CONSENT_HOW),
            "reminders": shoutouts.reminders(c, rows[0] if rows else None)}


@router.post("/clients/{client_id}/consent", status_code=201)
def record_consent(client_id: str, body: ConsentIn, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    """Adds a consent record (the newest one is in force). To withdraw, record one with nothing ticked."""
    c = _client(db, client_id)
    if body.consented_on > lagos_date(utcnow()):
        raise HTTPException(422, "The date they agreed can't be in the future.")
    r = ClientConsent(client_id=c.id, consented_by=body.consented_by.strip(),
                      consented_by_role=(body.consented_by_role or "").strip() or None, consented_on=body.consented_on,
                      how=body.how, allow_name=body.allow_name, allow_logo=body.allow_logo, allow_quote=body.allow_quote,
                      allow_photo=body.allow_photo, note=(body.note or "").strip() or None, recorded_by=ctx.user.id,
                      created_at=utcnow())  # not the DB clock: two records in one transaction must still order
    db.add(r)
    db.flush()
    audit.record(db, ctx.actor, "client.consent_recorded", "Client", c.id, client_id=c.id,
                 after={"consent_id": r.id, "consented_on": r.consented_on, "how": r.how, "name": r.allow_name,
                        "logo": r.allow_logo, "quote": r.allow_quote, "photo": r.allow_photo})
    db.commit()
    return shoutouts.consent_out(r, _names(db))


# ---------------------------------------------------------------- shoutouts


@router.get("/shoutouts")
def list_shoutouts(ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    names = _names(db)
    cls = db.execute(select(Client).where(Client.status == ClientStatus.APPROVED, Client.segment.in_(shoutouts.SEGMENTS))
                     .order_by(Client.business_name)).scalars().all()
    by_id = {c.id: c for c in cls}
    clients = []
    for c in cls:
        consent = shoutouts.current_consent(db, c.id)
        clients.append({"id": c.id, "name": c.business_name, "city": c.city, "segment": c.segment,
                        "segment_label": ai_drafts.segment_label(c.segment), "logo_url": c.logo_url,
                        "consent": shoutouts.consent_out(consent, names)})
    rows = db.execute(select(Shoutout).order_by(Shoutout.created_at.desc()).limit(200)).scalars().all()
    return {"clients": clients, "connected": facebook.connected(db), "need_approval": need_approval(db),
            "can_approve": can_publish(db, ctx),
            "links": {"school": emailer.site_url("/collections/schools/"), "estate": emailer.site_url("/collections/estates/")},
            "shoutouts": [_out(db, s, ctx, names, by_id) for s in rows]}


@router.get("/clients/{client_id}/shoutouts")
def client_shoutouts(client_id: str, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    """The shoutout history shown on the client."""
    c = _client(db, client_id)
    names = _names(db)
    rows = db.execute(select(Shoutout).where(Shoutout.client_id == c.id).order_by(Shoutout.created_at.desc())).scalars()
    consent = shoutouts.current_consent(db, c.id)
    return {"shoutouts": [_out(db, s, ctx, names, {c.id: c}) for s in rows],
            "consent": shoutouts.consent_out(consent, names), "reminders": shoutouts.reminders(c, consent)}


async def _read_image(file: UploadFile | None) -> bytes | None:
    if file is None or not file.filename:
        return None
    data = await file.read(storage.MAX_BYTES + 1)
    if len(data) > storage.MAX_BYTES:
        raise HTTPException(413, "The image is larger than 5 MB.")
    try:
        if storage.sniff(data) not in ("jpg", "png"):
            raise storage.FileRejected("")
    except storage.FileRejected as exc:
        raise HTTPException(422, "Use a JPG or PNG image (5 MB max).") from exc
    return data


def _fields(body: str, headline: str, quote: str, quote_by: str, caption: str) -> dict:
    body = (body or "").replace("\r\n", "\n").strip()
    if not body:
        raise HTTPException(422, "Write the shoutout first.")
    out = {"body": body, "headline": (headline or "").strip() or None, "quote": (quote or "").replace("\r\n", "\n").strip() or None,
           "quote_by": (quote_by or "").strip() or None, "caption": (caption or "").replace("\r\n", "\n").strip() or None}
    for key, limit in (("body", shoutouts.MAX_BODY), ("caption", shoutouts.MAX_CAPTION),
                       ("headline", shoutouts.MAX_HEADLINE), ("quote", shoutouts.MAX_QUOTE), ("quote_by", 160)):
        if out[key] and len(out[key]) > limit:
            raise HTTPException(422, f"The {key.replace('_', ' ')} is too long ({limit} characters max).")
    return out


@router.post("/shoutouts", status_code=201)
async def create_shoutout(
    client_id: str = Form(...),
    body: str = Form(""),
    headline: str = Form(""),
    quote: str = Form(""),
    quote_by: str = Form(""),
    caption: str = Form(""),
    uses_logo: bool = Form(False),
    uses_photo: bool = Form(False),
    ai_assisted: bool = Form(False),
    image: UploadFile | None = File(None),
    ctx: OpsContext = Depends(require_ops),
    db: Session = Depends(get_db),
):
    c = db.get(Client, client_id)
    if not shoutouts.eligible(c):
        raise HTTPException(404, "Pick an approved school or estate client.")
    f = _fields(body, headline, quote, quote_by, caption)
    _check(db, *f.values())
    data = await _read_image(image)
    s = Shoutout(client_id=c.id, **f, uses_logo=uses_logo, uses_photo=uses_photo, ai_assisted=ai_assisted,
                 image_key=storage.save(data, "shoutouts") if data else None, status="Draft", created_by=ctx.user.id)
    db.add(s)
    db.flush()
    audit.record(db, ctx.actor, "shoutout.created", "Shoutout", s.id, client_id=c.id,
                 after={"image": bool(s.image_key), "ai_assisted": ai_assisted,
                        "consent_on_record": shoutouts.current_consent(db, c.id) is not None})
    db.commit()
    return _out(db, s, ctx, _names(db))


@router.put("/shoutouts/{shoutout_id}")
async def update_shoutout(
    shoutout_id: str,
    body: str = Form(""),
    headline: str = Form(""),
    quote: str = Form(""),
    quote_by: str = Form(""),
    caption: str = Form(""),
    uses_logo: bool = Form(False),
    uses_photo: bool = Form(False),
    ai_assisted: bool = Form(False),
    remove_image: bool = Form(False),
    image: UploadFile | None = File(None),
    ctx: OpsContext = Depends(require_ops),
    db: Session = Depends(get_db),
):
    s = _get(db, shoutout_id)
    if s.status not in EDITABLE or (s.created_by != ctx.user.id and ctx.user.role != "Admin"):
        raise HTTPException(409, f"This shoutout is {s.status.lower()}, so it can't be edited.")
    f = _fields(body, headline, quote, quote_by, caption)
    _check(db, *f.values())
    for k, v in f.items():
        setattr(s, k, v)
    s.uses_logo, s.uses_photo, s.ai_assisted = uses_logo, uses_photo, s.ai_assisted or ai_assisted
    data = await _read_image(image)
    if data or remove_image:
        old = s.image_key
        s.image_key = storage.save(data, "shoutouts") if data else None
        storage.delete(old)
    was = s.status
    # Any change needs a fresh approval.
    s.status, s.approved_by, s.approved_at, s.error = "Draft", None, None, None
    audit.record(db, ctx.actor, "shoutout.edited", "Shoutout", s.id, client_id=s.client_id,
                 before={"status": was}, after={"image": bool(s.image_key), "ai_assisted": s.ai_assisted})
    db.commit()
    return _out(db, s, ctx, _names(db))


def _require_ready(s: Shoutout) -> None:
    if not s.image_key:
        raise HTTPException(422, "Make the share image first.")
    if not s.caption:
        raise HTTPException(422, "Write the caption first.")


@router.post("/shoutouts/{shoutout_id}/approve")
def approve_shoutout(shoutout_id: str, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    """A person's approval of the exact text, image and caption. Doesn't post anything."""
    s = _get(db, shoutout_id)
    if not can_publish(db, ctx):
        raise HTTPException(403, "Shoutouts need an Admin's approval.")
    if s.status != "Draft":
        raise HTTPException(409, f"This shoutout is {s.status.lower()}.")
    _require_ready(s)
    _check(db, *_texts(s))
    s.status, s.approved_by, s.approved_at = "Approved", ctx.user.id, utcnow()
    consent = shoutouts.current_consent(db, s.client_id)
    audit.record(db, ctx.actor, "shoutout.approved", "Shoutout", s.id, client_id=s.client_id,
                 after={"consent_on_record": consent is not None, "consent_id": consent.id if consent else None})
    db.commit()
    return _out(db, s, ctx, _names(db))


@router.post("/shoutouts/{shoutout_id}/publish")
def publish_shoutout(shoutout_id: str, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    """Posts the approved image and caption to the Facebook Page through the Facebook flow."""
    s = _get(db, shoutout_id)
    if not can_publish(db, ctx):
        raise HTTPException(403, "Only someone who can publish Facebook posts can publish a shoutout.")
    if s.status not in PUBLISHABLE:
        raise HTTPException(409, "Approve the shoutout first." if s.status == "Draft" else f"This shoutout is {s.status.lower()}.")
    _require_ready(s)
    _check(db, *_texts(s))
    if not facebook.connected(db):
        raise HTTPException(409, "The Facebook Page isn't connected yet. An Admin connects it under Channels. "
                                 "You can still download the pack.")
    src = storage.path_for(s.image_key)
    if src is None:
        raise HTTPException(422, "The share image is missing. Make it again.")
    # The Facebook post gets its own copy of the image: deleting the post there mustn't remove the shoutout's.
    copy = storage.save(src.read_bytes(), "facebook")
    p = db.get(FbPost, s.fb_post_id) if s.fb_post_id else None
    if p is not None and p.status == "Failed":  # retry: the same Facebook post, with the current caption and image
        storage.delete(p.image_key)
        p.message, p.image_key = s.caption, copy
    else:
        p = FbPost(message=s.caption, link=None, image_key=copy, status="Draft", created_by=s.created_by)
        db.add(p)
        db.flush()
        audit.record(db, ctx.actor, "facebook.post_created", "FbPost", p.id, after={"image": True, "shoutout_id": s.id})
    s.fb_post_id = p.id
    db.flush()
    try:
        _do_publish(db, p, ctx)  # safety check, then Facebook; commits and raises 502 on a Facebook failure
    except HTTPException as exc:
        if exc.status_code == 502:
            s = _get(db, shoutout_id)
            s.status, s.error, s.fb_post_id = "Failed", str(exc.detail)[:1000], p.id
            audit.record(db, ctx.actor, "shoutout.publish_failed", "Shoutout", s.id, client_id=s.client_id,
                         after={"error": s.error})
            db.commit()
        raise
    p.approved_by = s.approved_by  # the shoutout's Approve is the approval of this post
    s.status, s.error, s.published_by, s.published_at = "Published", None, ctx.user.id, utcnow()
    audit.record(db, ctx.actor, "shoutout.published", "Shoutout", s.id, client_id=s.client_id,
                 after={"fb_post": p.id, "permalink": p.permalink})
    db.commit()
    return _out(db, s, ctx, _names(db))


@router.get("/shoutouts/{shoutout_id}/pack.zip")
def shoutout_pack(shoutout_id: str, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    """Image + caption for posting by hand to WhatsApp Status or a Channel (the Cloud API can't post there)."""
    s = _get(db, shoutout_id)
    if s.status not in ("Approved", "Published"):
        raise HTTPException(409, "Approve the shoutout first.")
    _require_ready(s)
    _check(db, *_texts(s))
    c = _client(db, s.client_id)
    try:
        data = shoutouts.build_pack(c, s)
    except (FileNotFoundError, storage.FileRejected) as exc:
        raise HTTPException(422, "The share image is missing. Edit the shoutout and make it again.") from exc
    s.pack_downloaded_at = utcnow()
    audit.record(db, ctx.actor, "shoutout.pack_downloaded", "Shoutout", s.id, client_id=s.client_id)
    db.commit()
    return Response(data, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{shoutouts.pack_name(c)}"'})


@router.delete("/shoutouts/{shoutout_id}")
def delete_shoutout(shoutout_id: str, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    s = _get(db, shoutout_id)
    if s.status not in EDITABLE or (s.created_by != ctx.user.id and ctx.user.role != "Admin"):
        raise HTTPException(409, f"This shoutout is {s.status.lower()}, so it can't be deleted.")
    storage.delete(s.image_key)
    audit.record(db, ctx.actor, "shoutout.deleted", "Shoutout", s.id, client_id=s.client_id, before={"status": s.status})
    db.delete(s)
    db.commit()
    return {"deleted": shoutout_id}
