"""The hub's preview password on the API side.

The static hub pages sit behind the site's Apache preview password
(`/hub/.htaccess`, rendered at deploy from the same secrets as `/preview/`).
The browser does not pass those credentials to api.waterline.ng, so the API
checks the same password itself. At deploy, `scripts/hub_preview_auth.py`
writes a salted PBKDF2 hash of PREVIEW_BASIC_AUTH_PASSWORD to
`backend/hub_preview_auth.json` (never committed). No new env key is needed.

Pages send the password in the `X-Hub-Preview` header; server-rendered
search pages accept HTTP Basic instead, so the browser can prompt for it.

Without that file the gate is closed in production (503) and open in
development, like `require_admin`.

Once the hub is released (deploy/site-release.json, see app/hub/release.py)
the public tracker and the missing-offer form need no password at all. Admin
does not use this gate: it needs the admin API credentials only.
"""

import base64
import hashlib
import hmac
import json
from pathlib import Path

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.hub import release, settings_store

AUTH_FILE = Path(__file__).resolve().parents[2] / "hub_preview_auth.json"
HEADER = "X-Hub-Preview"


def make_record(username: str, password: str, salt: bytes, iterations: int = 200_000) -> dict:
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations).hex()
    return {"username": username, "salt": salt.hex(), "iterations": iterations, "hash": digest}


def _load() -> dict | None:
    try:
        return json.loads(AUTH_FILE.read_text())
    except (FileNotFoundError, ValueError):
        return None


def check_password(record: dict, password: str) -> bool:
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(record["salt"]), int(record["iterations"])).hex()
    return hmac.compare_digest(digest, record["hash"])


def _password_from(request: Request) -> str | None:
    header = request.headers.get(HEADER)
    if header:
        return header
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("basic "):
        try:
            _, _, pw = base64.b64decode(auth[6:]).decode().partition(":")
            return pw
        except Exception:
            return None
    return None


def _check(request: Request, basic_prompt: bool) -> None:
    record = _load()
    if record is None:
        if get_settings().environment.lower() == "production":
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "The preview is not configured.")
        return
    password = _password_from(request)
    if password and check_password(record, password):
        return
    headers = {"WWW-Authenticate": 'Basic realm="Waterline preview"'} if basic_prompt else None
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Enter the preview password.", headers=headers)


def require_preview(request: Request) -> None:
    """Attention engine pages, exports and admin: always behind the preview password."""
    _check(request, basic_prompt=False)


def require_preview_html(request: Request) -> None:
    """Server-rendered search pages: the browser prompts for the password."""
    _check(request, basic_prompt=True)


def require_preview_unless_released(request: Request, db: Session = Depends(get_db)) -> None:
    """Core tracker API: open to everyone once the deployed site is released
    (hub_release in deploy/site-release.json). Before that, open only if the
    admin "Public release" setting is on, else behind the preview password."""
    if release.released() or settings_store.get(db, "public_release"):
        return
    _check(request, basic_prompt=False)


def require_submissions_open(request: Request, db: Session = Depends(get_db)) -> None:
    """"Is your offer missing?": open to everyone once released (a submission
    is only saved as a Draft and sends nothing). Before that, behind the
    preview password and the "submissions" feature switch."""
    if release.released():
        return
    _check(request, basic_prompt=False)
    if not settings_store.feature_on(db, "submissions"):
        raise HTTPException(404, "This preview feature is switched off.")
