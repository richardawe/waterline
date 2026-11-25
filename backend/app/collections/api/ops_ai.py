"""Ops console: "Draft with AI" for prospect messages, document-pack cover
notes and Facebook shout-outs.

These endpoints only return a draft for the existing editable box. They never
send, post or save a message: the operator edits the draft and clicks Send
through the normal endpoints, which note it as AI-assisted in the audit log.
Each draft request is audited too (which record, kind and model; never the
text). See app.collections.ai_drafts for what the model is and isn't given.
"""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.collections import ai_drafts, audit
from app.collections.auth import OpsContext, require_ops
from app.collections.models import Client, ClientStatus, Prospect
from app.db import get_db

router = APIRouter(prefix="/collections/ops", tags=["collections-ops"])


def _draft(db: Session, ctx: OpsContext, entity: str, entity_id: str, *, kind: str, channel: str, fields: dict,
           client_id: str | None = None) -> dict:
    try:
        d = ai_drafts.draft(db, kind=kind, channel=channel, fields=fields)
    except ai_drafts.AiDraftUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except ai_drafts.AiDraftRefused as exc:
        audit.record(db, ctx.actor, "ai.draft_refused", entity, entity_id, client_id=client_id,
                     after={"kind": kind, "channel": channel})
        db.commit()
        raise HTTPException(422, str(exc)) from exc
    audit.record(db, ctx.actor, "ai.drafted", entity, entity_id, client_id=client_id,
                 after={"kind": kind, "channel": channel, "model": d.model, "fields": sorted(k for k, v in fields.items() if v)})
    db.commit()
    return {"subject": d.subject, "body": d.body, "model": d.model, "ai_assisted": True}


class ProspectDraftIn(BaseModel):
    channel: Literal["Email", "WhatsApp"]
    kind: Literal["intro", "follow_up", "custom", "cover"] = "custom"  # cover: the note sent with the document pack


@router.post("/prospects/{prospect_id}/ai-draft")
def prospect_ai_draft(prospect_id: str, body: ProspectDraftIn, ctx: OpsContext = Depends(require_ops),
                      db: Session = Depends(get_db)):
    p = db.get(Prospect, prospect_id)
    if p is None:
        raise HTTPException(404, "Not found.")
    if p.status == "Do not contact":
        raise HTTPException(409, f"{p.org_name} asked not to be contacted.")
    return _draft(db, ctx, "Prospect", p.id, kind=body.kind, channel=body.channel, fields=ai_drafts.prospect_fields(p))


@router.get("/facebook/shoutout-clients")
def shoutout_clients(ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    """Approved clients a shout-out could be about (name, city and segment only)."""
    rows = db.execute(select(Client).where(Client.status == ClientStatus.APPROVED).order_by(Client.business_name)).scalars()
    return {"clients": [{"id": c.id, "name": c.business_name, "city": c.city,
                         "segment": ai_drafts.segment_label(c.segment)} for c in rows]}


class ShoutoutDraftIn(BaseModel):
    client_id: str


@router.post("/facebook/ai-shoutout")
def shoutout_ai_draft(body: ShoutoutDraftIn, ctx: OpsContext = Depends(require_ops), db: Session = Depends(get_db)):
    c = db.get(Client, body.client_id)
    if c is None or c.status != ClientStatus.APPROVED:
        raise HTTPException(404, "Pick an approved client.")
    return _draft(db, ctx, "Client", c.id, kind="shoutout", channel="Facebook", fields=ai_drafts.client_fields(c),
                  client_id=c.id)
