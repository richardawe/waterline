"""Input cleaning (at save time) and the checks that gate approval.

Save-time cleaning rejects anything malformed (unknown instrument types,
including private deals; bad numbers; links with tracking codes). The
approval checks then decide whether a Draft may be approved: errors block
approval, warnings are shown but do not.
"""

import re
from datetime import date
from decimal import Decimal, InvalidOperation
from urllib.parse import parse_qsl, urlparse

from app.hub import instruments as ins

YIELD_TOLERANCE_PP = Decimal("0.05")  # percentage points

# Query parameters that mark a link as tracked or paid. Links to official
# sources and to intermediaries' portals must carry none of these.
_TRACKING_PARAM = re.compile(
    r"^(utm_.*|ref|referral|referrer|refid|ref_id|aff|aff_id|affiliate|affid|partner|partner_id|"
    r"promo|promo_code|coupon|invite|invite_code|gclid|fbclid|msclkid|dclid|mc_eid|mc_cid|_hs.*|"
    r"clickid|click_id|source_id|campaign_id|irclickid|tag)$",
    re.I,
)

SEC_REGISTER_HOSTS = ("sec.gov.ng",)


class InputError(ValueError):
    pass


def clean_url(value, label: str) -> str | None:
    if value in (None, ""):
        return None
    value = str(value).strip()
    parsed = urlparse(value)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise InputError(f"{label}: enter a full web address starting with https://")
    tracked = [k for k, _ in parse_qsl(parsed.query, keep_blank_values=True) if _TRACKING_PARAM.match(k)]
    if tracked:
        raise InputError(f"{label}: remove tracking or referral codes from the link ({', '.join(tracked)})")
    return value


def _clean_decimal(value, label: str) -> str | None:
    if value in (None, ""):
        return None
    text = str(value).strip().replace(",", "").rstrip("%").strip()
    try:
        d = Decimal(text)
    except InvalidOperation:
        raise InputError(f"{label}: enter a number") from None
    if not d.is_finite() or d < 0:
        raise InputError(f"{label}: enter a number of zero or more")
    return str(d)


def _clean_money(value, label: str) -> int | None:
    if value in (None, ""):
        return None
    text = str(value).strip().replace(",", "").replace("₦", "").strip()
    if not re.fullmatch(r"\d+", text):
        raise InputError(f"{label}: enter the full amount in naira, with no abbreviations")
    return int(text)


def _clean_int(value, label: str) -> int | None:
    if value in (None, ""):
        return None
    try:
        n = int(str(value).strip())
    except ValueError:
        raise InputError(f"{label}: enter a whole number") from None
    if n < 0:
        raise InputError(f"{label}: enter a whole number of zero or more")
    return n


def clean_date(value, label: str) -> str | None:
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value.isoformat()
    try:
        return date.fromisoformat(str(value).strip()).isoformat()
    except ValueError:
        raise InputError(f"{label}: use the date format YYYY-MM-DD") from None


def _clean_text(value, label: str, limit: int = 2000) -> str | None:
    if value in (None, ""):
        return None
    text = str(value).strip()
    if len(text) > limit:
        raise InputError(f"{label}: too long")
    return text or None


def _clean_ratings(value, label: str) -> list[dict]:
    if value in (None, ""):
        return []
    if not isinstance(value, list):
        raise InputError(f"{label}: expected a list of ratings")
    out = []
    for r in value:
        if not isinstance(r, dict):
            raise InputError(f"{label}: each rating needs an agency, grade, expiry and owner")
        owner = (r.get("belongs_to") or "issuer").strip().lower()
        if owner not in ins.RATING_OWNERS:
            raise InputError(f"{label}: say whether the rating belongs to the issuer, a parent or the originator")
        entry = {
            "agency": _clean_text(r.get("agency"), "Rating agency", 100),
            "grade": _clean_text(r.get("grade"), "Rating grade", 100),
            "expiry": clean_date(r.get("expiry"), "Rating expiry"),
            "belongs_to": owner,
        }
        # A source can say a rating has expired without giving the date.
        if r.get("expired") in (True, "true", "yes", 1):
            entry["expired"] = True
        out.append(entry)
    return out


_SOURCE_KEY = re.compile(r"^[a-z][a-z0-9_]{0,59}$")


def _clean_sources(value, label: str) -> dict:
    """{field key: {"url": ..., "as_of": ...}}, or a JSON text of it (admin form)."""
    if value in (None, "", {}):
        return {}
    if isinstance(value, str):
        import json
        try:
            value = json.loads(value)
        except ValueError:
            raise InputError(f"{label}: expected a list of sources") from None
    if not isinstance(value, dict):
        raise InputError(f"{label}: expected a list of sources")
    out = {}
    for key, v in value.items():
        if not _SOURCE_KEY.match(str(key)):
            raise InputError(f"{label}: unknown figure {key!r}")
        if isinstance(v, str):
            v = {"url": v}
        if not isinstance(v, dict):
            raise InputError(f"{label}: each source needs a link or a date")
        entry = {"url": clean_url(v.get("url"), f"{label} ({key})"),
                 "as_of": _clean_text(v.get("as_of"), f"{label} ({key}) date", 300)}
        entry = {k: x for k, x in entry.items() if x}
        if entry:
            out[str(key)] = entry
    return out


_EXPIRY_TEXT = re.compile(r"expir\w*\s+(?:on\s+)?(\d{1,2}\s+[A-Za-z]+\.?\s+\d{4})", re.I)


def expiry_from_text(text) -> str | None:
    """The expiry date in a source note such as "Agusto release, expires 21
    Nov 2026" (ISO date), or None when the note gives none."""
    from datetime import datetime
    m = _EXPIRY_TEXT.search(str(text or ""))
    if not m:
        return None
    raw = m.group(1).replace(".", "")
    for fmt in ("%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(raw, fmt).date().isoformat()
        except ValueError:
            continue
    return None


def rating_is_expired(r: dict, today: date) -> bool:
    return bool(r.get("expired")) or bool(r.get("expiry") and date.fromisoformat(r["expiry"]) < today)


def _clean_names(value, label: str) -> list[str]:
    if value in (None, ""):
        return []
    if isinstance(value, str):
        value = [v for v in re.split(r"[\n;]", value)]
    if not isinstance(value, list):
        raise InputError(f"{label}: expected a list of names")
    return [str(v).strip() for v in value if str(v).strip()]


def clean_fields(itype: ins.InstrumentType, raw: dict) -> dict:
    """Validate and normalise the type-specific fields. Unknown keys are
    rejected so nothing unlabelled can slip onto a page."""
    raw = raw or {}
    known = ins.field_map(itype)
    unknown = sorted(set(raw) - set(known))
    if unknown:
        raise InputError(f"Fields not used for {itype.label}: {', '.join(unknown)}")
    out: dict = {}
    for key, f in known.items():
        v = raw.get(key)
        if f.type == ins.PERCENT or f.type == ins.DECIMAL:
            v = _clean_decimal(v, f.label)
        elif f.type == ins.MONEY:
            v = _clean_money(v, f.label)
        elif f.type == ins.INT:
            v = _clean_int(v, f.label)
        elif f.type == ins.DATE:
            v = clean_date(v, f.label)
        elif f.type == ins.URL:
            v = clean_url(v, f.label)
        elif f.type == ins.BOOL:
            v = bool(v) if v not in (None, "", "false", "0", 0) else None
        elif f.type == ins.RATINGS:
            v = _clean_ratings(v, f.label) or None
        elif f.type == ins.NAMES:
            v = _clean_names(v, f.label) or None
        elif f.type == ins.SOURCES:
            v = _clean_sources(v, f.label) or None
        elif f.type == ins.CHOICE:
            if v in (None, ""):
                v = None
            else:
                match = [c for c in f.choices if str(c) == str(v).strip()]
                if not match:
                    raise InputError(f"{f.label}: choose one of {', '.join(str(c) for c in f.choices)}")
                v = match[0]
        elif f.type == ins.LONGTEXT:
            v = _clean_text(v, f.label, f.max_length or 4000)
        else:
            v = _clean_text(v, f.label, f.max_length or 500)
        if v is not None:
            out[key] = v
    return out


# Types identified by their identity fields alone, whatever name the source
# gives the issuer: a Treasury bill is the same auction date and tenor.
NAME_FREE_IDENTITY = ("treasury_bill",)


def identity_key(instrument_type: str, name: str, series, tranche, fields: dict) -> tuple:
    itype = ins.get_type(instrument_type)
    parts = [instrument_type] + ([] if instrument_type in NAME_FREE_IDENTITY else [(name or "").strip().lower()])
    for key in (itype.identity_fields if itype else ("series", "tranche")):
        if key == "series":
            parts.append((series or "").strip().lower())
        elif key == "tranche":
            parts.append((tranche or "").strip().lower())
        else:
            parts.append(str(fields.get(key) or "").strip().lower())
    return tuple(parts)


def implied_yield_pct(discount_pct: Decimal, days: int) -> Decimal:
    """yield = d / (1 - d x days / 365), with d the discount rate as a decimal."""
    d = discount_pct / Decimal(100)
    return d / (Decimal(1) - d * Decimal(days) / Decimal(365)) * Decimal(100)


def yield_check(itype: ins.InstrumentType, fields: dict) -> dict | None:
    """Only where the formula fits and all three figures are published."""
    if not itype.yield_check:
        return None
    y_key, d_key, t_key = itype.yield_check
    y, d, t = fields.get(y_key), fields.get(d_key), fields.get(t_key)
    if y is None or d is None or t is None:
        return None
    implied = implied_yield_pct(Decimal(str(d)), int(t))
    diff = abs(Decimal(str(y)) - implied)
    return {
        "published_yield_pct": str(y),
        "implied_yield_pct": str(implied.quantize(Decimal("0.0001"))),
        "difference_pp": str(diff.quantize(Decimal("0.0001"))),
        "passes": diff <= YIELD_TOLERANCE_PP,
    }


def data_date(itype: ins.InstrumentType, fields: dict, source_checked_on: date | None) -> date | None:
    """Date of the latest data, for rows that are not time-limited."""
    dates = [date.fromisoformat(fields[k]) for k in itype.data_date_fields if fields.get(k)]
    if dates:
        return max(dates)
    return source_checked_on


def is_out_of_date(itype: ins.InstrumentType, fields: dict, source_checked_on: date | None, today: date,
                   closing_date: date | None = None) -> bool:
    if ins.is_time_limited(itype, fields, closing_date) or not itype.stale_after_days:
        return False
    checked = source_checked_on
    if checked is None:
        return True
    return (today - checked).days > itype.stale_after_days


def approval_checks(offer, today: date, others: list) -> list[dict]:
    """Return a list of {level, code, message}. `others` is every other row
    (used for the duplicate check)."""
    issues: list[dict] = []

    def err(code, message):
        issues.append({"level": "error", "code": code, "message": message})

    def warn(code, message):
        issues.append({"level": "warning", "code": code, "message": message})

    itype = ins.get_type(offer.instrument_type)
    if itype is None:
        err("unknown_type", "This instrument type is not included in the tracker.")
        return issues
    fields = offer.fields or {}

    if not (offer.name or "").strip():
        err("name_missing", f"{itype.name_label} is required.")
    if not offer.source_url:
        err("source_missing", "Add the source link. An entry without a source cannot be approved.")
    else:
        try:
            clean_url(offer.source_url, "Source")
        except InputError as e:
            err("source_invalid", str(e))
    if not offer.source_checked_on:
        err("checked_missing", "Add the date the source was checked.")

    time_limited = ins.is_time_limited(itype, fields, offer.closing_date)
    if time_limited and not offer.closing_date:
        err("closing_missing", "A time-limited offer needs a closing date before it can be approved.")
    if offer.opening_date and offer.closing_date and offer.closing_date < offer.opening_date:
        err("dates_order", "The closing date is before the opening date.")

    key = identity_key(offer.instrument_type, offer.name, offer.series, offer.tranche, fields)
    for other in others:
        if other.id == offer.id or other.status == "Withdrawn":
            continue
        if identity_key(other.instrument_type, other.name, other.series, other.tranche, other.fields or {}) == key:
            err("duplicate", "Another row has the same issuer, series and tranche.")
            break

    for r in fields.get("ratings") or []:
        if rating_is_expired(r, today):
            when = f" on {r['expiry']}" if r.get("expiry") else ""
            warn("rating_expired", f"Rating {r.get('agency') or ''} {r.get('grade') or ''} expired{when}.".replace("  ", " "))

    yc = yield_check(itype, fields)
    if yc and not yc["passes"]:
        err("yield_mismatch",
            f"Published yield {yc['published_yield_pct']}% does not match the discount rate and tenor "
            f"(implied {yc['implied_yield_pct']}%, difference {yc['difference_pp']} percentage points; "
            f"the limit is {YIELD_TOLERANCE_PP}).")

    if fields.get("profit_rate_pct") is not None and offer.instrument_type == "commercial_paper" and not fields.get("is_non_interest"):
        err("profit_rate_not_non_interest", "A profit rate is only used for non-interest offers. Tick 'Non-interest offer'.")
    if fields.get("is_non_interest") and fields.get("yield_pct") is not None:
        err("non_interest_yield", "A non-interest offer publishes a profit rate. Do not enter it as a yield.")

    if offer.instrument_type == "crowdfunding":
        if not fields.get("portal_url"):
            err("portal_missing", "Add the link to the intermediary's own portal.")
        reg = fields.get("sec_register_url")
        if not reg and not fields.get("registration_checked_on"):
            err("register_missing", "Add the link to its entry on the SEC register, or the date its registration was checked.")
        if reg:
            host = (urlparse(reg).hostname or "").lower()
            if not any(host == h or host.endswith("." + h) for h in SEC_REGISTER_HOSTS):
                err("register_not_sec", "The register link must be on the SEC Nigeria website (sec.gov.ng).")

    if ins.is_money_market_fund(offer.instrument_type, fields) and fields.get("tenor_years") is not None:
        warn("money_market_tenor", "Money market funds have no tenor: the tenor is not shown. Clear it.")

    if is_out_of_date(itype, fields, offer.source_checked_on, today, offer.closing_date):
        warn("out_of_date", f"Not checked within its normal update period ({itype.stale_after_days} days).")

    return issues


def has_errors(issues: list[dict]) -> bool:
    return any(i["level"] == "error" for i in issues)
