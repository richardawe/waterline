"""The downloadable School Fee Tracker: the single-file offline copy and the
starter pack zip, both built from fee-tracker/ by
scripts/build_fee_tracker_offline.py and committed next to the tracker.

These check that the committed files match what the script builds from the
current sources (so a change to app.js or the CSS can't ship a stale copy),
that the copy can't make network calls or load anything from outside, that
the wording rules hold, that the Excel template goes through the tracker's
own importer cleanly, and that the website's download capture asks for an
email and nothing else.
"""

import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FT = ROOT / "fee-tracker"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")

_spec = importlib.util.spec_from_file_location("build_fee_tracker_offline", ROOT / "scripts" / "build_fee_tracker_offline.py")
build = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build)

HTML = (FT / build.HTML_NAME).read_text(encoding="utf-8")
PACK = build.zip_contents((FT / build.ZIP_NAME).read_bytes())
WORDING_BANNED = ("loan", "lend", "spv", "tranche", "securitis", "investor", "borrow", "credit score",
                  "withhold", "send him home", "send her home", "not be allowed")


def _scripts(html: str) -> list[str]:
    return re.findall(r"<script>(.*?)</script>", html, re.S)


def _xlsx_text(data: bytes) -> str:
    return "\n".join(v.decode("utf-8") for k, v in build.zip_contents(data).items() if k.endswith(".xml"))


# ---------------------------------------------------------------- in step with the sources


def test_offline_copy_matches_the_sources():
    assert HTML == build.build_offline_html(), "Run: python3 scripts/build_fee_tracker_offline.py"


def test_starter_pack_matches_the_sources():
    fresh = build.zip_contents(build.build_starter_pack())
    assert sorted(PACK) == sorted(fresh) == sorted([build.HTML_NAME, build.XLSX_NAME, build.GUIDE_NAME])
    assert PACK[build.HTML_NAME] == fresh[build.HTML_NAME] == HTML.encode("utf-8")
    assert PACK[build.GUIDE_NAME] == fresh[build.GUIDE_NAME]
    assert build.zip_contents(PACK[build.XLSX_NAME]) == build.zip_contents(fresh[build.XLSX_NAME])
    assert build.main(["--check"]) == 0


def test_offline_copy_carries_all_the_tracker_code():
    for src in build.SCRIPTS:
        assert f"/* {src} */" in HTML, src
    for href in build.STYLESHEETS:
        assert f"/* {href} */" in HTML, href
    assert "window.FeeLogic" in HTML and "window.FeeDB" in HTML
    assert 'id="panel-setup"' in HTML and 'id="dlg"' in HTML
    assert 60_000 < len(HTML.encode("utf-8")) < 200_000


# ---------------------------------------------------------------- offline, private, no tracking


def test_offline_copy_loads_nothing_from_outside():
    low = HTML.lower()
    assert not re.search(r"<script[^>]*\bsrc\s*=", low)
    assert not re.search(r"<(link|img|iframe|audio|video|source|embed|object)\b[^>]*\b(src|href)\s*=\s*\"(https?:)?//", low)
    assert not re.search(r'<link[^>]*rel="(stylesheet|manifest|preconnect|apple-touch-icon|preload|prefetch|dns-prefetch|canonical)"', low)
    assert not re.search(r"url\(\s*['\"]?(https?:)?//", low)
    assert re.search(r'<link rel="icon" href="data:image/svg\+xml,', HTML)
    for word in ("clarity", "googletagmanager", "google-analytics", "fonts.googleapis", "fonts.gstatic",
                 "hosted.js", "config.js", "manifest.webmanifest", "<!-- hosted-only", "ft-get-dlg"):
        assert word not in low, word


def test_offline_copy_blocks_every_network_request():
    csp = re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]+)">', HTML).group(1)
    rules = dict((p.strip().split(" ", 1) + [""])[:2] for p in csp.split(";"))
    assert rules["default-src"] == "'none'"
    assert rules["connect-src"] == "'none'"
    assert rules["script-src"] == "'unsafe-inline'"
    assert "http" not in csp
    code = "\n".join(_scripts(HTML))
    for forbidden in ("fetch(", "XMLHttpRequest", "sendBeacon", "WebSocket", "EventSource", "WATERLINE_API_BASE"):
        assert forbidden not in code, forbidden
    # the service worker is only registered over https or localhost, never from a local file
    assert "location.protocol === 'https:'" in code


def test_offline_copy_links_to_the_website_not_to_local_paths():
    assert not re.search(r'(href|src)="/(?!/)', HTML)
    assert 'href="#overview"' in HTML  # the logo stays inside the file
    assert "https://waterline.ng/collections/schools/" in HTML
    assert "This is the offline copy of the tracker" in HTML  # offline-only help text switched on


@needs_node
def test_offline_copy_scripts_are_valid_javascript(tmp_path):
    for i, code in enumerate(_scripts(HTML)):
        f = tmp_path / f"s{i}.js"
        f.write_text(code, encoding="utf-8")
        run = subprocess.run([NODE, "--check", str(f)], capture_output=True, text=True, timeout=60)
        assert run.returncode == 0, run.stderr


@needs_node
def test_slimmed_logic_still_works(tmp_path):
    code = next(c for c in _scripts(HTML) if "/* /fee-tracker/logic.js */" in c)
    f = tmp_path / "logic.js"
    f.write_text(code, encoding="utf-8")
    script = """
      const L = require(process.argv[1]);
      const st = { school: { termId: 't', dueDate: '2026-10-01' }, classes: [{ id: 'c', name: 'JSS 1', fee: 1000000 }],
                   levies: [], students: [{ id: 's', name: 'Ada', className: 'JSS 1', arrears: 50000 }],
                   payments: [{ id: 'p', studentId: 's', amount: 250000, date: '2026-09-01', termId: 't' }] };
      process.stdout.write(JSON.stringify(L.computeAll(st, '2026-12-12').rows.s));
    """
    run = subprocess.run([NODE, "-e", script, str(f)], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    row = json.loads(run.stdout)
    assert row["expected"] == 1050000 and row["balance"] == 800000 and row["overdue"] is True


def test_wording_and_contact_number():
    texts = {build.HTML_NAME: HTML, build.GUIDE_NAME: PACK[build.GUIDE_NAME].decode("utf-8"),
             build.XLSX_NAME: _xlsx_text(PACK[build.XLSX_NAME])}
    for name, text in texts.items():
        low = text.lower()
        for word in WORDING_BANNED:
            assert word not in low, (name, word)
    current = re.search(r"https://wa\.me/(\d+)", (ROOT / "collections" / "recovery-cost" / "index.html").read_text(encoding="utf-8")).group(1)
    assert current == "2349113104482"
    for name in (build.HTML_NAME, build.GUIDE_NAME):
        assert set(re.findall(r"wa\.me/(\d{10,})", texts[name])) == {current}, name
    assert "+234 911 310 4482" in texts[build.GUIDE_NAME]


# ---------------------------------------------------------------- the starter pack


def test_quick_start_guide_is_self_contained_and_covers_the_basics():
    guide = PACK[build.GUIDE_NAME].decode("utf-8")
    low = guide.lower()
    assert "<script" not in low and "<link" not in low and "<img" not in low
    for heading in ("Open the tracker without internet", "Import your students", "Record payments",
                    "Print receipts and exam clearance passes", "Back up every week", "Waterline Collections"):
        assert heading in guide, heading
    assert "@page" in guide and "@media print" in guide


def test_template_has_the_importer_columns():
    logic = (FT / "logic.js").read_text(encoding="utf-8")
    js_headers = re.search(r"var TEMPLATE_HEADERS = \[(.*?)\];", logic, re.S).group(1)
    assert re.findall(r"'([^']+)'", js_headers) == build.TEMPLATE_HEADERS


def test_template_opens_in_a_spreadsheet_library():
    openpyxl = pytest.importorskip("openpyxl")
    import io

    wb = openpyxl.load_workbook(io.BytesIO(PACK[build.XLSX_NAME]))
    assert wb.sheetnames[0] == "Students"
    rows = list(wb["Students"].iter_rows(values_only=True))
    assert list(rows[0][:10]) == build.TEMPLATE_HEADERS
    assert len(rows) == 3  # header + two examples
    assert all("EXAMPLE ROW" in r[10] for r in rows[1:])


@needs_node
def test_template_goes_through_the_trackers_importer(tmp_path):
    xlsx = tmp_path / build.XLSX_NAME
    xlsx.write_bytes(PACK[build.XLSX_NAME])
    script = """
      const L = require(process.argv[1]);
      const buf = require('fs').readFileSync(process.argv[2]);
      L.readXlsx(buf.buffer.slice(buf.byteOffset, buf.byteOffset + buf.length)).then(rows => {
        const r = L.importRows(rows, { classes: L.defaultClasses(), students: [], today: '2026-12-12' });
        process.stdout.write(JSON.stringify({ header: rows[0], total: r.total, errors: r.errors, warnings: r.warnings,
          newClasses: r.newClasses, payments: r.payments.map(p => p.amount),
          students: r.students.map(s => [s.name, s.className, s.parentPhone, s.arrears, s.discount, s.familyCode]) }));
      }, e => { console.error(e); process.exit(1); });
    """
    run = subprocess.run([NODE, "-e", script, str(FT / "logic.js"), str(xlsx)], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    out = json.loads(run.stdout)
    assert out["header"][:10] == build.TEMPLATE_HEADERS
    assert out["total"] == 2 and out["errors"] == [] and out["warnings"] == [] and out["newClasses"] == []
    assert out["students"] == [
        ["Ada Okafor", "Primary 3", "2348031234567", 2500000, 0, "OKAFOR"],
        ["Musa Bello", "SSS 1", "2348051234567", 0, 1000000, ""],
    ]
    assert out["payments"] == [5000000]


def test_starter_pack_is_served_by_the_site():
    htaccess = (ROOT / "deploy" / ".htaccess.preview.template").read_text(encoding="utf-8")
    deny = htaccess.index('<FilesMatch "\\.(csv|xlsx|json|zip|docx)$">')
    allow = htaccess.index(f'<Files "{build.ZIP_NAME}">\n  Require all granted\n</Files>')
    assert allow > deny  # a later section overrides the earlier deny
    blocked = re.search(r'<FilesMatch "\\\.\(([^)]+)\)\$">', htaccess).group(1).split("|")
    assert "html" not in blocked


# ---------------------------------------------------------------- the website's download buttons + capture


def test_website_offers_both_downloads_with_email_only_capture():
    page = (FT / "index.html").read_text(encoding="utf-8")
    app = (FT / "app.js").read_text(encoding="utf-8")
    assert 'download="Waterline-School-Fee-Tracker.html" data-get="html">Download offline copy</a>' in page
    assert 'data-get="zip">Download starter pack (.zip)</a>' in page
    assert "Download offline copy" in app and "Download starter pack (.zip)" in app  # Setup & backup tab
    assert '<button class="btn sm ghost" id="ft-install" type="button" hidden>Install app</button>' in page
    form = re.search(r'<form id="ft-get-form" novalidate>(.*?)</form>', page, re.S).group(1)
    assert re.findall(r"<(input|select|textarea)\b[^>]*>", form) == ["input"]
    assert 'type="email" id="ft-get-email" name="email" required' in form
    assert ("We only use this to share free tracker updates. Your students' fee records stay on your "
            "computer and are never sent to Waterline.") in form
    for word in ("school name", "contact name", "phone", "tel"):
        assert f'name="{word}"' not in form.lower() and f'type="{word}"' not in form.lower()
    hosted = (FT / "hosted.js").read_text(encoding="utf-8")
    assert "waterline-fee-tracker-download-registered" in hosted  # repeat downloads don't ask again
