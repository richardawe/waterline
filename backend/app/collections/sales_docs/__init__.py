"""Sales document packs for prospects (ops → Leads → a prospect → Document pack).

Each live prospect segment with a pack (school, estate) has four designed
pages, stored in this folder: a one-page introduction, how it works, pricing
at the segment's success fee, and an anonymised sample monthly report.

- <segment>.json   the words, with $org_name and $fee_text filled from the record
- pack.html        the page layout (string.Template placeholders)
- pack.css         brand styles (colours from assets/tokens.css)
- images/*.svg     the logo and the segment illustration, inlined

The same content gives two outputs:
- HTML, shown in the ops portal and on the prospect's unlisted link
  (/collections/info/<token>). Print / Save as PDF happens in the browser, as
  for the proposal letter.
- A PDF built here with the standard library (app.collections.pdf; new pip
  packages can't be installed on the server), for email attachments and the
  WhatsApp document header. It follows the same layout in simpler form.

The organisation's name and the fee are the only things filled in. The fee
is the segment's current default success fee (Segments; 20% unless changed).
The sample report is fixed, made-up data: no real debtor appears anywhere.
"""

import html
import json
import math
import re
import secrets
from functools import lru_cache
from pathlib import Path
from string import Template

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.collections import emailer, pdf, segments, settings_store
from app.collections.models import Prospect, ProspectTouch

HERE = Path(__file__).resolve().parent
SEGMENTS = ("school", "estate")
PAGES = ("One-page introduction", "How it works", "Pricing", "Sample report (anonymised)")
SAMPLE_ORG = {"school": "Your school", "estate": "Your estate"}
SITE_PAGE = {"school": "/collections/schools/", "estate": "/collections/estates/"}
COMPANY = "3D7 Technologies Limited (RC 6979200)"
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{32,64}$")


class PackError(ValueError):
    pass


def available(segment: str | None) -> bool:
    return segment in SEGMENTS


@lru_cache(maxsize=None)
def _file(name: str) -> str:
    return (HERE / name).read_text(encoding="utf-8")


@lru_cache(maxsize=None)
def content(segment: str) -> dict:
    if segment not in SEGMENTS:
        raise PackError("There's no document pack for this kind of organisation yet.")
    return json.loads(_file(f"{segment}.json"))


# ---------------------------------------------------------------- values


def fee_info(db: Session, segment: str) -> dict:
    """The segment's default success fee, as the pack shows it."""
    try:
        schedule = segments.default_fee_schedule(db, segment)
    except Exception:  # an unknown or retired segment: fall back to the standard rate
        schedule = {"type": "flat", "percent": 20}
    text = segments.describe_fee(schedule)
    if schedule["type"] == "flat":
        pct = float(schedule["percent"])
        return {"text": text, "headline": f"{pct:g}%", "caption": "of confirmed recoveries. Nothing else.",
                "tiers": [], "example_percent": pct}
    pcts = [float(t["percent"]) for t in schedule["tiers"]]
    return {"text": text, "headline": f"From {min(pcts):g}%", "caption": "of confirmed recoveries, by how long overdue:",
            "tiers": [t.strip() for t in text.split(",")], "example_percent": pcts[0]}


def money(amount: float, for_pdf: bool = False) -> str:
    return ("NGN " if for_pdf else "₦") + f"{amount:,.0f}"


def _values(db: Session, segment: str, org_name: str) -> dict:
    fee = fee_info(db, segment)
    return {
        "org_name": (org_name or SAMPLE_ORG[segment]).strip(), "fee": fee, "fee_text": fee["text"],
        "email": settings_store.get(db, "contact_email"), "phone": settings_store.get(db, "contact_whatsapp"),
        "site": emailer.site_url(SITE_PAGE[segment]),
    }


def _fill(text: str, v: dict, escape: bool) -> str:
    """Content text with $org_name / $fee_text filled (HTML-escaped when escape)."""
    e = html.escape if escape else (lambda s: s)
    return Template(e(text)).safe_substitute(org_name=e(v["org_name"]), fee_text=e(v["fee_text"]))


def _report(c: dict, v: dict) -> dict:
    rows = c["report"]["rows"]
    owed = sum(r[2] for r in rows)
    paid = sum(r[3] for r in rows)
    fee = round(paid * v["fee"]["example_percent"] / 100)
    return {"owed": owed, "paid": paid, "fee": fee, "keep": paid - fee, "count": len(rows),
            "plans": sum(1 for r in rows if r[4].startswith("On a plan"))}


def _example(c: dict, v: dict) -> dict:
    amount = c["pricing"]["example_amount"]
    pct = v["fee"]["example_percent"]
    fee = round(amount * pct / 100)
    return {"amount": amount, "pct": pct, "fee": fee, "keep": amount - fee}


def _status_class(status: str) -> str:
    if status == "Paid in full":
        return "paid"
    if status.startswith("On a plan"):
        return "plan"
    if status == "Asked us to stop":
        return "stop"
    return ""


def title(org_name: str) -> str:
    return f"Waterline Collections for {org_name}"


def filename(org_name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "-", org_name).strip("-")[:60] or "organisation"
    return f"Waterline-Collections-{slug}.pdf"


# ---------------------------------------------------------------- HTML


def render_html(db: Session, segment: str, org_name: str | None = None, *, pdf_url: str | None = None,
                toolbar: bool = False) -> str:
    """The whole pack as one HTML document. toolbar adds the Print / Download
    PDF bar shown on the prospect's link (hidden when printed)."""
    c = content(segment)
    v = _values(db, segment, org_name or "")
    e = html.escape
    f = lambda s: _fill(s, v, True)  # noqa: E731
    ex, rep = _example(c, v), _report(c, v)
    fee = v["fee"]
    keep_label = c["pricing"]["example_keep"]

    def foot(n: int) -> str:
        return (f'<footer class="pfoot"><span>Waterline Collections · A service of {e(COMPANY)}, Lagos<br>'
                f'{e(v["email"])} · {e(v["phone"])} · <a href="{e(v["site"])}">{e(v["site"].split("://", 1)[-1].rstrip("/"))}</a></span>'
                f'<span>Prepared for {e(v["org_name"])} · {n} / {len(PAGES)}</span></footer>')

    bar = ""
    if toolbar:
        bar = ('<div class="toolbar"><span class="tb-brand">' + _file("images/logo.svg") + 'Waterline Collections</span>'
               '<span class="tb-btns"><button type="button" onclick="window.print()">Print / Save as PDF</button>'
               + (f'<a class="ghost" href="{e(pdf_url)}" download>Download PDF</a>' if pdf_url else "") + '</span></div>')
    rows = "".join(
        f'<tr><td>{e(r[0])}</td><td>{e(r[1])}</td><td class="num">{money(r[2])}</td><td class="num">{money(r[3])}</td>'
        f'<td><span class="status {_status_class(r[4])}">{e(r[4])}</span></td></tr>' for r in c["report"]["rows"])
    tiles = [("Owed on the list", money(rep["owed"]), ""), ("Recovered this month", money(rep["paid"]), ""),
             (f"Waterline fee ({fee['example_percent']:g}%)", money(rep["fee"]), ""),
             (keep_label, money(rep["keep"]), " accent")]
    values = {
        "title": e(title(v["org_name"])), "css": _file("pack.css"), "toolbar": bar,
        "logo": _file("images/logo.svg"), "hero": _file(f"images/{segment}.svg"), "org_name": e(v["org_name"]),
        "intro_kicker": f(c["intro"]["kicker"]), "intro_headline": f(c["intro"]["headline"]),
        "intro_lede": f(c["intro"]["lede"]), "intro_cta": f(c["intro"]["cta"]),
        "intro_points": "".join(f'<div class="point"><h3>{f(p["title"])}</h3><p>{f(p["text"])}</p></div>'
                                for p in c["intro"]["points"]),
        "how_kicker": f(c["how"]["kicker"]), "how_headline": f(c["how"]["headline"]), "how_lede": f(c["how"]["lede"]),
        "how_steps": "".join(f'<li><span class="num">{i}</span><div><h3>{f(s["title"])}</h3><p>{f(s["text"])}</p></div></li>'
                             for i, s in enumerate(c["how"]["steps"], start=1)),
        "promises_title": f(c["how"]["promises_title"]),
        "promises": "".join(f"<li>{f(x)}</li>" for x in c["how"]["promises"]),
        "pricing_kicker": f(c["pricing"]["kicker"]), "pricing_headline": f(c["pricing"]["headline"]),
        "pricing_lede": f(c["pricing"]["lede"]), "fee_headline": e(fee["headline"]), "fee_caption": e(fee["caption"]),
        "fee_tiers": ('<ul class="tiers">' + "".join(f"<li>{e(t)}</li>" for t in fee["tiers"]) + "</ul>") if fee["tiers"] else "",
        "included_title": f(c["pricing"]["included_title"]),
        "included": "".join(f"<li>{f(x)}</li>" for x in c["pricing"]["included"]),
        "example_title": f(c["pricing"]["example_title"]),
        "example_aria": e(f"{keep_label}: {money(ex['keep'])}; Waterline fee: {money(ex['fee'])}"),
        "keep_pct": f"{100 - ex['pct']:g}", "fee_pct": f"{ex['pct']:g}",
        "example_rows": (f'<span>{f(c["pricing"]["example_recovered"])}</span><span>{money(ex["amount"])}</span>'
                         f'<span>Waterline fee at {ex["pct"]:g}%</span><span>{money(ex["fee"])}</span>'
                         f'<span class="tot">{e(keep_label)} (already in its account)</span><span class="tot">{money(ex["keep"])}</span>'),
        "faq": "".join(f'<div><h3>{f(q["q"])}</h3><p>{f(q["a"])}</p></div>' for q in c["pricing"]["faq"]),
        "report_kicker": f(c["report"]["kicker"]), "report_headline": f(c["report"]["headline"]),
        "report_lede": f(c["report"]["lede"]),
        "report_tiles": "".join(f'<div class="tile{cls}"><div class="t-label">{e(lbl)}</div><div class="t-value">{val}</div></div>'
                                for lbl, val, cls in tiles),
        "report_head": "".join(f'<th{" class=num" if i in (2, 3) else ""}>{e(h)}</th>'
                               for i, h in enumerate(c["report"]["columns"])),
        "report_rows": rows,
        "report_total": (f'<td colspan="2">{rep["count"]} balances · {rep["plans"]} on a plan</td>'
                         f'<td class="num">{money(rep["owed"])}</td><td class="num">{money(rep["paid"])}</td><td></td>'),
        "report_footnote": f(c["report"]["footnote"]),
    }
    for n in range(1, len(PAGES) + 1):
        values[f"footer_{n}"] = foot(n)
    return Template(_file("pack.html")).substitute(values)


# ---------------------------------------------------------------- PDF

INK, TEXT, DIM, LINE = "#061a1d", "#0d1311", "#56615b", "#e2e7e4"
ACCENT, ACCENT_SOFT, WATER, WATER_SOFT, MINT = "#0f5f4d", "#e5f1ec", "#2a86a8", "#e5f2f7", "#7fe7c8"
PAPER, AMBER, AMBER_SOFT = "#e9f3f1", "#8a5a00", "#fff5dc"
M = 46.0  # page margin (about 16 mm)


def _logo(pg: pdf.Page, x: float, y: float, s: float) -> None:
    k = s / 40
    pg.round_rect(x, y, s, s, 10 * k, fill=ACCENT)
    wave = [(x + (8 + i) * k, y + (25 - 1.5 * math.sin(i / 24 * 3 * math.pi)) * k) for i in range(0, 25)]
    pg.polygon(wave, stroke=MINT, line_width=2.2 * k, closed=False)
    pg.polygon([(x + 9 * k, y + 11 * k), (x + 13.2 * k, y + 21.5 * k), (x + 17 * k, y + 13 * k), (x + 20 * k, y + 21.5 * k),
                (x + 23 * k, y + 13 * k), (x + 26.8 * k, y + 21.5 * k), (x + 31 * k, y + 11 * k)],
               stroke="#ffffff", line_width=2.6 * k, closed=False)


def _water(pg: pdf.Page, x: float, y: float, w: float, h: float, color: str) -> None:
    pts = [(x + w * i / 40, y + h * 0.35 + h * 0.18 * math.sin(i / 40 * 4 * math.pi)) for i in range(41)]
    pg.polygon(pts + [(x + w, y + h), (x, y + h)], fill=color)


def _hero(pg: pdf.Page, segment: str, x: float, y: float, s: float) -> None:
    """The segment illustration (images/<segment>.svg), drawn with PDF shapes."""
    R = lambda a, b, w, h, fill, r=0: pg.round_rect(x + a * s, y + b * s, w * s, h * s, r * s, fill=fill)  # noqa: E731
    P = lambda pts, fill: pg.polygon([(x + a * s, y + b * s) for a, b in pts], fill=fill)  # noqa: E731
    if segment == "school":
        pg.circle(x + 252 * s, y + 58 * s, 26 * s, fill=MINT)
        R(58, 96, 204, 96, PAPER, 4)
        P([(46, 100), (160, 44), (274, 100)], ACCENT)
        R(140, 54, 40, 28, PAPER, 3)
        pg.circle(x + 160 * s, y + 68 * s, 9 * s, stroke=ACCENT, line_width=2.5 * s)
        R(146, 140, 28, 52, ACCENT, 3)
        for a in (78, 112, 182, 216):
            for b in (114, 150):
                R(a, b, 26, 22, WATER, 3)
        pg.line(x + 160 * s, y + 20 * s, x + 160 * s, y + 44 * s, PAPER, 2.5 * s)
        P([(160, 20), (180, 20), (175, 26), (180, 32), (160, 32)], MINT)
    else:
        pg.circle(x + 64 * s, y + 54 * s, 24 * s, fill=MINT)
        R(150, 42, 96, 150, PAPER, 4)
        for a in (164, 212):
            for b in (58, 88, 118):
                R(a, b, 20, 18, WATER, 2)
        R(186, 156, 24, 36, ACCENT, 3)
        P([(40, 120), (82, 86), (124, 120)], ACCENT)
        R(50, 118, 64, 74, PAPER, 3)
        R(60, 132, 18, 16, WATER, 2)
        R(88, 152, 16, 40, ACCENT, 2)
        P([(246, 108), (280, 82), (314, 108)], ACCENT)
        R(254, 106, 52, 86, PAPER, 3)
        R(264, 120, 14, 14, WATER, 2)
        R(284, 120, 14, 14, WATER, 2)
        R(272, 154, 16, 38, ACCENT, 2)
    _water(pg, x, y + 180 * s, 320 * s, 40 * s, "#1f5f73")


def _footer(pg: pdf.Page, v: dict, n: int) -> None:
    y = pg.h - 40
    pg.line(M, y, pg.w - M, y, LINE, 0.8)
    pg.text(M, y + 12, f"Waterline Collections · A service of {COMPANY}, Lagos", "F1", 7.5, DIM)
    site = v["site"].split("://", 1)[-1].rstrip("/")
    contact = f"{v['email']} · {v['phone']} · "
    w = pg.text(M, y + 22, contact, "F1", 7.5, DIM)
    sw = pg.text(M + w, y + 22, site, "F1", 7.5, ACCENT)
    pg.link(M + w, y + 15, sw, 9, v["site"])
    pg.text(pg.w - M, y + 12, f"Prepared for {v['org_name']} · {n} / {len(PAGES)}", "F1", 7.5, DIM, align="right")


def _heading(pg: pdf.Page, kicker: str, headline: str, lede: str, y: float = 58) -> float:
    pg.text(M, y, kicker.upper(), "F2", 8, WATER)
    y = pg.paragraph(M, y + 24, pg.w - 2 * M, headline, "F2", 19, 23, INK)
    return pg.paragraph(M, y + 2, pg.w - 2 * M - 60, lede, "F1", 11, 15.5, DIM) + 8


def _pill(pg: pdf.Page, x: float, y: float, text: str, fill: str, color: str, size: float = 8) -> float:
    w = pdf.width(text, "F2", size) + 16
    pg.round_rect(x, y, w, size + 9, (size + 9) / 2, fill=fill)
    pg.text(x + 8, y + size + 3, text, "F2", size, color)
    return w


def _tick(pg: pdf.Page, x: float, y: float) -> None:
    pg.circle(x + 5.5, y + 5.5, 5.5, fill=ACCENT_SOFT)
    pg.polygon([(x + 3, y + 5.8), (x + 4.9, y + 7.8), (x + 8.2, y + 3.6)], stroke=ACCENT, line_width=1.4, closed=False)


def render_pdf(db: Session, segment: str, org_name: str | None = None) -> bytes:
    c = content(segment)
    v = _values(db, segment, org_name or "")
    f = lambda s: _fill(s, v, False)  # noqa: E731
    fee, ex, rep = v["fee"], _example(c, v), _report(c, v)
    doc = pdf.Document(title(v["org_name"]), "Waterline Collections")
    W = pdf.A4[0] - 2 * M

    # 1. introduction
    pg = doc.page()
    band = 292
    pg.rect(0, 0, pg.w, band, fill=INK)
    pg.circle(pg.w - 40, 30, 120, fill="#0b2b2d")
    pg.circle(pg.w - 70, 60, 70, fill="#0d3634")
    _logo(pg, M, 36, 26)
    pg.text(M + 34, 54, "Waterline Collections", "F2", 12, PAPER)
    pg.text(M, 112, f(c["intro"]["kicker"]).upper(), "F2", 8, MINT)
    y = pg.paragraph(M, 140, 300, f(c["intro"]["headline"]), "F2", 23, 27, "#ffffff")
    label = f"Prepared for {v['org_name']}"
    lines = pdf.wrap(label, "F2", 9, 290)
    py = min(y + 4, band - 26 - 12 * (len(lines) - 1))
    pg.round_rect(M, py, min(300, max(pdf.width(x, "F2", 9) for x in lines) + 20), 10 + 12 * len(lines), 9, fill="#1b4b45")
    pg.paragraph(M + 10, py + 13, 290, label, "F2", 9, 12, MINT)
    _hero(pg, segment, 372, 110, 0.56)
    y = pg.paragraph(M, band + 34, W - 20, f(c["intro"]["lede"]), "F1", 11.5, 16.5, DIM) + 8
    cw, gap = (W - 14) / 2, 14
    points = c["intro"]["points"]
    for i in range(0, len(points), 2):
        pair = points[i:i + 2]
        h = max(16 + 14 + pg.height_of(cw - 28, f(p["text"]), "F1", 9.5, 13.3) for p in pair) + 10
        for j, p in enumerate(pair):
            x = M + j * (cw + gap)
            pg.round_rect(x, y, cw, h, 10, fill=ACCENT_SOFT)
            pg.text(x + 14, y + 22, f(p["title"]), "F2", 11, ACCENT)
            pg.paragraph(x + 14, y + 38, cw - 28, f(p["text"]), "F1", 9.5, 13.3, TEXT)
        y += h + gap
    cta = f(c["intro"]["cta"])
    h = pg.height_of(W - 32, cta, "F2", 10.5, 14) + 18
    pg.rect(M, y + 4, W, h, fill=WATER_SOFT)
    pg.rect(M, y + 4, 4, h, fill=WATER)
    pg.paragraph(M + 16, y + 21, W - 32, cta, "F2", 10.5, 14, INK)
    _footer(pg, v, 1)

    # 2. how it works
    pg = doc.page()
    y = _heading(pg, f(c["how"]["kicker"]), f(c["how"]["headline"]), f(c["how"]["lede"])) + 10
    steps = c["how"]["steps"]
    tops = []
    for i, s in enumerate(steps, start=1):
        tops.append(y)
        y = pg.paragraph(M + 46, y + 32, W - 46, f(s["text"]), "F1", 10.5, 15, DIM) + 16
    pg.line(M + 16, tops[0] + 16, M + 16, tops[-1] + 16, LINE, 2)
    for i, (s, top) in enumerate(zip(steps, tops), start=1):
        pg.circle(M + 16, top + 16, 16, fill=ACCENT)
        pg.text(M + 16, top + 20.5, str(i), "F2", 12, "#ffffff", align="center")
        pg.text(M + 46, top + 15, f(s["title"]), "F2", 12, INK)
    promises = [f(x) for x in c["how"]["promises"]]
    h = 44 + sum(pg.height_of(W - 54, x, "F1", 10.5, 14.5) + 4 for x in promises)
    pg.round_rect(M, y + 6, W, h, 14, fill=INK)
    pg.text(M + 22, y + 32, f(c["how"]["promises_title"]), "F2", 11.5, MINT)
    py = y + 52
    for x in promises:
        pg.circle(M + 26, py - 3.5, 2.2, fill=MINT)
        py = pg.paragraph(M + 36, py, W - 58, x, "F1", 10.5, 14.5, PAPER) + 4
    _footer(pg, v, 2)

    # 3. pricing
    pg = doc.page()
    y = _heading(pg, f(c["pricing"]["kicker"]), f(c["pricing"]["headline"]), f(c["pricing"]["lede"])) + 6
    fw = 180
    included = [f(x) for x in c["pricing"]["included"]]
    inc_h = 26 + sum(pg.height_of(W - fw - 46, x, "F1", 10.5, 14) + 5 for x in included)
    box_h = max(inc_h, 150 + 13 * len(fee["tiers"]))
    pg.round_rect(M, y, fw, box_h, 14, fill=ACCENT)
    big = 44 if pdf.width(fee["headline"], "F2", 44) <= fw - 36 else 30
    pg.text(M + 18, y + 26 + big * 0.8, fee["headline"], "F2", big, "#ffffff")
    ty = pg.paragraph(M + 18, y + 48 + big * 0.8, fw - 36, fee["caption"], "F1", 10, 13.5, "#ffffff")
    for t in fee["tiers"]:
        ty = pg.paragraph(M + 18, ty, fw - 36, "• " + t, "F1", 9.5, 13, "#ffffff")
    ix = M + fw + 22
    pg.text(ix, y + 14, f(c["pricing"]["included_title"]), "F2", 11.5, INK)
    iy = y + 36
    for x in included:
        _tick(pg, ix, iy - 9)
        iy = pg.paragraph(ix + 18, iy, W - fw - 46, x, "F1", 10.5, 14, TEXT) + 5
    y += box_h + 18
    pg.round_rect(M, y, W, 118, 14, stroke=LINE, line_width=1)
    pg.text(M + 18, y + 24, f(c["pricing"]["example_title"]), "F2", 11.5, INK)
    bw = W - 36
    kw = bw * (100 - ex["pct"]) / 100
    pg.round_rect(M + 18, y + 34, bw, 20, 6, fill=ACCENT)
    pg.round_rect(M + 18, y + 34, kw, 20, 6, fill=WATER)
    pg.rect(M + 18 + kw - 6, y + 34, 6, 20, fill=WATER)
    ry = y + 72
    keep_label = c["pricing"]["example_keep"]
    for label, amount, bold in ((f(c["pricing"]["example_recovered"]), ex["amount"], False),
                                (f"Waterline fee at {ex['pct']:g}%", ex["fee"], False),
                                (f"{keep_label} (already in its account)", ex["keep"], True)):
        font = "F2" if bold else "F1"
        if bold:
            pg.line(M + 18, ry - 10, M + W - 18, ry - 10, LINE, 0.8)
        pg.text(M + 18, ry, label, font, 10, TEXT)
        pg.text(M + W - 18, ry, money(amount, True), font, 10, TEXT, align="right")
        ry += 16
    y += 136
    faq = c["pricing"]["faq"]
    qw = (W - 2 * 12) / 3
    qh = max(30 + pg.height_of(qw - 24, f(q["q"]), "F2", 10.5, 13) + pg.height_of(qw - 24, f(q["a"]), "F1", 9.3, 12.8) for q in faq)
    for i, q in enumerate(faq):
        x = M + i * (qw + 12)
        pg.round_rect(x, y, qw, qh, 10, fill="#f6f7f6")
        qy = pg.paragraph(x + 12, y + 20, qw - 24, f(q["q"]), "F2", 10.5, 13, INK)
        pg.paragraph(x + 12, qy + 3, qw - 24, f(q["a"]), "F1", 9.3, 12.8, DIM)
    _footer(pg, v, 3)

    # 4. sample report
    pg = doc.page()
    pg.text(M, 58, f(c["report"]["kicker"]).upper(), "F2", 8, WATER)
    y = pg.paragraph(M, 82, W, f(c["report"]["headline"]), "F2", 19, 23, INK)
    _pill(pg, M, y - 6, "SAMPLE · ANONYMISED · ILLUSTRATIVE FIGURES", AMBER_SOFT, AMBER, 7.5)
    y = pg.paragraph(M, y + 30, W - 60, f(c["report"]["lede"]), "F1", 11, 15.5, DIM) + 6
    tw = (W - 3 * 10) / 4
    tiles = [("Owed on the list", rep["owed"], False), ("Recovered this month", rep["paid"], False),
             (f"Waterline fee ({fee['example_percent']:g}%)", rep["fee"], False), (keep_label, rep["keep"], True)]
    for i, (label, amount, accent) in enumerate(tiles):
        x = M + i * (tw + 10)
        if accent:
            pg.round_rect(x, y, tw, 54, 10, fill=ACCENT)
        else:
            pg.round_rect(x, y, tw, 54, 10, stroke=LINE, line_width=1)
        color = "#ffffff" if accent else None
        pg.text(x + 12, y + 20, label, "F1", 8.5, color or DIM)
        pg.text(x + 12, y + 41, money(amount, True), "F2", 13, color or INK)
    y += 78
    cols = [(M, 56, "left"), (M + 56, 160, "left"), (M + 216, 76, "right"), (M + 292, 74, "right"), (M + 380, W - 380, "left")]
    for (x, w, align), head in zip(cols, c["report"]["columns"]):
        pg.text(x + (w if align == "right" else 0), y, head.upper(), "F2", 7.5, DIM, align=align)
    pg.line(M, y + 7, M + W, y + 7, INK, 1.5)
    y += 24
    for r in c["report"]["rows"]:
        cells = [r[0], r[1], money(r[2], True), money(r[3], True)]
        for (x, w, align), cell in zip(cols, cells):
            lines = pdf.wrap(cell, "F1", 8.8, w - 6)
            pg.text(x + (w if align == "right" else 0), y, lines[0], "F1", 8.8, TEXT, align=align)
        cls = _status_class(r[4])
        fill, color = {"paid": ("#e7f5ec", "#18794a"), "plan": (WATER_SOFT, "#1c6584"),
                       "stop": ("#fdecea", "#b42318")}.get(cls, ("#f1f4f2", DIM))
        _pill(pg, cols[4][0], y - 10, r[4], fill, color, 7.5)
        pg.line(M, y + 9, M + W, y + 9, LINE, 0.7)
        y += 24
    pg.line(M, y - 13, M + W, y - 13, INK, 1.5)
    pg.text(M, y + 2, f"{rep['count']} balances · {rep['plans']} on a plan", "F2", 9, TEXT)
    pg.text(cols[2][0] + cols[2][1], y + 2, money(rep["owed"], True), "F2", 9, TEXT, align="right")
    pg.text(cols[3][0] + cols[3][1], y + 2, money(rep["paid"], True), "F2", 9, TEXT, align="right")
    pg.paragraph(M, y + 30, W, f(c["report"]["footnote"]), "F1", 9, 12.5, DIM)
    _footer(pg, v, 4)
    return doc.to_bytes()


def prospect_pdf(db: Session, p: Prospect) -> tuple[str, bytes]:
    if not available(p.segment):
        raise PackError("There's no document pack for this kind of organisation yet.")
    return filename(p.org_name), render_pdf(db, p.segment, p.org_name)


def sample_pdf(db: Session, segment: str) -> tuple[str, bytes]:
    """The pack with a placeholder name: the library download and the sample
    document WhatsApp asks for when the template is submitted."""
    return filename(SAMPLE_ORG[segment]), render_pdf(db, segment, None)


# ---------------------------------------------------------------- the unlisted link


def page_url(token: str) -> str:
    return emailer.site_url(f"/collections/info/{token}")


def pdf_url(token: str) -> str:
    from app.config import get_settings

    return get_settings().collections_api_base_url.rstrip("/") + f"/collections/public/info/{token}.pdf"


def ensure_link(db: Session, p: Prospect) -> str:
    """The prospect's personal link, made the first time it's needed."""
    if not available(p.segment):
        raise PackError("There's no document pack for this kind of organisation yet.")
    if not p.doc_token:
        p.doc_token = secrets.token_urlsafe(24)  # 32 characters
        db.flush()
    return page_url(p.doc_token)


def link_of(p: Prospect) -> str | None:
    return page_url(p.doc_token) if p.doc_token and available(p.segment) else None


def turn_off_link(db: Session, p: Prospect) -> None:
    p.doc_token = None
    db.flush()


def by_token(db: Session, token: str) -> Prospect | None:
    if not token or not TOKEN_RE.match(token):
        return None
    p = db.execute(select(Prospect).where(Prospect.doc_token == token)).scalar_one_or_none()
    return p if p is not None and available(p.segment) else None


def link_line(p: Prospect, url: str) -> str:
    return f"A short guide for {p.org_name} (how it works, pricing and a sample report): {url}"


def record_printed(db: Session, p: Prospect, ops_user_id: str, how: str) -> ProspectTouch:
    """Printing / saving or downloading the pack isn't a message, so it's kept
    as a "Document" entry that doesn't change status or messaging limits."""
    touch = ProspectTouch(prospect_id=p.id, channel="Document", template_key="pack",
                          subject=f"Document pack for {p.org_name}"[:300], body=f"[{how}] {', '.join(PAGES)}",
                          status="Logged", ops_user_id=ops_user_id)
    db.add(touch)
    db.flush()
    return touch
