"""Private hub admin API: entry, checks, approval, the weekly approval list,
the weekly measures report, exports, drafts and settings.

Every route needs the existing admin API credentials (HTTP Basic,
`require_admin`: 401 without them, closed in production if they are not
configured). No preview password. Nothing here sends, posts or schedules
anything.
"""

from datetime import date

from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.hub import brevo as brevo_mod
from app.hub import buy_routes, checks, demand, emails, exports, how_to_buy, importer, intros, reports, service, settings_store, test_data
from app.hub import instruments as ins
from app.hub.api_public import build_offer, require_feature, today
from app.hub.models import (
    HubDraft, HubEdition, HubEmailOutbox, HubEvent, HubForwardVisit, HubIntroRequest, HubOffer, HubPartner, HubRoute, HubSubscriber,
    IntroStatus, OfferStatus, SubscriberStatus,
)
from app.hub.timeutil import EDITION_TIMING, EDITION_WEEKDAY_NAME, next_edition_date
from app.security import require_admin

router = APIRouter(prefix="/hub/admin", tags=["hub-admin"], dependencies=[Depends(require_admin)])


def _get(db: Session, offer_id: str) -> HubOffer:
    offer = db.get(HubOffer, offer_id)
    if offer is None:
        raise HTTPException(404, "Row not found")
    return offer


def _with_checks(db: Session, offer: HubOffer, all_rows: list[HubOffer], t: date) -> dict:
    d = service.serialize(offer, t, admin=True)
    d["checks"] = checks.approval_checks(offer, t, all_rows)
    d["can_approve"] = offer.status == OfferStatus.DRAFT and not checks.has_errors(d["checks"])
    return d


# --- rows --------------------------------------------------------------------

@router.get("/offers")
def list_offers(db: Session = Depends(get_db)):
    t = today()
    rows = db.scalars(select(HubOffer).order_by(HubOffer.created_at)).all()
    return {"today_lagos": t.isoformat(), "offers": [_with_checks(db, o, rows, t) for o in rows]}


class OfferIn(BaseModel):
    instrument_type: str
    name: str
    series: str | None = None
    tranche: str | None = None
    opening_date: str | None = None
    closing_date: str | None = None
    fields: dict = {}
    source_url: str | None = None
    source_checked_on: str | None = None
    notes: str | None = None
    is_test_data: bool = False


@router.post("/offers")
def create_offer(body: OfferIn, db: Session = Depends(get_db)):
    offer = build_offer(db, body.model_dump(), origin="admin")
    offer.notes = body.notes
    offer.is_test_data = body.is_test_data
    service.log(db, "offer_created", offer_id=offer.id)
    db.commit()
    t = today()
    return _with_checks(db, offer, db.scalars(select(HubOffer)).all(), t)


@router.put("/offers/{offer_id}")
def update_offer(offer_id: str, body: OfferIn, db: Session = Depends(get_db)):
    """Saving a change returns the row to Draft: it must be approved again."""
    offer = _get(db, offer_id)
    was_public = service.is_public(offer)
    build_offer(db, body.model_dump(), origin=offer.origin, offer=offer)
    offer.notes = body.notes
    offer.is_test_data = offer.is_test_data or body.is_test_data  # test rows stay marked
    service.log(db, "offer_updated", offer_id=offer.id, unpublished=was_public)
    db.commit()
    return _with_checks(db, offer, db.scalars(select(HubOffer)).all(), today())


@router.delete("/offers/{offer_id}")
def delete_offer(offer_id: str, db: Session = Depends(get_db)):
    offer = _get(db, offer_id)
    if offer.approved_at is not None or offer.status != OfferStatus.DRAFT:
        raise HTTPException(409, "Only unpublished drafts can be deleted. Withdraw a published row instead.")
    db.delete(offer)
    service.log(db, "offer_deleted", offer_id=offer_id)
    db.commit()
    return {"deleted": offer_id}


@router.post("/offers/{offer_id}/approve")
def approve_offer(offer_id: str, db: Session = Depends(get_db)):
    offer = _get(db, offer_id)
    if offer.status != OfferStatus.DRAFT:
        raise HTTPException(409, "Only a Draft can be approved.")
    t = today()
    issues = checks.approval_checks(offer, t, db.scalars(select(HubOffer)).all())
    if checks.has_errors(issues):
        raise HTTPException(422, {"message": "This row cannot be approved yet.", "checks": issues})
    offer.status = OfferStatus.APPROVED
    offer.approved_at = service.now()
    service.log(db, "offer_approved", offer_id=offer.id, warnings=[i["code"] for i in issues])
    db.commit()
    return _with_checks(db, offer, db.scalars(select(HubOffer)).all(), t)


def _apply_update(db: Session, draft: HubOffer, t: date, all_rows: list[HubOffer]) -> HubOffer:
    """Approve an imported change (a Draft marked as the possible duplicate
    of a published row) as an update to that row: the published row takes
    the Draft's facts, keeps its address, and is approved again; the Draft
    is removed, so no second public row appears. The usual approval checks
    run on the Draft first (the published row it replaces is not counted as
    a duplicate). Raises HTTPException when it cannot be applied."""
    if draft.status != OfferStatus.DRAFT or draft.approved_at is not None:
        raise HTTPException(409, "Only a Draft can be approved as an update.")
    live = db.get(HubOffer, draft.duplicate_of) if draft.duplicate_of else None
    if live is None or not service.is_public(live) or live.status == OfferStatus.WITHDRAWN:
        raise HTTPException(409, "This Draft is not an update to a published row. Use Approve instead.")
    if live.instrument_type != draft.instrument_type:
        raise HTTPException(409, "The Draft and the published row are different instrument types.")
    others = [o for o in all_rows if o.id != live.id]
    issues = checks.approval_checks(draft, t, others)
    if checks.has_errors(issues):
        raise HTTPException(422, {"message": "This update cannot be approved yet.", "checks": issues})
    changed = importer.changes(live, {
        "name": draft.name, "series": draft.series, "tranche": draft.tranche,
        "opening_date": draft.opening_date.isoformat() if draft.opening_date else None,
        "closing_date": draft.closing_date.isoformat() if draft.closing_date else None,
        "source_url": draft.source_url,
        "source_checked_on": draft.source_checked_on.isoformat() if draft.source_checked_on else None,
        "fields": draft.fields or {}})
    for attr in ("name", "series", "tranche", "opening_date", "closing_date", "source_url", "source_checked_on", "notes"):
        setattr(live, attr, getattr(draft, attr))
    live.fields = dict(draft.fields or {})
    live.is_test_data = live.is_test_data or draft.is_test_data
    live.status = OfferStatus.APPROVED
    live.approved_at = service.now()
    service.log(db, "offer_update_approved", offer_id=live.id, draft_id=draft.id,
                changed=[c["field"] for c in changed], warnings=[i["code"] for i in issues])
    db.delete(draft)
    db.flush()
    return live


@router.post("/offers/{offer_id}/approve-update")
def approve_update(offer_id: str, db: Session = Depends(get_db)):
    """Approve one imported change as an update to its published row."""
    t = today()
    live = _apply_update(db, _get(db, offer_id), t, db.scalars(select(HubOffer)).all())
    db.commit()
    return _with_checks(db, live, db.scalars(select(HubOffer)).all(), t)


class UpdatesIn(BaseModel):
    ids: list[str] | None = None  # None: every Draft that is an update to a published row


@router.post("/offers/approve-updates")
def approve_updates(body: UpdatesIn = Body(default=UpdatesIn()), db: Session = Depends(get_db)):
    """Approve imported changes as updates to their published rows, in one
    step (for example after a factsheet import). Each runs the approval
    checks; any that fail stay as Drafts and are listed with the reason."""
    t = today()
    rows = db.scalars(select(HubOffer)).all()
    if body.ids is None:
        drafts = [o for o in rows if o.status == OfferStatus.DRAFT and o.approved_at is None and o.duplicate_of]
    else:
        drafts = [_get(db, i) for i in body.ids]
    applied, refused = [], []
    for draft in drafts:
        title = " ".join(p for p in (draft.name, draft.series, draft.tranche) if p)
        try:
            with db.begin_nested():
                live = _apply_update(db, draft, t, db.scalars(select(HubOffer)).all())
            applied.append({"slug": live.slug, "title": title})
        except HTTPException as e:
            detail = e.detail if isinstance(e.detail, dict) else {"message": str(e.detail)}
            refused.append({"id": draft.id, "title": title, **detail})
    db.commit()
    return {"applied": applied, "refused": refused}


class StatusIn(BaseModel):
    status: str


@router.post("/offers/{offer_id}/status")
def set_status(offer_id: str, body: StatusIn, db: Session = Depends(get_db)):
    """Approved rows can be marked Open, Closed or Withdrawn, or returned to
    Draft (unpublished). Nothing reaches Approved, Open or Closed without
    going through the approval step."""
    offer = _get(db, offer_id)
    if body.status not in OfferStatus.ALL or body.status == OfferStatus.APPROVED:
        raise HTTPException(422, "Use the approve action to approve a row.")
    if body.status in (OfferStatus.OPEN, OfferStatus.CLOSED, OfferStatus.WITHDRAWN) and offer.approved_at is None:
        raise HTTPException(409, "Approve the row first.")
    offer.status = body.status
    if body.status == OfferStatus.DRAFT:
        offer.approved_at = None
    service.log(db, "offer_status", offer_id=offer.id, status=body.status)
    db.commit()
    return _with_checks(db, offer, db.scalars(select(HubOffer)).all(), today())


@router.post("/test-data/load")
def load_test_data(db: Session = Depends(get_db)):
    created = test_data.load(db)
    service.log(db, "test_data_loaded", count=len(created))
    db.commit()
    return {"created": len(created)}


@router.post("/import")
def import_offers(records=Body(...), dry_run: bool = False, db: Session = Depends(get_db)):
    """'Import offers': a JSON array of records. Every record lands as a Draft
    and runs the phase 1 checks; records without a source are rejected;
    duplicates update a Draft and never an approved row. With dry_run=true
    the file is checked and nothing is saved."""
    report = importer.run(db, records, today(), origin="import", dry_run=dry_run)
    db.commit()
    return report


# --- settings and outbox -----------------------------------------------------

@router.get("/settings")
def get_settings_(db: Session = Depends(get_db)):
    return {**settings_store.all_settings(db), "feature_labels": settings_store.FEATURES,
            "sending_enabled": brevo_mod.SENDING_ENABLED, "brevo_api_key_env": brevo_mod.API_KEY_ENV}


@router.put("/settings")
def put_settings(body: dict, db: Session = Depends(get_db)):
    try:
        for key, value in body.items():
            if key in settings_store.INTERNAL:
                raise settings_store.SettingError(f"{key} is set by the system")
            if key in settings_store.OWN_SCREEN:
                raise settings_store.SettingError(f"{key} is edited on its own screen")
            settings_store.put(db, key, value)
    except settings_store.SettingError as e:
        raise HTTPException(422, str(e)) from None
    service.log(db, "settings_changed", keys=sorted(body))
    db.commit()
    return get_settings_(db)


@router.get("/fetchers")
def fetchers_status(db: Session = Depends(get_db)):
    """Optional daily fetchers: switches (off by default), addresses, the
    terms-check dates, the last run and the cron command (not installed)."""
    from app.hub import fetchers

    return fetchers.status(db)


@router.post("/fetchers/run")
def fetchers_run(db: Session = Depends(get_db)):
    """Runs the switched-on fetchers now (same rules as the cron job: at
    most once a day each, robots.txt respected, Drafts only)."""
    from app.hub import fetchers

    results = fetchers.run_all(db, today())
    db.commit()
    return {"results": results}


@router.get("/outbox")
def outbox(db: Session = Depends(get_db)):
    rows = db.scalars(select(HubEmailOutbox).order_by(HubEmailOutbox.created_at.desc()).limit(50)).all()
    return {"sending_enabled": brevo_mod.SENDING_ENABLED, "items": [
        {"action": r.action, "kind": r.kind, "subject": r.subject, "body_text": r.body_text, "status": r.status,
         "created_at": r.created_at.isoformat() if r.created_at else None} for r in rows]}


@router.get("/subscribers/summary")
def subscribers_summary(db: Session = Depends(get_db)):
    counts = dict(db.execute(select(HubSubscriber.status, func.count()).group_by(HubSubscriber.status)).all())
    return {s: counts.get(s, 0) for s in (SubscriberStatus.PENDING, SubscriberStatus.CONFIRMED, SubscriberStatus.UNSUBSCRIBED)}


# --- weekly edition: approval list, email preview, measures ------------------

def _edition_offers(db: Session, t: date) -> list[dict]:
    return [service.serialize(o, t) for o in service.current_offers(db, t)]


@router.get("/edition")
def edition(db: Session = Depends(get_db)):
    """The private weekly approval list for the next Wednesday edition."""
    t = today()
    ed_date = next_edition_date(t)
    rows = db.scalars(select(HubOffer)).all()
    ed = db.scalar(select(HubEdition).where(HubEdition.edition_date == ed_date))
    drafts = [_with_checks(db, o, rows, t) for o in rows if o.status == OfferStatus.DRAFT]
    return {
        "edition_date": ed_date.isoformat(), "weekday": EDITION_WEEKDAY_NAME, "timing": EDITION_TIMING,
        "status": ed.status if ed else "draft",
        "approved_at": ed.approved_at.isoformat() if ed and ed.approved_at else None,
        "published_rows": _edition_offers(db, t),
        "awaiting_approval": drafts,
        "sending_enabled": brevo_mod.SENDING_ENABLED,
    }


@router.post("/edition/approve")
def approve_edition(db: Session = Depends(get_db)):
    """Records Richard's approval of the edition. It does not send anything."""
    t = today()
    ed_date = next_edition_date(t)
    ed = db.scalar(select(HubEdition).where(HubEdition.edition_date == ed_date))
    if ed is None:
        ed = HubEdition(edition_date=ed_date)
        db.add(ed)
    ed.offer_ids = [o["slug"] for o in _edition_offers(db, t)]
    ed.status = "approved"
    ed.approved_at = service.now()
    service.log(db, "edition_approved", edition_date=ed_date.isoformat(), rows=len(ed.offer_ids))
    db.commit()
    return {"edition_date": ed_date.isoformat(), "status": ed.status, "sent": False,
            "message": "Approved for Wednesday publication. Sending is switched off, so no email was sent."}


@router.get("/edition/email-preview")
def edition_email_preview(db: Session = Depends(get_db)):
    t = today()
    subject, text, _ = emails.weekly(next_edition_date(t), _edition_offers(db, t), "Sample subscriber",
                                     "SAMPLE-MANAGE-TOKEN", "SAMPLE-CODE")
    return {"subject": subject, "text": text, "sent": False}


@router.get("/measures")
def measures(db: Session = Depends(get_db)):
    return reports.measures(db, next_edition_date(today()))


# --- attention engine: exports, drafts, alerts, forwarding -------------------

def _export_offers(db: Session) -> list[dict]:
    t = today()
    return [o for o in _edition_offers(db, t)]


@router.get("/export.json", dependencies=[Depends(require_feature("exports"))])
def export_json(db: Session = Depends(get_db)):
    offers = _export_offers(db)
    ed_date = next_edition_date(today())
    service.log(db, "export", format="json", rows=len(offers), test_data=any(o["is_test_data"] for o in offers))
    db.commit()
    return exports.as_json(offers, ed_date)


@router.get("/export.csv", dependencies=[Depends(require_feature("exports"))])
def export_csv(db: Session = Depends(get_db)):
    offers = _export_offers(db)
    ed_date = next_edition_date(today())
    test = any(o["is_test_data"] for o in offers)
    service.log(db, "export", format="csv", rows=len(offers), test_data=test)
    db.commit()
    return Response(exports.as_csv(offers), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{exports.filename(ed_date, "csv", test)}"'})


def _draft_out(d: HubDraft) -> dict:
    return {"id": d.id, "kind": d.kind, "title": d.title, "body": d.body, "offer_id": d.offer_id,
            "recipient_count": d.recipient_count, "status": d.status}


@router.get("/drafts")
def list_drafts(db: Session = Depends(get_db)):
    rows = db.scalars(select(HubDraft).order_by(HubDraft.created_at.desc())).all()
    feats = settings_store.get(db, "features")
    return {"drafts": [_draft_out(d) for d in rows
                       if (d.kind == "alert_email" and feats["alerts"]) or (d.kind != "alert_email" and feats["drafts"])]}


class DraftIn(BaseModel):
    kind: str
    title: str
    body: str = ""


@router.post("/drafts", dependencies=[Depends(require_feature("drafts"))])
def create_draft(body: DraftIn, db: Session = Depends(get_db)):
    if body.kind not in ("learn", "monthly_recap"):
        raise HTTPException(422, "Drafts here are Learn pages or the monthly data recap.")
    d = HubDraft(kind=body.kind, title=body.title.strip()[:300] or "Untitled", body=body.body)
    if body.kind == "monthly_recap" and not body.body:
        d.body = monthly_recap_text(db)
    db.add(d)
    db.commit()
    return _draft_out(d)


def monthly_recap_text(db: Session) -> str:
    t = today()
    current = _edition_offers(db, t)
    archived = [service.serialize(o, t) for o in service.archived_offers(db, t)
                if o.closing_date and o.closing_date.year == t.year and o.closing_date.month == t.month]
    lines = [f"Monthly data recap (draft) for {t:%B %Y}.", f"Rows currently published: {len(current)}.",
             f"Offers that closed this month: {len(archived)}."]
    if any(o["is_test_data"] for o in current + archived):
        lines.append("TEST DATA: includes test rows.")
    lines += ["", service.NOTICE]
    return "\n".join(lines)


def _matches(sub: HubSubscriber, offer: dict) -> bool:
    if sub.alert_instruments and offer["instrument_type"] not in sub.alert_instruments:
        return False
    if sub.alert_tenor_bands and offer["tenor_band"] not in sub.alert_tenor_bands:
        return False
    return True


@router.post("/drafts/alerts", dependencies=[Depends(require_feature("alerts"))])
def prepare_alert_drafts(db: Session = Depends(get_db)):
    """One draft alert email per published row not yet drafted. Recipients
    are confirmed subscribers with separate alert consent whose choices
    match. Nothing is sent or scheduled."""
    t = today()
    subs = db.scalars(select(HubSubscriber).where(
        HubSubscriber.status == SubscriberStatus.CONFIRMED, HubSubscriber.alert_consent.is_(True))).all()
    done = set(db.scalars(select(HubDraft.offer_id).where(HubDraft.kind == "alert_email")).all())
    created = []
    for o in service.current_offers(db, t):
        if o.id in done:
            continue
        d = service.serialize(o, t)
        subject, text = emails.alert(d)
        draft = HubDraft(kind="alert_email", title=subject, body=text, offer_id=o.id,
                         recipient_count=sum(1 for s in subs if _matches(s, d)))
        db.add(draft)
        created.append(draft)
    db.commit()
    return {"created": [_draft_out(d) for d in created], "sent": False}


@router.get("/forwarding", dependencies=[Depends(require_feature("forwarding"))])
def forwarding(db: Session = Depends(get_db)):
    """Totals only. Codes are anonymous; no address is shown or linked."""
    visits = db.scalar(select(func.count()).select_from(HubForwardVisit)) or 0
    confirmed = db.scalar(select(func.count()).select_from(HubSubscriber).where(
        HubSubscriber.referred_by_code.is_not(None), HubSubscriber.status == SubscriberStatus.CONFIRMED)) or 0
    return {"visits": visits, "confirmed_signups": confirmed}


@router.get("/events")
def events(db: Session = Depends(get_db)):
    rows = db.scalars(select(HubEvent).order_by(HubEvent.created_at.desc()).limit(100)).all()
    return {"events": [{"action": e.action, "detail": e.detail, "created_at": e.created_at.isoformat() if e.created_at else None} for e in rows]}


# --- how to buy, partners and intro requests ----------------------------------

def _how_to_buy_out(db: Session) -> dict:
    saved = settings_store.get(db, "how_to_buy")
    return {"keys": how_to_buy.keys(), "defaults": how_to_buy.DEFAULTS, "saved": saved,
            "effective": how_to_buy.effective(saved), "placeholders": list(how_to_buy.PLACEHOLDERS)}


@router.get("/how-to-buy")
def get_how_to_buy(db: Session = Depends(get_db)):
    """The how-to-buy wording per instrument type: defaults, admin's saved
    changes and what the site shows."""
    return _how_to_buy_out(db)


@router.put("/how-to-buy")
def put_how_to_buy(body: dict, db: Session = Depends(get_db)):
    """Body: {type key: {"text", "short"}} to save wording (empty text hides
    the panel for that type), or {type key: null} to go back to the default."""
    try:
        settings_store.put(db, "how_to_buy", body)
    except settings_store.SettingError as e:
        raise HTTPException(422, str(e)) from None
    service.log(db, "how_to_buy_changed", keys=sorted(body))
    db.commit()
    return _how_to_buy_out(db)


@router.get("/partners")
def list_partners(db: Session = Depends(get_db)):
    rows = db.scalars(select(HubPartner).order_by(HubPartner.created_at, HubPartner.name)).all()
    return {"partners": [intros.partner_out(p) for p in rows],
            "instrument_types": {t.key: t.plural for t in ins.TYPES.values()}}


class PartnerIn(BaseModel):
    name: str
    sec_licence_type: str
    sec_licence_number: str
    instrument_types: list[str] = []
    intro_email: str
    active: bool = False


def _save_partner(db: Session, body: PartnerIn, p: HubPartner | None) -> HubPartner:
    try:
        clean = intros.clean_partner(body.model_dump())
    except intros.PartnerError as e:
        raise HTTPException(422, str(e)) from None
    if p is None:
        p = HubPartner()
        db.add(p)
    for k, v in clean.items():
        setattr(p, k, v)
    db.flush()
    service.log(db, "partner_saved", partner_id=p.id, active=p.active, instrument_types=p.instrument_types)
    db.commit()
    return p


@router.post("/partners")
def create_partner(body: PartnerIn, db: Session = Depends(get_db)):
    return intros.partner_out(_save_partner(db, body, None))


@router.put("/partners/{partner_id}")
def update_partner(partner_id: str, body: PartnerIn, db: Session = Depends(get_db)):
    p = db.get(HubPartner, partner_id)
    if p is None:
        raise HTTPException(404, "Partner not found")
    return intros.partner_out(_save_partner(db, body, p))


@router.get("/intro-requests")
def list_intro_requests(status: str | None = None, db: Session = Depends(get_db)):
    """Every request, newest first, with a ready-to-forward text. Sending is
    off, so each one is forwarded to the partner by hand."""
    q = select(HubIntroRequest).order_by(HubIntroRequest.created_at.desc())
    if status:
        if status not in IntroStatus.ALL:
            raise HTTPException(422, "Unknown status")
        q = q.where(HubIntroRequest.status == status)
    rows = db.scalars(q.limit(500)).all()
    counts = dict(db.execute(select(HubIntroRequest.status, func.count()).group_by(HubIntroRequest.status)).all())
    return {"requests": [intros.request_out(r) for r in rows], "statuses": IntroStatus.LABELS,
            "counts": {s: counts.get(s, 0) for s in IntroStatus.ALL},
            "sending_enabled": brevo_mod.SENDING_ENABLED, "sending_possible": intros.sending_possible(),
            "brevo_api_key_env": brevo_mod.API_KEY_ENV}


@router.post("/intro-requests/{request_id}/status")
def set_intro_status(request_id: str, body: StatusIn, db: Session = Depends(get_db)):
    """new → sent to partner → closed (any move is allowed, for corrections).
    Marking a request sent records that it was forwarded by hand; nothing is sent."""
    r = db.get(HubIntroRequest, request_id)
    if r is None:
        raise HTTPException(404, "Request not found")
    if body.status not in IntroStatus.ALL:
        raise HTTPException(422, "Use new, sent_to_partner or closed.")
    r.status = body.status
    r.status_changed_at = service.now()
    service.log(db, "intro_request_status", request_id=r.id, status=body.status)
    db.commit()
    return intros.request_out(r)


# --- buy routes, clicks, demand and the homepage question ---------------------

@router.get("/routes")
def list_routes(db: Session = Depends(get_db)):
    """Every route, alphabetically by firm, with the offer title for
    offer-specific ones."""
    rows = db.scalars(select(HubRoute)).all()
    titles = buy_routes._titles(db)
    out = sorted((dict(buy_routes.route_out(r), offer_title=titles.get(r.offer_slug) if r.offer_slug else None) for r in rows),
                 key=lambda x: (x["firm"].casefold(), x["offer_slug"] or "", x["id"]))
    return {"routes": out, "label": buy_routes.LABEL, "instrument_types": {t.key: t.plural for t in ins.TYPES.values()},
            "offers": [{"slug": s, "title": t} for s, t in sorted(titles.items(), key=lambda x: x[1].casefold())]}


def _save_route(db: Session, body: dict, r: HubRoute | None) -> dict:
    try:
        r = buy_routes.save(db, body, r)
    except buy_routes.RouteError as e:
        raise HTTPException(422, str(e)) from None
    service.log(db, "route_saved", route_id=r.id, firm=r.firm, active=r.active, instrument_types=r.instrument_types)
    db.commit()
    return buy_routes.route_out(r)


@router.post("/routes")
def create_route(body: dict = Body(...), db: Session = Depends(get_db)):
    return _save_route(db, body, None)


@router.put("/routes/{route_id}")
def update_route(route_id: str, body: dict = Body(...), db: Session = Depends(get_db)):
    r = db.get(HubRoute, route_id)
    if r is None:
        raise HTTPException(404, "Route not found")
    return _save_route(db, body, r)


@router.delete("/routes/{route_id}")
def delete_route(route_id: str, db: Session = Depends(get_db)):
    """Removes a route. Its past clicks stay counted under its firm."""
    r = db.get(HubRoute, route_id)
    if r is None:
        raise HTTPException(404, "Route not found")
    db.delete(r)
    service.log(db, "route_deleted", route_id=route_id, firm=r.firm)
    db.commit()
    return {"deleted": route_id}


@router.post("/routes/import")
def import_routes(records=Body(...), dry_run: bool = False, db: Session = Depends(get_db)):
    """'Import routes': a JSON array, such as data/investment-hub/hub-routes-2027-01-02.json.
    Same firm, link, offer and types updates the saved route; nothing is deleted.
    With dry_run=true the file is checked and nothing is saved."""
    try:
        report = buy_routes.import_routes(db, records, dry_run=dry_run)
    except buy_routes.RouteError as e:
        raise HTTPException(422, str(e)) from None
    if not dry_run:
        service.log(db, "routes_imported", created=len(report["created"]), updated=len(report["updated"]),
                    rejected=len(report["rejected"]))
        db.commit()
    return report


def _csv(text: str, name: str) -> Response:
    return Response(text, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/clicks")
def clicks(db: Session = Depends(get_db)):
    """Route clicks by offer, by firm and by instrument: 7 days, 30 days, all time."""
    return buy_routes.clicks_summary(db, service.now())


@router.get("/clicks.csv")
def clicks_csv(db: Session = Depends(get_db)):
    return _csv(buy_routes.clicks_csv(buy_routes.clicks_summary(db, service.now())), f"waterline-route-clicks-{today().isoformat()}.csv")


@router.get("/demand")
def demand_summary(db: Session = Depends(get_db)):
    """"I want to buy this" answers by offer and by instrument, with the latest answers."""
    return demand.summary(db)


@router.get("/demand.csv")
def demand_csv(db: Session = Depends(get_db)):
    """Counts only; no email addresses."""
    return _csv(demand.summary_csv(demand.summary(db)), f"waterline-demand-{today().isoformat()}.csv")


@router.get("/invest-question")
def invest_tally(db: Session = Depends(get_db)):
    return demand.invest_tally(db, service.now())


@router.get("/invest-question.csv")
def invest_csv(db: Session = Depends(get_db)):
    return _csv(demand.invest_csv(demand.invest_tally(db, service.now())), f"waterline-how-people-invest-{today().isoformat()}.csv")


@router.get("/schema")
def admin_schema():
    return {"types": ins.schema(), "rating_owners": ins.RATING_OWNERS, "statuses": OfferStatus.ALL}
