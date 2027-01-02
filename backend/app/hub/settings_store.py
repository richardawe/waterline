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

# Optional daily fetchers (app/hub/fetchers). Every one is off by default.
FETCHER_KEYS = ("cbn_tbills", "dmo_fgn_bonds", "dmo_savings_bonds", "sec_weekly_nav")
_DICT_SETTINGS = ("fetchers", "fetcher_urls", "fetcher_terms_checked_on")
# Written by the fetchers themselves; not editable in admin.
INTERNAL = ("fetcher_last_run",)
# Edited on their own admin screen (How to buy), not through Settings.
OWN_SCREEN = ("how_to_buy",)

DEFAULTS = {
    "features": {k: False for k in FEATURES},
    # When true, the core tracker API (offers, archive, sign-up) answers
    # without the preview password. Only after Richard approves a release.
    "public_release": False,
    # Sender address on waterline.ng, set later by Richard. Empty = not set.
    "sender_email": "",
    "sender_name": "Waterline",
    "brevo_list_id": "",
    "fetchers_enabled": False,
    "fetchers": {k: False for k in FETCHER_KEYS},
    "fetcher_urls": {k: "" for k in FETCHER_KEYS},
    "fetcher_terms_checked_on": {k: "" for k in FETCHER_KEYS},
    "fetcher_last_run": {},
    # Admin's changes to the how-to-buy wording (app/hub/how_to_buy.py holds
    # the defaults). Empty = the defaults.
    "how_to_buy": {},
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
    if key in _DICT_SETTINGS:
        merged = dict(DEFAULTS[key])
        merged.update({k: v for k, v in (value or {}).items() if k in FETCHER_KEYS})
        return merged
    if key in ("fetcher_last_run", "how_to_buy"):
        return dict(value or {})
    return value


def all_settings(db: Session) -> dict:
    return {k: get(db, k) for k in DEFAULTS if k not in INTERNAL + OWN_SCREEN}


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
    elif key in ("public_release", "fetchers_enabled"):
        value = bool(value)
    elif key in _DICT_SETTINGS:
        if not isinstance(value, dict) or set(value) - set(FETCHER_KEYS):
            raise SettingError("Unknown fetcher")
        current = get(db, key)
        for k, v in value.items():
            if key == "fetchers":
                current[k] = bool(v)
            elif key == "fetcher_terms_checked_on":
                v = str(v or "").strip()
                if v and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
                    raise SettingError("Use the date format YYYY-MM-DD for the terms check")
                current[k] = v
            else:
                v = str(v or "").strip()[:500]
                if v and not v.startswith("https://"):
                    raise SettingError("Fetcher page addresses must start with https://")
                current[k] = v
        value = current
    elif key == "fetcher_last_run":
        value = dict(value or {})
    elif key == "how_to_buy":
        from app.hub import how_to_buy

        try:
            changes = how_to_buy.clean_overrides(value)
        except how_to_buy.WordingError as e:
            raise SettingError(str(e)) from None
        current = get(db, "how_to_buy")
        for k, v in changes.items():
            if v is None:
                current.pop(k, None)  # back to the default
            else:
                current[k] = v
        value = current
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
