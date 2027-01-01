"""Hub settings kept in the database and edited in the hub admin screen.

Every attention engine feature is switched off by default. Sending email is
not a setting at all: it is off in code (see app/hub/brevo.py).
"""

import re

from sqlalchemy.orm import Session

from app.hub.models import HubSetting

FEATURES = {
    "search_pages": "Search pages and sitemap",
    "alerts": "Alert preferences and alert drafts",
    "forwarding": "Forwarding links",
    "submissions": "Issuer submissions (\"Is your offer missing?\")",
    "exports": "Admin exports for social posts",
    "drafts": "Learn and monthly recap drafts",
}

DEFAULTS = {
    "features": {k: False for k in FEATURES},
    # When true, the core tracker API (offers, archive, sign-up) answers
    # without the preview password. Only after Richard approves a release.
    "public_release": False,
    # Sender address on waterline.ng, set later by Richard. Empty = not set.
    "sender_email": "",
    "sender_name": "Waterline",
    "brevo_list_id": "",
}

_SENDER = re.compile(r"^[^@\s]+@(?:[a-z0-9-]+\.)*waterline\.ng$", re.I)


class SettingError(ValueError):
    pass


def get(db: Session, key: str):
    row = db.get(HubSetting, key)
    if row is None:
        default = DEFAULTS[key]
        return dict(default) if isinstance(default, dict) else default
    value = row.value.get("v")
    if key == "features":
        merged = dict(DEFAULTS["features"])
        merged.update({k: bool(v) for k, v in (value or {}).items() if k in FEATURES})
        return merged
    return value


def all_settings(db: Session) -> dict:
    return {k: get(db, k) for k in DEFAULTS}


def feature_on(db: Session, name: str) -> bool:
    return bool(get(db, "features").get(name))


def put(db: Session, key: str, value) -> None:
    if key not in DEFAULTS:
        raise SettingError(f"Unknown setting: {key}")
    if key == "features":
        if not isinstance(value, dict) or set(value) - set(FEATURES):
            raise SettingError("Unknown feature switch")
        current = get(db, "features")
        current.update({k: bool(v) for k, v in value.items()})
        value = current
    elif key == "public_release":
        value = bool(value)
    elif key == "sender_email":
        value = (value or "").strip()
        if value and not _SENDER.match(value):
            raise SettingError("The sender address must be on waterline.ng")
    else:
        value = str(value or "").strip()[:200]
    row = db.get(HubSetting, key)
    if row is None:
        db.add(HubSetting(key=key, value={"v": value}))
    else:
        row.value = {"v": value}
