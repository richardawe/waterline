"""Search pages: one page for each approved offer, issuer and instrument,
with a unique title and description, a canonical link and JSON-LD, plus an
XML sitemap of approved pages only. Drafts never get a page.

In phase 1 the pages are served by the API behind the preview password, and
carry noindex (meta tag and X-Robots-Tag) so they stay out of public indexes.
Canonical links point at the addresses they will have after a release.
Closed offers keep the same address and are marked as closed.
"""

import json
from datetime import date
from html import escape

from app.hub import instruments as ins
from app.hub import service

SITE = "https://waterline.ng"


def offer_path(slug: str) -> str:
    return f"/offers/{slug}/"


def issuer_path(slug: str) -> str:
    return f"/issuers/{slug}/"


def instrument_path(key: str) -> str:
    return f"/instruments/{key.replace('_', '-')}/"


def format_value(f: ins.Field, value) -> str:
    if f.type == ins.BOOL:
        return "Yes" if value else "No"
    if value in (None, "", []):
        return service.NOT_PUBLISHED
    if f.type == ins.PERCENT:
        return service.rate_text(value)
    if f.type == ins.MONEY:
        return f"₦{int(value):,}"
    if f.type == ins.DECIMAL:
        return f"₦{value}"
    if f.type == ins.DATE:
        d = date.fromisoformat(value)
        return f"{d.day} {d:%b %Y}"
    if f.type == ins.NAMES:
        return ", ".join(value)
    if f.type == ins.RATINGS:
        return "; ".join(format_rating(r) for r in value)
    return str(value)


def format_rating(r: dict) -> str:
    what = " ".join(p for p in (r.get("agency"), r.get("grade")) if p) or service.NOT_PUBLISHED
    owner = ins.RATING_OWNERS.get(r.get("belongs_to") or "issuer", "")
    expiry = r.get("expiry")
    if r.get("expired"):  # marked by service.serialize: never shown as current
        return f"{what} ({owner}; expired{' ' + _fmt_date(expiry) if expiry else ''})"
    expiry_text = format_value(ins.Field("e", "", ins.DATE), expiry) if expiry else service.NOT_PUBLISHED
    return f"{what} ({owner}; expiry {expiry_text})"


def _fmt_date(iso: str | None) -> str:
    return format_value(ins.Field("d", "", ins.DATE), iso)


def offer_title(o: dict) -> str:
    return " ".join(p for p in (o["name"], o["series"], o["tranche"]) if p)


def _head(title: str, description: str, canonical: str, jsonld: dict, preview: bool) -> str:
    robots = '<meta name="robots" content="noindex,nofollow,noarchive">' if preview else ""
    ld = json.dumps(jsonld, ensure_ascii=False).replace("</", "<\\/")
    return (
        "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
        f"<title>{escape(title)}</title><meta name=\"description\" content=\"{escape(description)}\">"
        f"<link rel=\"canonical\" href=\"{escape(canonical)}\">{robots}"
        f"<script type=\"application/ld+json\">{ld}</script>"
        "<style>body{font-family:system-ui,sans-serif;line-height:1.55;max-width:860px;margin:0 auto;padding:20px;color:#0d1311}"
        "dl{display:grid;grid-template-columns:minmax(160px,1fr) 2fr;gap:6px 18px}dt{color:#56615b}dd{margin:0}"
        ".badge{display:inline-block;padding:2px 8px;border-radius:99px;border:1px solid #cdd5d0;font-size:13px;margin-right:6px}"
        ".test{background:#fff5dc;border-color:#8a5a00;color:#8a5a00}footer{margin-top:32px;padding-top:14px;border-top:1px solid #cdd5d0;font-size:14px}footer a{margin-right:14px}"
        "a{color:#0f5f4d}</style></head><body>"
    )


def _preview_banner(preview: bool) -> str:
    return "<p class=\"badge test\">Password preview. Not public.</p>" if preview else ""


def _footer() -> str:
    """The information-only notice is on About and Terms; these pages link to them."""
    links = "".join(f"<a href=\"{SITE}/{p}/\">{label}</a>" for p, label in (("about", "About"), ("terms", "Terms"), ("privacy", "Privacy")))
    return f"<footer>{links}</footer>"


def offer_rows(o: dict, itype) -> list[tuple[str, str]]:
    """The published facts of an offer, in order. A missing figure is left
    out (no "Not published" row); private notes are never included."""
    rows = [(o["name_label"], o["name"])]
    if itype and itype.series_label and o["series"]:
        rows.append((itype.series_label, o["series"]))
    if itype and itype.tranche_label and o["tranche"]:
        rows.append((itype.tranche_label, o["tranche"]))
    if o["opening_date"]:
        rows.append(("Opening date (Lagos)", _fmt_date(o["opening_date"])))
    if o["closing_date"]:
        rows.append(("Closing date (Lagos)", _fmt_date(o["closing_date"])))
    for f in itype.fields if itype else ():
        if f.key == "is_listed" and not itype.can_be_listed:
            continue
        if f.type == ins.SOURCES:
            continue  # listed with links after the source
        value = o["fields"].get(f.key)
        if (value is not True) if f.type == ins.BOOL else value in (None, "", []):
            continue
        rows.append((f.label, format_value(f, value)))
    if not o["time_limited"] and o.get("data_date"):
        rows.append(("Date of latest data", _fmt_date(o.get("data_date"))))
    return rows


def offer_page(o: dict, preview: bool = True) -> str:
    itype = ins.get_type(o["instrument_type"])
    title_core = offer_title(o)
    title = f"{title_core}: {o['instrument_label']} | Waterline"
    rate = "; ".join(f"{r['label']} {service.rate_text(r['value_pct'])}" for r in o["rates"])
    if o["time_limited"]:
        when = f"closing {_fmt_date(o['closing_date'])}" if o["closing_date"] else ""
    else:
        when = f"data as of {_fmt_date(o.get('data_date'))}" if o.get("data_date") else ""
    facts = "; ".join(p for p in (rate, when) if p)
    description = f"{o['instrument_label']} from {o['name']}{': ' + facts if facts else ''}. Published facts and source. Information only."
    canonical = SITE + offer_path(o["slug"])
    jsonld = {
        "@context": "https://schema.org", "@type": "WebPage", "name": title, "description": description, "url": canonical,
        "isAccessibleForFree": True,
        "about": {"@type": "FinancialProduct", "name": title_core, "category": o["instrument_label"],
                  "provider": {"@type": "Organization", "name": o["name"]}},
        "publisher": {"@type": "Organization", "name": "Waterline", "url": SITE + "/"},
    }
    if o["source_checked_on"]:
        jsonld["dateModified"] = o["source_checked_on"]
    badges = f"<span class=\"badge\">{escape(o['status'])}</span>"
    if o["is_test_data"]:
        badges += f"<span class=\"badge test\">{service.TEST_DATA_LABEL}</span>"
    if o.get("out_of_date"):
        badges += "<span class=\"badge\">Out of date</span>"
    rows = offer_rows(o, itype)
    src = (f"<a href=\"{escape(o['source_url'])}\" rel=\"nofollow noopener\">{escape(o['source_url'])}</a>"
           if o["source_url"] else None)
    dl = "".join(f"<dt>{escape(k)}</dt><dd>{escape(str(v))}</dd>" for k, v in rows)
    if src:
        dl += f"<dt>Source</dt><dd>{src}</dd>"
    labels = {"rating": "Rating", "rating_agency": "Rating agency", **({f.key: f.label for f in itype.fields} if itype else {})}
    for key, entry in ((o["fields"] or {}).get("field_sources") or {}).items():
        link = (f"<a href=\"{escape(entry['url'])}\" rel=\"nofollow noopener\">{escape(entry['url'])}</a>"
                if entry.get("url") else "")
        when = escape(entry["as_of"]) if entry.get("as_of") else ""
        dl += f"<dt>Source: {escape(labels.get(key, key))}</dt><dd>{link}{' (' + when + ')' if link and when else when}</dd>"
    if o["source_checked_on"]:
        dl += f"<dt>Date checked</dt><dd>{escape(_fmt_date(o['source_checked_on']))}</dd>"
    return (
        _head(title, description, canonical, jsonld, preview) + _preview_banner(preview)
        + f"<p><a href=\"{escape(SITE + instrument_path(o['instrument_type']))}\">{escape(o['instrument_label'])}</a>"
        f" · <a href=\"{escape(SITE + issuer_path(o['issuer_slug']))}\">{escape(o['name'])}</a></p>"
        f"<h1>{escape(title_core)}</h1><p>{badges}</p><dl>{dl}</dl>{_footer()}</body></html>"
    )


def _list_page(title: str, description: str, canonical: str, offers: list[dict], about: dict, preview: bool) -> str:
    items = [{"@type": "ListItem", "position": i + 1, "url": SITE + offer_path(o["slug"]), "name": offer_title(o)}
             for i, o in enumerate(offers)]
    jsonld = {"@context": "https://schema.org", "@type": "CollectionPage", "name": title, "description": description,
              "url": canonical, "about": about,
              "mainEntity": {"@type": "ItemList", "itemListElement": items}}
    lis = "".join(
        f"<li><a href=\"{escape(SITE + offer_path(o['slug']))}\">{escape(offer_title(o))}</a> "
        f"<span class=\"badge\">{escape(o['status'])}</span>"
        + (f"<span class=\"badge test\">{service.TEST_DATA_LABEL}</span>" if o["is_test_data"] else "") + "</li>"
        for o in offers
    )
    return (_head(title, description, canonical, jsonld, preview) + _preview_banner(preview)
            + f"<h1>{escape(title.split(' | ')[0])}</h1><p>{escape(description)}</p><ul>{lis}</ul>{_footer()}</body></html>")


def issuer_page(name: str, slug: str, offers: list[dict], preview: bool = True) -> str:
    title = f"{name}: offers and published facts | Waterline"
    description = f"Approved offers from {name} tracked by Waterline, with sources and dates checked. Information only."
    return _list_page(title, description, SITE + issuer_path(slug), offers,
                      {"@type": "Organization", "name": name}, preview)


def instrument_page(key: str, offers: list[dict], preview: bool = True) -> str:
    t = ins.get_type(key)
    title = f"{t.plural} in Nigeria: published offers and data | Waterline"
    description = f"{t.description} Approved rows tracked by Waterline, with sources. Information only."
    return _list_page(title, description, SITE + instrument_path(key), offers,
                      {"@type": "Thing", "name": t.plural}, preview)


def site(offers: list[dict], preview: bool = True) -> dict[str, str]:
    """Every search page, keyed by its public path. `offers` must already be
    public (approved) rows: drafts are filtered out by the caller."""
    pages: dict[str, str] = {}
    by_issuer: dict[str, list[dict]] = {}
    by_type: dict[str, list[dict]] = {}
    for o in offers:
        pages[offer_path(o["slug"])] = offer_page(o, preview)
        by_issuer.setdefault(o["issuer_slug"], []).append(o)
        by_type.setdefault(o["instrument_type"], []).append(o)
    for slug, group in by_issuer.items():
        pages[issuer_path(slug)] = issuer_page(group[0]["name"], slug, group, preview)
    for key, group in by_type.items():
        pages[instrument_path(key)] = instrument_page(key, group, preview)
    return pages


def sitemap(paths: list[str]) -> str:
    urls = "".join(f"<url><loc>{escape(SITE + p)}</loc></url>" for p in sorted(paths))
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>\n'
