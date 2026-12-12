#!/usr/bin/env python3
"""Build the downloadable, offline School Fee Tracker from fee-tracker/.

Writes two files next to the tracker, which the website offers as downloads:

  fee-tracker/Waterline-School-Fee-Tracker.html
      The whole tracker (page, styles, scripts, icon) in one self-contained
      file. Double-click it and it runs from the computer (file://) in Chrome,
      Edge, Firefox or Safari, with no internet. It has no external scripts,
      styles or fonts, no analytics, and a Content-Security-Policy that blocks
      every network request, so once downloaded it never contacts anyone.
      Website-only parts of index.html (install button, download capture,
      manifest, web fonts, fee-tracker/hosted.js, assets/config.js) sit between
      <!-- hosted-only --> markers and are left out; text between
      <!-- offline-only ... offline-only --> is switched on.

  fee-tracker/Waterline-School-Fee-Tracker-Starter-Pack.zip
      The same HTML file, an Excel import template with the tracker's exact
      importer columns and two labelled example rows, and a one-page printable
      quick-start guide.

Run it after changing anything in fee-tracker/ (or assets/tokens.css,
collections/assets/cl.css), and commit the results:

    python3 scripts/build_fee_tracker_offline.py           # rebuild
    python3 scripts/build_fee_tracker_offline.py --check   # exit 1 if out of date

backend/tests/test_fee_tracker_offline.py fails when the committed files no
longer match what this script builds. Standard library only.
"""

from __future__ import annotations

import argparse
import io
import re
import sys
import zipfile
from pathlib import Path
from urllib.parse import quote
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
FT = ROOT / "fee-tracker"
HTML_NAME = "Waterline-School-Fee-Tracker.html"
ZIP_NAME = "Waterline-School-Fee-Tracker-Starter-Pack.zip"
XLSX_NAME = "Waterline-Fee-Tracker-Import-Template.xlsx"
GUIDE_NAME = "Quick-Start-Guide.html"
SITE = "https://waterline.ng"
WHATSAPP_DISPLAY = "+234 911 310 4482"
WHATSAPP_LINK = "https://wa.me/2349113104482"
# Fixed timestamp for every zip entry, so a rebuild of unchanged sources gives the same files.
ZIP_DATE = (2026, 12, 1, 0, 0, 0)

STYLESHEETS = ["/assets/tokens.css", "/collections/assets/cl.css", "/fee-tracker/fee-tracker.css"]
SCRIPTS = ["/fee-tracker/logic.js", "/fee-tracker/db.js", "/fee-tracker/app.js"]
# Nothing may load from anywhere: inline scripts and styles, data: images only, no connections.
CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; "
       "font-src data:; connect-src 'none'; media-src 'none'; object-src 'none'; frame-src 'none'; "
       "worker-src 'none'; manifest-src 'none'; base-uri 'none'")

# The importer's template columns: must match TEMPLATE_HEADERS in fee-tracker/logic.js (a test checks).
TEMPLATE_HEADERS = ["Student name", "Admission no", "Class", "Parent name", "Parent phone", "Parent email",
                    "Family code", "Arrears brought forward", "Discount", "Amount paid this term"]
NOTE_HEADER = "Notes (not imported)"
EXAMPLE_NOTE = "EXAMPLE ROW: type over it with a real student, or delete it"
EXAMPLE_ROWS = [
    ["Ada Okafor", "BFS/2024/001", "Primary 3", "Mrs Chioma Okafor", "0803 123 4567", "chioma.okafor@example.com",
     "OKAFOR", 25000, None, 50000],
    ["Musa Bello", "BFS/2023/101", "SSS 1", "Alhaji Bello", "0805 123 4567", None, None, None, 10000, None],
]


def _read(rel: str) -> str:
    return (ROOT / rel.lstrip("/")).read_text(encoding="utf-8")


# ---------------------------------------------------------------- light minifying (whole lines only)


def _slim_css(css: str) -> str:
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return "\n".join(line.strip() for line in css.splitlines() if line.strip())


def _slim_js(js: str) -> str:
    """Drop comment-only lines, comment blocks that start a line, indentation and blank
    lines. Never touches anything inside a line, so code, strings and regexes are safe."""
    out, in_block = [], False
    for line in js.splitlines():
        t = line.strip()
        if in_block:
            if "*/" in t:
                in_block = False
                rest = t.split("*/", 1)[1].strip()
                if rest:
                    out.append(rest)
            continue
        if t.startswith("/*"):
            if "*/" not in t:
                in_block = True
                continue
            rest = t.split("*/", 1)[1].strip()
            if rest:
                out.append(rest)
            continue
        if not t or t.startswith("//"):
            continue
        out.append(t)
    return "\n".join(out)


# ---------------------------------------------------------------- the single HTML file


def build_offline_html() -> str:
    html = _read("/fee-tracker/index.html")
    html, n = re.subn(r"[ \t]*<!-- hosted-only -->.*?<!-- /hosted-only -->[ \t]*\n?", "", html, flags=re.S)
    assert n >= 3, "hosted-only markers missing from fee-tracker/index.html"
    html = re.sub(r"<!-- offline-only\n(.*?)\n\s*offline-only -->", r"\1", html, flags=re.S)

    icon = _read("/fee-tracker/icon.svg").strip()
    icon_uri = "data:image/svg+xml," + quote(icon, safe=" =:/#,.-'\"()")
    html = _swap(html, '<link rel="icon" href="/fee-tracker/icon.svg" type="image/svg+xml">',
                 f'<link rel="icon" href="{icon_uri}" type="image/svg+xml">')
    html = _swap(html, '<link rel="canonical" href="https://waterline.ng/fee-tracker/">\n', "")
    for href in STYLESHEETS:
        html = _swap(html, f'<link rel="stylesheet" href="{href}">',
                     f"<style>/* {href} */\n{_slim_css(_read(href))}\n</style>")
    for src in SCRIPTS:
        code = _slim_js(_read(src)).replace("</script", "<\\/script").replace("<!--", "<\\!--")
        html = _swap(html, f'<script src="{src}"></script>', f"<script>/* {src} */\n{code}\n</script>")

    # Links to the website still work when the bursar is online (they are plain links, never fetched).
    html = html.replace('href="/fee-tracker/"', 'href="#overview"')
    html = re.sub(r'href="/(?!/)', f'href="{SITE}/', html)
    head = ('<meta charset="utf-8">\n'
            "<!-- Waterline School Fee Tracker: offline copy. Built from fee-tracker/ by "
            "scripts/build_fee_tracker_offline.py; do not edit by hand. Your records stay in this "
            "browser on this computer, and this file makes no network requests. -->\n"
            f'<meta http-equiv="Content-Security-Policy" content="{CSP}">')
    html = _swap(html, '<meta charset="utf-8">', head)
    _check_offline(html)
    return html


def _swap(text: str, old: str, new: str) -> str:
    assert text.count(old) == 1, f"expected exactly one {old!r} in fee-tracker/index.html"
    return text.replace(old, new)


def _check_offline(html: str) -> None:
    low = html.lower()
    assert not re.search(r"<script[^>]*\bsrc=", low), "external script left in the offline copy"
    assert not re.search(r"<link[^>]*rel=\"(stylesheet|manifest|preconnect|apple-touch-icon)\"", low), "external link left"
    for word in ("clarity", "fonts.googleapis", "fonts.gstatic", "hosted.js", "config.js"):
        assert word not in low, f"{word} left in the offline copy"


# ---------------------------------------------------------------- the Excel template


def _col(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _cell(ref: str, value, style: int) -> str:
    if value is None or value == "":
        return f'<c r="{ref}" s="{style}"/>' if style else ""
    if isinstance(value, (int, float)):
        return f'<c r="{ref}" s="{style}"><v>{value}</v></c>'
    return f'<c r="{ref}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{escape(str(value))}</t></is></c>'


def _sheet(rows: list[tuple[list, list[int]]], widths: list[float], freeze_header: bool) -> str:
    cols = "".join(f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>' for i, w in enumerate(widths))
    pane = ('<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" '
            'state="frozen"/></sheetView></sheetViews>' if freeze_header else
            '<sheetViews><sheetView workbookViewId="0"/></sheetViews>')
    body = []
    for r, (values, styles) in enumerate(rows, start=1):
        cells = "".join(_cell(f"{_col(c)}{r}", v, styles[c]) for c, v in enumerate(values))
        body.append(f'<row r="{r}">{cells}</row>')
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f"{pane}<sheetFormatPr defaultRowHeight=\"15\"/><cols>{cols}</cols><sheetData>{''.join(body)}</sheetData>"
            "</worksheet>")


STYLES_XML = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">
<numFmts count="1"><numFmt numFmtId="164" formatCode="#,##0"/></numFmts>
<fonts count="3"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="14"/><name val="Calibri"/></font></fonts>
<fills count="4"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFDCEFE8"/><bgColor indexed="64"/></patternFill></fill>
<fill><patternFill patternType="solid"><fgColor rgb="FFFFF2C2"/><bgColor indexed="64"/></patternFill></fill></fills>
<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="7">
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>
<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"><alignment wrapText="1" vertical="center"/></xf>
<xf numFmtId="49" fontId="0" fillId="3" borderId="0" xfId="0" applyFill="1" applyNumberFormat="1"/>
<xf numFmtId="164" fontId="0" fillId="3" borderId="0" xfId="0" applyFill="1" applyNumberFormat="1"/>
<xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1"/>
<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment wrapText="1" vertical="top"/></xf>
<xf numFmtId="0" fontId="1" fillId="3" borderId="0" xfId="0" applyFont="1" applyFill="1"/>
</cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>"""

HOW_TO = [
    "How to fill in the student list",
    "1. Use the Students sheet: one row per student. Keep the headings in row 1 as they are.",
    "2. Student name and Class are needed. Everything else is optional, but a parent phone lets you send WhatsApp reminders.",
    "3. Class: use the same names as your fee schedule, e.g. Primary 3 or JSS 1. New class names are added for you with a fee of 0.",
    "4. Parent phone: a Nigerian mobile number, e.g. 0803 123 4567. Brothers and sisters with the same parent phone or Family code are linked for the sibling discount.",
    "5. Money columns are in naira, numbers only (no ₦ sign needed): Arrears brought forward is what is still owed from past terms; "
    "Discount is a fixed amount off this term's fees; Amount paid this term is anything already paid before you started using the tracker.",
    "6. The two yellow rows are examples. Type over them with real students, or delete them, before you import.",
    "7. Save the file, then in the fee tracker choose Import students (Excel or CSV) and pick this file. You see a preview before anything is added.",
    "The Notes column is not imported. Your list stays on your computer: the tracker never sends it anywhere.",
]


def build_template_xlsx() -> bytes:
    header = TEMPLATE_HEADERS + [NOTE_HEADER]
    rows = [(header, [1] * len(header))]
    for ex in EXAMPLE_ROWS:
        values = list(ex) + [EXAMPLE_NOTE]
        styles = [3 if isinstance(v, (int, float)) else 2 for v in ex] + [6]
        rows.append((values, styles))
    students = _sheet(rows, [22, 15, 12, 22, 16, 28, 13, 14, 11, 14, 52], freeze_header=True)
    how = _sheet([([line], [4 if i == 0 else 5]) for i, line in enumerate(HOW_TO)], [110], freeze_header=False)

    files = {
        "[Content_Types].xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
            '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
            '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>'
            "</Types>"),
        "_rels/.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
            '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>'
            "</Relationships>"),
        "docProps/core.xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
            'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            "<dc:title>Fee tracker import template</dc:title><dc:creator>Waterline</dc:creator>"
            '<dcterms:created xsi:type="dcterms:W3CDTF">2026-12-01T00:00:00Z</dcterms:created>'
            "</cp:coreProperties>"),
        "docProps/app.xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
            "<Application>Waterline School Fee Tracker</Application></Properties>"),
        "xl/workbook.xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<bookViews><workbookView activeTab="0"/></bookViews>'
            '<sheets><sheet name="Students" sheetId="1" r:id="rId1"/><sheet name="How to fill it in" sheetId="2" r:id="rId2"/></sheets>'
            "</workbook>"),
        "xl/_rels/workbook.xml.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/>'
            '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
            "</Relationships>"),
        "xl/styles.xml": STYLES_XML,
        "xl/worksheets/sheet1.xml": students,
        "xl/worksheets/sheet2.xml": how,
    }
    return _zip({name: text.encode("utf-8") for name, text in files.items()})


# ---------------------------------------------------------------- the quick-start guide


GUIDE = """<!doctype html>
<html lang="en-GB">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src data:">
<title>Quick-start guide: Waterline School Fee Tracker</title>
<style>
@page{size:A4;margin:14mm}
*{box-sizing:border-box}
body{margin:0;font:15px/1.5 -apple-system,"Segoe UI",Roboto,Arial,sans-serif;color:#17231f;background:#f6f7f6}
.page{max-width:780px;margin:0 auto;padding:28px 24px;background:#fff}
h1{font-size:1.6rem;margin:0 0 4px;color:#0f5f4d}
.lede{color:#4a5a55;margin:0 0 16px}
h2{font-size:1.02rem;margin:16px 0 4px;color:#0f5f4d}
h2 span{display:inline-block;width:1.6em;height:1.6em;line-height:1.6em;text-align:center;border-radius:50%;background:#0f5f4d;color:#fff;font-size:.85rem;margin-right:6px}
p,li{margin:0 0 6px}
ul{margin:0 0 6px;padding-left:20px}
.box{border:1px solid #cfe3dc;background:#f1f8f5;border-radius:10px;padding:10px 14px;margin:14px 0}
.foot{margin-top:18px;padding-top:10px;border-top:1px solid #dde5e2;font-size:.85rem;color:#4a5a55}
a{color:#0f5f4d}
@media print{body{background:#fff;font-size:12.5px}.page{padding:0;max-width:none}h2{margin-top:10px}.box{margin:10px 0}}
</style>
</head>
<body>
<div class="page">
<h1>School Fee Tracker: quick-start guide</h1>
<p class="lede">Free from Waterline. For bursars and school owners. Print this page and keep it by the computer.</p>

<div class="box"><b>In this pack:</b> the tracker (<b>Waterline-School-Fee-Tracker.html</b>), an Excel template for your
student list (<b>Waterline-Fee-Tracker-Import-Template.xlsx</b>) and this guide. Your fee records stay on your computer.
The tracker does not send them to Waterline or anyone else.</div>

<h2><span>1</span>Open the tracker without internet</h2>
<ul>
<li>Unzip the pack: right-click it and choose <b>Extract All</b> (Windows) or double-click it (Mac).</li>
<li>Move <b>Waterline-School-Fee-Tracker.html</b> to your Documents folder and leave it there.</li>
<li>Double-click the file. It opens in your browser (Chrome, Edge, Firefox or Safari) and works with no internet or data.</li>
<li>Always open it with the same browser. Your records are kept by that browser on this computer.</li>
</ul>

<h2><span>2</span>Set up your school</h2>
<p>Open <b>Setup &amp; backup</b>. Add your school name, bank account, this term's name and the date fees are due.
Then enter the tuition for each class and any levies (PTA, books, bus and so on). Press <b>Save</b> after each part.</p>

<h2><span>3</span>Import your students</h2>
<ul>
<li>Open the Excel template. Put one student on each row. <b>Student name</b> and <b>Class</b> are needed; add the parent's phone for WhatsApp reminders and any arrears from past terms.</li>
<li>The two yellow rows are examples: type over them or delete them.</li>
<li>Save the file. In the tracker choose <b>Import students (Excel or CSV)</b>, pick the file, check the preview and press <b>Import</b>.</li>
</ul>

<h2><span>4</span>Record payments</h2>
<p>Press <b>Record payment</b>, choose the student, the amount and how it was paid (cash, bank transfer or POS).
Part-payments are fine: record each one as it comes in. Balances update straight away.</p>

<h2><span>5</span>Print receipts and exam clearance passes</h2>
<p>After a payment, press <b>Receipt</b> to print it or save it as a PDF. For a student who has paid in full,
open their record and press <b>Clearance pass</b>. Each pass has a code the bursary can check.</p>

<h2><span>6</span>Back up every week</h2>
<ul>
<li>In <b>Setup &amp; backup</b>, press <b>Download backup</b> and keep the file on a flash drive or in your email.</li>
<li>In Chrome or Edge you can also press <b>Save records to a file on this computer</b>: the tracker then keeps that file up to date while it is open.</li>
<li>If the computer is lost, or you move to another one, press <b>Restore from a backup</b> and choose your latest backup file.</li>
</ul>

<h2><span>7</span>Optional: help with long-overdue fees</h2>
<p>The <b>Defaulters</b> tab lists everyone overdue and sends polite WhatsApp reminders with your bank details.
If some parents still do not pay, you can tick them and press <b>Hand over to Waterline Collections</b>.
This downloads a file to upload at <a href="https://waterline.ng/collections/schools/">waterline.ng/collections/schools</a>.
Waterline then sends polite reminders in your school's name, and parents pay straight into your account.
There is nothing to pay upfront: the fee is 20% of what is recovered, and only when it is collected. It is entirely optional.</p>

<div class="foot">Questions? WhatsApp Waterline on <a href="__WHATSAPP_LINK__">__WHATSAPP_DISPLAY__</a> or visit
<a href="https://waterline.ng/fee-tracker/">waterline.ng/fee-tracker</a>. Waterline is a service of
3D7 Technologies Limited (RC 6979200), Lagos, Nigeria.</div>
</div>
</body>
</html>
"""


def build_quick_start() -> str:
    return GUIDE.replace("__WHATSAPP_LINK__", WHATSAPP_LINK).replace("__WHATSAPP_DISPLAY__", WHATSAPP_DISPLAY)


# ---------------------------------------------------------------- the zip


def _zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            info = zipfile.ZipInfo(name, date_time=ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            info.create_system = 3
            z.writestr(info, data, compresslevel=9)
    return buf.getvalue()


def build_starter_pack(html: str | None = None) -> bytes:
    return _zip({
        HTML_NAME: (html if html is not None else build_offline_html()).encode("utf-8"),
        XLSX_NAME: build_template_xlsx(),
        GUIDE_NAME: build_quick_start().encode("utf-8"),
    })


def zip_contents(data: bytes) -> dict[str, bytes]:
    """Uncompressed contents by name: compare packs by this, not by their bytes
    (zlib versions can compress the same input differently)."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return {n: z.read(n) for n in z.namelist()}


def _same_zip(a: bytes, b: bytes) -> bool:
    za, zb = zip_contents(a), zip_contents(b)
    if za.keys() != zb.keys():
        return False
    for name in za:
        if name.endswith(".xlsx"):
            if not _same_zip(za[name], zb[name]):
                return False
        elif za[name] != zb[name]:
            return False
    return True


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--check", action="store_true", help="only check the committed files are up to date")
    args = ap.parse_args(argv)
    html = build_offline_html()
    pack = build_starter_pack(html)
    html_path, zip_path = FT / HTML_NAME, FT / ZIP_NAME
    if args.check:
        stale = []
        if not html_path.is_file() or html_path.read_text(encoding="utf-8") != html:
            stale.append(html_path.name)
        if not zip_path.is_file() or not _same_zip(zip_path.read_bytes(), pack):
            stale.append(zip_path.name)
        if stale:
            print("Out of date: " + ", ".join(stale) + ". Run: python3 scripts/build_fee_tracker_offline.py", file=sys.stderr)
            return 1
        print("Offline fee tracker files are up to date.")
        return 0
    html_path.write_text(html, encoding="utf-8", newline="\n")
    if not zip_path.is_file() or not _same_zip(zip_path.read_bytes(), pack):
        zip_path.write_bytes(pack)  # leave an equivalent zip alone, so git sees no change
    print(f"Wrote {html_path.relative_to(ROOT)} ({len(html.encode()) / 1024:.0f} KB) and "
          f"{zip_path.relative_to(ROOT)} ({len(pack) / 1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
