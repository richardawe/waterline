"""Brevo integration for the investor list (free plan).

Phase 1 rule: sending stays switched off and no live call is ever made.

- `SENDING_ENABLED` is False in code. It is deliberately not a setting or
  an env key, so nothing at deploy can turn it on. Turning it on needs a
  reviewed code change approved by Richard.
- The app uses `RecordingBrevoClient`: it writes what it would have done to
  `hub_email_outbox` (status `not_sent`) and never touches the network.
- `BrevoHttpClient` is the real client for later. It refuses to construct
  while sending is off. It reads the key only from the server-side env var
  BREVO_API_KEY (Settings.brevo_api_key). The key is never in the repo.
- Tests replace the client with a mock through `get_brevo_client`.
"""

import json
import urllib.request
from typing import Protocol

from fastapi import Depends
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.hub.models import HubEmailOutbox

SENDING_ENABLED = False
API_KEY_ENV = "BREVO_API_KEY"
API_BASE = "https://api.brevo.com/v3"


class SendingDisabled(RuntimeError):
    pass


class BrevoClient(Protocol):
    def upsert_contact(self, *, subscriber_id: str, email: str, attributes: dict, list_ids: list[int]) -> None: ...

    def send_email(self, *, subscriber_id: str | None, to_email: str, to_name: str, kind: str,
                   subject: str, html: str, text: str, sender: dict) -> None: ...

    def unsubscribe_contact(self, *, subscriber_id: str, email: str) -> None: ...


class RecordingBrevoClient:
    """Records each call in hub_email_outbox. Never sends, never connects.
    The address itself is not copied into the outbox; rows point at the
    subscriber id."""

    def __init__(self, db: Session):
        self.db = db

    def upsert_contact(self, *, subscriber_id, email, attributes, list_ids):
        self.db.add(HubEmailOutbox(action="upsert_contact", recipient_id=subscriber_id,
                                   body_text=json.dumps({"attributes": attributes, "list_ids": list_ids}),
                                   status="not_sent"))

    def send_email(self, *, subscriber_id, to_email, to_name, kind, subject, html, text, sender):
        self.db.add(HubEmailOutbox(action="send_email", kind=kind, recipient_id=subscriber_id,
                                   subject=subject, body_text=text, status="not_sent"))

    def unsubscribe_contact(self, *, subscriber_id, email):
        self.db.add(HubEmailOutbox(action="unsubscribe_contact", recipient_id=subscriber_id, status="not_sent"))


class BrevoHttpClient:  # pragma: no cover - never constructed in phase 1
    """The live client, for a later approved release. Unusable while sending is off."""

    def __init__(self):
        if not SENDING_ENABLED:
            raise SendingDisabled("Sending is switched off in phase 1.")
        key = get_settings().brevo_api_key
        if not key:
            raise SendingDisabled(f"{API_KEY_ENV} is not set on the server.")
        self._key = key

    def _post(self, path: str, payload: dict, method: str = "POST") -> None:
        req = urllib.request.Request(
            API_BASE + path, data=json.dumps(payload).encode(), method=method,
            headers={"api-key": self._key, "content-type": "application/json", "accept": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=15):
            pass

    def upsert_contact(self, *, subscriber_id, email, attributes, list_ids):
        self._post("/contacts", {"email": email, "attributes": attributes, "listIds": list_ids, "updateEnabled": True})

    def send_email(self, *, subscriber_id, to_email, to_name, kind, subject, html, text, sender):
        self._post("/smtp/email", {"sender": sender, "to": [{"email": to_email, "name": to_name}],
                                   "subject": subject, "htmlContent": html, "textContent": text, "tags": [kind]})

    def unsubscribe_contact(self, *, subscriber_id, email):
        self._post(f"/contacts/{urllib.request.quote(email)}", {"emailBlacklisted": True}, method="PUT")


def get_brevo_client(db: Session = Depends(get_db)) -> BrevoClient:
    return RecordingBrevoClient(db)
