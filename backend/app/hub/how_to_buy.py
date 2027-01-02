"""How to buy: plain wording, per instrument type, on each offer page (a
panel) and each offer card (a short line). Information only: Waterline does
not sell, hold money or give advice.

One editable config. The defaults below are the wording agreed on 2 Jan
2027; hub admin → How to buy saves changes in `hub_setting` ("how_to_buy"),
one entry per key: {"text": panel wording, "short": card wording}. An entry
saved with empty text hides the panel for that type. Resetting an entry
returns it to the default. A type with no default and no saved wording has
no panel.

Keys are the instrument types, plus `fund_offer`: a fund with a closing date
(a fund offer open for a set period, such as the FSDH Infrastructure Debt
Fund). FSDH keeps its stored type `fund`; only the wording is chosen from its
open-offer status.

Placeholders: {minimum} is the record's own minimum subscription and
{fund_manager} the record's fund manager (or REIT manager). A sentence whose
placeholder has no value in the record is left out, so no minimum is ever
shown unless the record has one.
"""

import re

from app.hub import instruments as ins

FUND_OFFER = "fund_offer"
TEXT_MAX = 600
SHORT_MAX = 160
PLACEHOLDERS = ("minimum", "fund_manager")
_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
_SENTENCE = re.compile(r"(?<=[.!?])\s+")

NOTE = "Information only. Waterline does not sell, hold money or give advice."

DEFAULTS: dict[str, dict[str, str]] = {
    "treasury_bill": {
        "text": "Buy Treasury bills through your bank or a stockbroker.",
        "short": "Through your bank or a stockbroker.",
    },
    "fgn_bond": {
        "text": ("At the auction, buy through a primary dealer appointed by the DMO (Debt Management Office). "
                 "The auction minimum is high. For smaller amounts, buy through a stockbroker on the secondary market."),
        "short": "At auction through a DMO primary dealer, or smaller amounts through a stockbroker.",
    },
    "fgn_savings_bond": {
        "text": "Buy through a stockbroker approved by the DMO (Debt Management Office). The minimum for this offer is {minimum}.",
        "short": "Through a DMO-approved stockbroker. From {minimum}.",
    },
    "fund": {
        "text": "Buy units directly from the fund manager. The manager is {fund_manager}.",
        "short": "Directly from the fund manager.",
    },
    FUND_OFFER: {
        "text": "Buy through the fund manager or the receiving agents named in the offer documents.",
        "short": "Through the fund manager or the receiving agents in the offer documents.",
    },
    "reit": {
        "text": "Buy units through a stockbroker on NGX (Nigerian Exchange).",
        "short": "Through a stockbroker on NGX.",
    },
}


def keys() -> dict[str, str]:
    """Every key admin can set wording for, with its label, in schema order."""
    out = {}
    for t in ins.TYPES.values():
        out[t.key] = t.plural
        if t.key == ins.FUND.key:
            out[FUND_OFFER] = "Fund offers open for a set period (a fund with a closing date)"
    return out


class WordingError(ValueError):
    pass


def clean_overrides(value) -> dict:
    """Validate what admin saves: {key: {"text", "short"}} or {key: None} to
    reset a key to its default."""
    if not isinstance(value, dict):
        raise WordingError("How to buy wording must be one entry per instrument type")
    allowed = keys()
    out = {}
    for key, entry in value.items():
        if key not in allowed:
            raise WordingError(f"Unknown instrument type: {key}")
        if entry is None:
            out[key] = None
            continue
        if not isinstance(entry, dict) or set(entry) - {"text", "short"}:
            raise WordingError("Each entry has a panel text and a short card text only")
        text = " ".join(str(entry.get("text") or "").split())
        short = " ".join(str(entry.get("short") or "").split())
        if len(text) > TEXT_MAX or len(short) > SHORT_MAX:
            raise WordingError(f"Keep the panel under {TEXT_MAX} characters and the card line under {SHORT_MAX}")
        for name in _PLACEHOLDER.findall(text + " " + short):
            if name not in PLACEHOLDERS:
                raise WordingError("Only {minimum} and {fund_manager} can be used in the wording")
        out[key] = {"text": text, "short": short}
    return out


def effective(overrides: dict | None) -> dict[str, dict[str, str]]:
    """Defaults with admin's saved wording on top. Keys with empty text have no panel."""
    merged = {k: dict(v) for k, v in DEFAULTS.items()}
    for key, entry in (overrides or {}).items():
        if entry is None:
            continue
        merged[key] = dict(entry)
    return {k: v for k, v in merged.items() if v.get("text")}


def key_for(offer: dict) -> str:
    """The wording key for a serialised offer. A fund with a closing date is
    a fund offer (FSDH-type); every other row uses its own type."""
    if offer.get("instrument_type") == ins.FUND.key and offer.get("time_limited"):
        return FUND_OFFER
    return offer.get("instrument_type") or ""


def _naira(v) -> str:
    return "₦" + f"{int(v):,}"


def _values(offer: dict) -> dict[str, str | None]:
    f = offer.get("fields") or {}
    minimum = offer.get("minimum_subscription_ngn")
    if minimum in (None, ""):
        minimum = f.get("minimum_subscription_ngn")
    manager = f.get("fund_manager") or f.get("manager")
    try:
        minimum_text = _naira(minimum) if minimum not in (None, "") else None
    except (TypeError, ValueError):
        minimum_text = None
    return {"minimum": minimum_text, "fund_manager": str(manager).strip() if manager else None}


def fill(template: str, values: dict) -> str:
    """Fill the placeholders; leave out every sentence whose placeholder has no value."""
    kept = []
    for sentence in _SENTENCE.split(template.strip()):
        names = _PLACEHOLDER.findall(sentence)
        if any(not values.get(n) for n in names):
            continue
        kept.append(_PLACEHOLDER.sub(lambda m: values[m.group(1)], sentence))
    return " ".join(kept).strip()


def for_offer(offer: dict, wording: dict[str, dict[str, str]]) -> dict | None:
    """The how-to-buy block for one serialised public offer, or None (no
    wording for its type, or the offer is in the archive)."""
    if offer.get("is_archived"):
        return None
    key = key_for(offer)
    entry = wording.get(key)
    if not entry:
        return None
    values = _values(offer)
    text = fill(entry["text"], values)
    if not text:
        return None
    f = offer.get("fields") or {}
    return {
        "key": key,
        "text": text,
        "short": fill(entry.get("short") or "", values) or None,
        "manager_url": f.get("manager_url") or None,
        "manager_name": values["fund_manager"],
        "note": NOTE,
    }
