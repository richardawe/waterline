"""Public webhook Meta calls for the Facebook Page (Messenger): GET to verify
the subscription, POST with incoming messages, button taps, delivery and
read receipts. POSTs are only processed when they carry a valid
X-Hub-Signature-256 for the app secret saved under Channels → Facebook Page.
Always answers 200 to a signed POST (Meta retries anything else), logging
processing errors instead. Nothing here sends a message."""

import json
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session

from app.collections import messenger
from app.db import get_db

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/collections/facebook", tags=["collections-facebook"])


@router.get("/webhook")
def verify(request: Request, db: Session = Depends(get_db)):
    q = request.query_params
    expected = messenger.verify_token(db)
    if q.get("hub.mode") == "subscribe" and expected and q.get("hub.verify_token") == expected:
        return PlainTextResponse(q.get("hub.challenge") or "")
    raise HTTPException(403, "Verification failed.")


@router.post("/webhook")
async def receive(request: Request, db: Session = Depends(get_db)):
    raw = await request.body()
    if not messenger.signature_ok(db, raw, request.headers.get("X-Hub-Signature-256")):
        raise HTTPException(403, "Bad signature.")
    try:
        result = messenger.handle_webhook(db, json.loads(raw.decode() or "{}"))
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("facebook webhook processing failed")
        return {"ok": False}
    return {"ok": True, **result}
