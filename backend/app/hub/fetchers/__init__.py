"""Optional daily fetchers for the investment hub. **Switched off by default.**

Four sources: CBN Treasury bill results, DMO FGN bond auction results, the
DMO FGN Savings Bond offer, and the SEC weekly net asset value report. Each
parses its page into Draft records and hands them to the importer, so every
record lands as a Draft, runs the phase 1 checks, and appears nowhere until
Richard approves it.

A fetcher runs only when all of these are true (hub admin -> Settings):
- the master switch `fetchers_enabled` is on, and its own switch is on;
- its page address is set, and is on that source's own website;
- the date its site's terms were checked is recorded;
- it has not already run today (Lagos): at most one request a day, even
  after a failure;
- the site's robots.txt allows our user agent to fetch that page.

On any failure it logs a `fetch_failed` event and does nothing else.

Cron (named here, **not installed**): see docs/investment-hub.md,
`python -m app.hub.fetchers` from the backend folder, once a day.
"""

import logging
from dataclasses import dataclass
from datetime import date
from typing import Callable
from urllib import robotparser
from urllib.error import HTTPError
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from app.hub import importer, service, settings_store
from app.hub.fetchers import parsers

log = logging.getLogger("app.hub.fetchers")

USER_AGENT = "WaterlineHubFetcher/1.0 (+https://waterline.ng/about/; information-only tracker; at most once a day)"
TIMEOUT_SECONDS = 20
MAX_BYTES = 5 * 1024 * 1024
CRON_COMMAND = "cd ~/waterline_backend && python -m app.hub.fetchers"


@dataclass(frozen=True)
class Fetcher:
    key: str
    label: str
    host: str  # the page must be on this site (or a subdomain of it)
    parse: Callable[[str, str, str], list[dict]]


FETCHERS: dict[str, Fetcher] = {f.key: f for f in (
    Fetcher("cbn_tbills", "CBN Treasury bill auction results", "cbn.gov.ng", parsers.cbn_tbills),
    Fetcher("dmo_fgn_bonds", "DMO FGN bond auction results", "dmo.gov.ng", parsers.dmo_fgn_bonds),
    Fetcher("dmo_savings_bonds", "DMO FGN Savings Bond offer", "dmo.gov.ng", parsers.dmo_savings_bonds),
    Fetcher("sec_weekly_nav", "SEC weekly net asset value report", "sec.gov.ng", parsers.sec_weekly_nav),
)}


class FetchError(Exception):
    pass


def http_get(url: str) -> bytes:
    """One polite GET. Replaced in tests: tests never make a live call."""
    from urllib.request import Request, urlopen

    req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,text/plain;q=0.9"})
    try:
        with urlopen(req, timeout=TIMEOUT_SECONDS) as resp:  # noqa: S310 (host is checked first)
            body = resp.read(MAX_BYTES + 1)
    except HTTPError as e:
        raise FetchError(f"HTTP {e.code}") from None
    except Exception as e:  # network, TLS, timeout
        raise FetchError(type(e).__name__) from None
    if len(body) > MAX_BYTES:
        raise FetchError("Page too large")
    return body


def on_host(url: str, host: str) -> bool:
    p = urlparse(url or "")
    h = (p.hostname or "").lower()
    return p.scheme == "https" and (h == host or h.endswith("." + host))


def robots_allows(url: str, get=None) -> bool:
    get = get or http_get
    p = urlparse(url)
    robots_url = f"{p.scheme}://{p.netloc}/robots.txt"
    try:
        text = get(robots_url).decode("utf-8", "replace")
    except FetchError as e:
        if str(e) in ("HTTP 404", "HTTP 410"):
            return True  # no robots.txt: fetching is allowed
        raise
    rp = robotparser.RobotFileParser()
    rp.parse(text.splitlines())
    return rp.can_fetch(USER_AGENT, url)


def status(db: Session) -> dict:
    s = settings_store
    return {
        "enabled": s.get(db, "fetchers_enabled"),
        "switches": s.get(db, "fetchers"),
        "urls": s.get(db, "fetcher_urls"),
        "terms_checked_on": s.get(db, "fetcher_terms_checked_on"),
        "last_run": s.get(db, "fetcher_last_run"),
        "labels": {k: f.label for k, f in FETCHERS.items()},
        "hosts": {k: f.host for k, f in FETCHERS.items()},
        "user_agent": USER_AGENT,
        "cron_command": CRON_COMMAND,
        "cron_installed": False,
    }


def _record(db: Session, key: str, today: date, result: str) -> None:
    runs = settings_store.get(db, "fetcher_last_run")
    runs[key] = {"date": today.isoformat(), "result": result}
    settings_store.put(db, "fetcher_last_run", runs)


def run_one(db: Session, key: str, today: date, get=None) -> dict:
    f = FETCHERS[key]
    get = get or http_get
    st = status(db)
    if not st["enabled"] or not st["switches"].get(key):
        return {"fetcher": key, "result": "off"}
    url = st["urls"].get(key) or ""
    if not on_host(url, f.host):
        return {"fetcher": key, "result": "skipped", "reason": f"Set the page address on https://{f.host} first."}
    if not st["terms_checked_on"].get(key):
        return {"fetcher": key, "result": "skipped", "reason": "Record the date the site's terms were checked first."}
    if (st["last_run"].get(key) or {}).get("date") == today.isoformat():
        return {"fetcher": key, "result": "skipped", "reason": "Already ran today (at most once a day)."}
    _record(db, key, today, "started")  # counts as today's one request, even if it fails
    try:
        if not robots_allows(url, get):
            raise FetchError("robots.txt does not allow this page")
        html = get(url).decode("utf-8", "replace")
        records = f.parse(html, url, today.isoformat())
        if not records:
            raise FetchError("No records found on the page (its layout may have changed)")
    except Exception as e:  # log it and do nothing else
        reason = str(e) if isinstance(e, FetchError) else f"Parse error ({type(e).__name__})"
        log.warning("hub fetcher %s failed: %s", key, reason)
        service.log(db, "fetch_failed", fetcher=key, reason=reason)
        _record(db, key, today, "failed")
        return {"fetcher": key, "result": "failed", "reason": reason}
    report = importer.run(db, records, today, origin=f"fetcher:{key}")
    _record(db, key, today, "ok")
    return {"fetcher": key, "result": "ok", "created": len(report["created"]), "updated": len(report["updated"]),
            "drafts_for_approved": len(report["drafts_for_approved"]), "unchanged": len(report["unchanged"]),
            "rejected": len(report["rejected"])}


def run_all(db: Session, today: date, get=None) -> list[dict]:
    if not settings_store.get(db, "fetchers_enabled"):
        return [{"fetcher": k, "result": "off"} for k in FETCHERS]
    return [run_one(db, k, today, get) for k in FETCHERS]
