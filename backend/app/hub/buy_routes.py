"""Where you can buy this: named routes to firms, and click counts.

- A route is a firm's own sign-up or product page for one or more
  instrument types, or for one specific offer or fund (`offer_slug`). Each
  shows the firm, what you can buy there, the published minimum if known,
  the firm's official page as the source, and the date the links were checked.
- Offer pages list the active routes for the offer alphabetically by firm,
  with no ranking. With no active route the generic how-to-buy line
  (app/hub/how_to_buy.py) is shown instead, as before.
- Every route link goes through /go/<route_id>?offer=<slug>: it logs the
  click (offer, route, firm, instrument type, time, the referring hub page
  and a hashed random session id; never an IP address, the user agent or
  personal data) and redirects to the stored route URL only, with
  utm_source=waterline, utm_medium=referral and utm_campaign=<instrument>.
  Known bots are redirected but not counted.
- Routes are loaded from a checked data file (data/investment-hub/) through
  hub admin → Routes → Import, never by a migration.
"""

import csv
import hashlib
import io
import re
from datetime import date, datetime, timedelta
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.hub import checks
from app.hub import instruments as ins
from app.hub.models import HubOffer, HubRoute, HubRouteClick

LABEL = "Where you can buy this"
UTM = {"utm_source": "waterline", "utm_medium": "referral"}  # utm_campaign is the instrument type
FIRM_MAX, MINIMUM_MAX = 200, 120
OWN_HOSTS = {"waterline.ng", "www.waterline.ng", "localhost", "127.0.0.1"}
PERIODS = {"last_7_days": 7, "last_30_days": 30, "all_time": None}

# Crawlers, link previews, monitors and scripted clients. An empty user
# agent counts as a bot. The user agent is only read here, never stored.
BOT_RE = re.compile(
    r"bot\b|bot/|crawl|spider|slurp|scrap|preview|fetch|monitor|headless|phantom|lighthouse|pagespeed|gtmetrix|"
    r"facebookexternalhit|whatsapp|telegram|embedly|quora link|pinterest|bingpreview|"
    r"^curl|wget|python|httpx|aiohttp|okhttp|java/|go-http|axios|node-fetch|libwww|httpclient|postman", re.I)
SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


class RouteError(ValueError):
    pass


def is_bot(user_agent: str | None) -> bool:
    return not (user_agent or "").strip() or bool(BOT_RE.search(user_agent))


def session_hash(token: str | None) -> str | None:
    """A hash of the random id the page keeps for this browser tab
    (sessionStorage). Never linked to an IP address or a person."""
    if not token or not SESSION_RE.match(token):
        return None
    return hashlib.sha256(("wl-hub-session:" + token).encode()).hexdigest()


# --- admin: clean, save, import -------------------------------------------------

def clean_route(data: dict) -> dict:
    if not isinstance(data, dict):
        raise RouteError("Each route is an object with firm, instrument_types, url, source_url and checked_date")
    firm = " ".join(str(data.get("firm") or "").split())
    if not firm or len(firm) > FIRM_MAX:
        raise RouteError(f"Enter the firm's name (up to {FIRM_MAX} characters).")
    types = data.get("instrument_types") or []
    if not isinstance(types, list) or not types:
        raise RouteError("Choose at least one instrument type.")
    bad = [t for t in types if t not in ins.TYPES]
    if bad:
        raise RouteError(f"Unknown instrument type: {', '.join(map(str, bad))}")
    slug = str(data.get("offer_slug") or "").strip() or None
    if slug and (len(slug) > 200 or not re.fullmatch(r"[a-z0-9-]+", slug)):
        raise RouteError("The offer must be an offer address (its slug), or left empty for every offer of these types.")
    try:
        url = checks.clean_url(data.get("url"), "Route link")
        source = checks.clean_url(data.get("source_url"), "Source")
        checked_on = checks.clean_date(data.get("checked_date"), "Date checked")
    except checks.InputError as e:
        raise RouteError(str(e)) from None
    if not url or not source:
        raise RouteError("Enter the firm's link and its official source page.")
    if not checked_on:
        raise RouteError("Enter the date the links were checked.")
    minimum = " ".join(str(data.get("minimum") or "").split()) or None
    if minimum and len(minimum) > MINIMUM_MAX:
        raise RouteError(f"Keep the minimum under {MINIMUM_MAX} characters.")
    active = data.get("active")
    return {"firm": firm, "instrument_types": sorted(set(types), key=list(ins.TYPES).index), "offer_slug": slug,
            "url": url, "minimum": minimum, "source_url": source, "checked_date": date.fromisoformat(checked_on),
            "active": True if active is None else bool(active)}


def route_out(r: HubRoute) -> dict:
    return {"id": r.id, "firm": r.firm, "instrument_types": r.instrument_types or [], "offer_slug": r.offer_slug,
            "url": r.url, "minimum": r.minimum, "source_url": r.source_url,
            "checked_date": r.checked_date.isoformat() if r.checked_date else None, "active": r.active,
            "updated_at": r.updated_at.isoformat() if r.updated_at else None}


def save(db: Session, data: dict, route: HubRoute | None = None) -> HubRoute:
    clean = clean_route(data)
    if route is None:
        route = HubRoute()
        db.add(route)
    for k, v in clean.items():
        setattr(route, k, v)
    db.flush()
    return route


def _match_key(d: dict) -> tuple:
    return (d["firm"].casefold(), d["url"], d["offer_slug"] or "", tuple(d["instrument_types"]))


def import_routes(db: Session, records, dry_run: bool = False) -> dict:
    """A JSON array of routes. A record with the same firm, link, offer and
    instrument types as a saved route updates it; others are added. Nothing
    is deleted."""
    if not isinstance(records, list):
        raise RouteError("The routes file must be a JSON array.")
    existing = {_match_key(route_out(r)): r for r in db.scalars(select(HubRoute)).all()}
    slugs = set(db.scalars(select(HubOffer.slug)).all())
    report = {"dry_run": dry_run, "total": len(records), "created": [], "updated": [], "rejected": [], "no_matching_offer": []}
    for i, rec in enumerate(records, start=1):
        try:
            clean = clean_route(rec)
        except RouteError as e:
            report["rejected"].append({"index": i, "firm": str((rec or {}).get("firm") if isinstance(rec, dict) else ""), "reason": str(e)})
            continue
        item = {"index": i, "firm": clean["firm"], "offer_slug": clean["offer_slug"], "instrument_types": clean["instrument_types"]}
        if clean["offer_slug"] and clean["offer_slug"] not in slugs:
            report["no_matching_offer"].append(item)
        route = existing.get(_match_key(clean))
        report["updated" if route else "created"].append(item)
        if not dry_run:
            route = save(db, rec, route)
            existing[_match_key(clean)] = route
    return report


# --- public: routes on an offer ----------------------------------------------

def active_routes(db: Session) -> list[HubRoute]:
    return db.scalars(select(HubRoute).where(HubRoute.active.is_(True))).all()


def for_offer(routes: list[HubRoute], offer: dict) -> list[dict]:
    """The active routes for one serialised public offer, alphabetically by
    firm. An offer-specific route applies to that offer only; a route with
    no offer applies to every offer of its types. None for the archive."""
    if offer.get("is_archived") or offer.get("status") == "Withdrawn":
        return []
    slug, itype = offer.get("slug"), offer.get("instrument_type")
    out = []
    for r in routes:
        if r.offer_slug:
            if r.offer_slug != slug:
                continue
        elif itype not in (r.instrument_types or []):
            continue
        out.append(public_route(r, offer))
    return sorted(out, key=lambda x: (x["firm"].casefold(), x["what"].casefold(), x["id"]))


def _what(r: HubRoute, offer: dict) -> str:
    if r.offer_slug:
        return " ".join(x for x in (offer.get("name"), offer.get("series"), offer.get("tranche")) if x)
    return ", ".join(ins.TYPES[t].plural for t in (r.instrument_types or []) if t in ins.TYPES)


def public_route(r: HubRoute, offer: dict) -> dict:
    """What an offer page shows. The link is /go/<id>, never the raw URL."""
    return {"id": r.id, "firm": r.firm, "what": _what(r, offer), "minimum": r.minimum,
            "source_url": r.source_url, "source_host": host(r.source_url), "host": host(r.url),
            "checked_date": r.checked_date.isoformat() if r.checked_date else None,
            "go": f"/go/{r.id}?offer={offer.get('slug')}"}


def host(url: str) -> str:
    h = (urlparse(url).hostname or "").lower()
    return h[4:] if h.startswith("www.") else h


# --- /go/: redirect and click log ----------------------------------------------

def campaign_for(route: HubRoute, offer: HubOffer | None) -> str:
    types = route.instrument_types or []
    if offer is not None and (route.offer_slug == offer.slug or offer.instrument_type in types):
        return offer.instrument_type
    return types[0] if types else "other"


def target_url(route_url: str, instrument: str) -> str:
    """The stored route URL with the UTM parameters. Its own query string
    is kept; any utm_ values it had are replaced by ours."""
    p = urlparse(route_url)
    query = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if k not in ("utm_source", "utm_medium", "utm_campaign")]
    query += list(UTM.items()) + [("utm_campaign", instrument)]
    return urlunparse(p._replace(query=urlencode(query)))


def referrer_page(referer: str | None) -> str | None:
    """A hub page's path and query; for another site, its host only."""
    if not referer:
        return None
    p = urlparse(referer)
    h = (p.hostname or "").lower()
    if not h:
        return None
    if h in OWN_HOSTS:
        return ((p.path or "/") + ("?" + p.query if p.query else ""))[:300]
    return h[:300]


def log_click(db: Session, route: HubRoute, offer: HubOffer | None, instrument: str, referer: str | None,
              session: str | None, now: datetime) -> HubRouteClick:
    click = HubRouteClick(route_id=route.id, offer_id=offer.id if offer else None, offer_slug=offer.slug if offer else None,
                          firm=route.firm, instrument_type=instrument, referrer=referrer_page(referer),
                          session_hash=session_hash(session), created_at=now)
    db.add(click)
    return click


# --- admin: clicks dashboard ------------------------------------------------------

def _titles(db: Session) -> dict[str, str]:
    return {o.slug: " ".join(x for x in (o.name, o.series, o.tranche) if x) for o in db.scalars(select(HubOffer)).all()}


def clicks_summary(db: Session, now: datetime) -> dict:
    """Clicks by offer, by firm and by instrument over 7 days, 30 days and
    all time, with distinct sessions for each period."""
    rows = db.execute(select(HubRouteClick.offer_slug, HubRouteClick.firm, HubRouteClick.instrument_type,
                             HubRouteClick.session_hash, HubRouteClick.created_at)).all()
    titles = _titles(db)
    labels = {"offer": lambda k: titles.get(k, k) if k else "(no offer)",
              "firm": lambda k: k,
              "instrument": lambda k: ins.TYPES[k].plural if k in ins.TYPES else k}
    out = {}
    for dim, idx in (("offer", 0), ("firm", 1), ("instrument", 2)):
        groups: dict = {}
        for r in rows:
            g = groups.setdefault(r[idx] or "", {p: [0, set()] for p in PERIODS})
            for p, days in PERIODS.items():
                if days is None or r[4] >= now - timedelta(days=days):
                    g[p][0] += 1
                    if r[3]:
                        g[p][1].add(r[3])
        out[dim] = sorted(({"key": k or None, "label": labels[dim](k), **{p: v[0] for p, v in g.items()},
                            **{p + "_sessions": len(v[1]) for p, v in g.items()}} for k, g in groups.items()),
                          key=lambda x: (-x["all_time"], str(x["label"]).casefold()))
    out["totals"] = {p: sum(1 for r in rows if days is None or r[4] >= now - timedelta(days=days)) for p, days in PERIODS.items()}
    return out


def csv_text(header: list[str], rows: list[list]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    w.writerows(rows)
    return buf.getvalue()


def clicks_csv(summary: dict) -> str:
    rows = []
    for dim in ("offer", "firm", "instrument"):
        for g in summary[dim]:
            rows.append([dim, g["key"] or "", g["label"]] + [g[p] for p in PERIODS] + [g[p + "_sessions"] for p in PERIODS])
    return csv_text(["by", "key", "label", *PERIODS, *(p + "_sessions" for p in PERIODS)], rows)
