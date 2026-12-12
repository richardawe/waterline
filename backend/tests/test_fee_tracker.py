"""Checks for the free School Fee Tracker (/fee-tracker/), a static offline page.

The tracker's logic lives in fee-tracker/logic.js and is tested with Node's
built-in test runner (backend/tests/js/fee_tracker_logic.test.mjs); the first
test here runs that suite so CI covers it. The rest guard what can drift in
hand-written static files: the PWA wiring, the privacy promise (no network
calls, no analytics), the wording rules, and the handoff file staying
uploadable in Waterline Collections.
"""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from app.collections.segments import SEGMENTS
from app.collections.upload import read_for, validate_new_row

ROOT = Path(__file__).resolve().parents[2]
FT = ROOT / "fee-tracker"
JS_TESTS = Path(__file__).resolve().parent / "js"
NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")


def _read(name: str) -> str:
    return (FT / name).read_text(encoding="utf-8")


def _all_text() -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted(FT.iterdir()) if p.suffix in {".html", ".js", ".css", ".webmanifest", ".svg"})


@needs_node
def test_fee_tracker_logic_suite_passes():
    files = sorted(str(p) for p in JS_TESTS.glob("*.test.mjs"))
    assert files
    # TAP output, so the "# pass N" summary line is the same on a terminal and in CI
    # (without a TTY, newer Node versions default to the spec reporter: "ℹ pass N").
    run = subprocess.run([NODE, "--test", "--test-reporter=tap", *files], capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stdout[-4000:] + run.stderr[-2000:]
    passed = re.search(r"^# pass (\d+)", run.stdout, re.M)
    assert passed and int(passed.group(1)) >= 20


@needs_node
def test_handoff_file_passes_the_collections_school_upload_checks(tmp_path):
    script = """
      const L = require(process.argv[1]);
      const st = {
        school: { name: 'Test School', termId: 't', termLabel: 'First Term 2026/2027', dueDate: '2026-10-15', siblingDiscountPercent: 10 },
        classes: [{ id: 'c', name: 'Primary 1', fee: 10000000 }, { id: 'd', name: 'JSS 1', fee: 15000050 }],
        levies: [{ id: 'l', name: 'PTA', amount: 500000, group: 'all' }],
        students: [
          { id: 'a', name: 'Ada Mary Okafor', admissionNo: 'BFS/001', className: 'Primary 1', parentName: 'Chioma Okafor', parentPhone: '08031234567', parentEmail: 'chioma@example.com', arrears: 2500000 },
          { id: 'b', name: 'Tunde Okafor', className: 'JSS 1', parentName: 'Chioma Okafor', parentPhone: '2348031234567', parentEmail: 'not an email' },
          { id: 'c', name: 'Musa', className: 'JSS 1', parentName: 'Alhaji Bello', parentPhone: '8051234567' },
        ],
        payments: [{ id: 'p', studentId: 'c', amount: 100000, date: '2026-09-01', termId: 't' }],
      };
      const c = L.computeAll(st, '2026-12-12');
      process.stdout.write(L.toCSV(L.handoffRows(st, c, ['a', 'b', 'c']).rows));
    """
    run = subprocess.run([NODE, "-e", script, str(FT / "logic.js")], capture_output=True, timeout=60)
    assert run.returncode == 0, run.stderr.decode()
    seg = SEGMENTS["school"]
    rows = read_for(seg, "new", "handoff.csv", run.stdout)
    assert len(rows) == 3
    for row in rows:
        clean, errors = validate_new_row(row, seg)
        assert not errors, (row, errors)
        assert clean["phone"].startswith("+234")
    assert rows[0]["dependant_first_name"] == "Ada"
    assert rows[1]["email"] == ""  # a bad email is left out rather than failing the row


def test_page_is_wired_as_an_offline_pwa():
    html = _read("index.html")
    assert '<link rel="canonical" href="https://waterline.ng/fee-tracker/">' in html
    assert '<link rel="manifest" href="/fee-tracker/manifest.webmanifest">' in html
    for src in ("/fee-tracker/logic.js", "/fee-tracker/db.js", "/fee-tracker/app.js"):
        assert f'<script src="{src}"></script>' in html
    assert "register('/fee-tracker/sw.js', { scope: '/fee-tracker/' })" in _read("app.js")
    json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S).group(1))

    manifest = json.loads(_read("manifest.webmanifest"))
    assert manifest["start_url"] == manifest["scope"] == manifest["id"] == "/fee-tracker/"
    assert manifest["display"] == "standalone"
    sizes = {i["sizes"] for i in manifest["icons"]}
    assert {"192x192", "512x512"} <= sizes
    for icon in manifest["icons"]:
        assert (ROOT / icon["src"].lstrip("/")).is_file(), icon["src"]

    shell = re.findall(r"^\s+'(/[^']+)',?$", _read("sw.js"), re.M)
    assert "/fee-tracker/" in shell and "/fee-tracker/app.js" in shell
    for path in shell:
        target = ROOT / path.lstrip("/")
        assert (target / "index.html" if path.endswith("/") else target).is_file(), path
    # every file the page loads from this site is in the offline cache
    for path in re.findall(r'(?:href|src)="(/(?:fee-tracker|assets|collections/assets)/[^"?#]+\.(?:js|css|svg|png|webmanifest))"', html):
        assert path in shell, path


def test_manifest_is_not_blocked_by_the_site_htaccess():
    htaccess = (ROOT / "deploy" / ".htaccess.preview.template").read_text(encoding="utf-8")
    blocked = re.search(r'<FilesMatch "\\\.\(([^)]+)\)\$">\s*Require all denied', htaccess).group(1).split("|")
    # named exceptions, after the rule they override (the starter pack .zip is a public download)
    allowed = set(re.findall(r'<Files "([^"]+)">\s*Require all granted', htaccess[htaccess.index("Require all denied\n</FilesMatch>"):]))
    for p in FT.iterdir():
        assert p.suffix.lstrip(".") not in blocked or p.name in allowed, p.name


def test_records_never_leave_the_browser():
    code = "\n".join(_read(n) for n in ("app.js", "logic.js", "db.js"))
    for forbidden in ("fetch(", "XMLHttpRequest", "sendBeacon", "WebSocket", "WATERLINE_API_BASE", "EventSource", "import("):
        assert forbidden not in code, forbidden
    # localStorage only as db.js's fallback store when a browser blocks IndexedDB (it stays on this computer)
    assert "localStorage" not in _read("app.js") + _read("logic.js")
    html = _read("index.html")
    assert "clarity" not in html.lower()  # no session recording on a page full of pupils' names
    # waterline.ng only in plain links (the offline copy's links to the website), never requested
    hosts = set(re.findall(r"https://([a-z0-9.-]+)", code))
    assert hosts <= {"wa.me", "waterline.ng"}, hosts


def test_website_extras_send_only_the_download_email():
    """hosted.js (website only, left out of the offline copy) makes the page's one network call:
    the email and file name for the download capture. It never reads the records."""
    js = _read("hosted.js")
    assert js.count("fetch(") == 1 and "/collections/public/fee-tracker/downloads" in js
    assert "JSON.stringify({ email: value, file: kind })" in js
    for forbidden in ("FeeDB", "FeeLogic", "indexedDB", "XMLHttpRequest", "sendBeacon", "WebSocket"):
        assert forbidden not in js, forbidden
    assert "if (location.protocol === 'file:') return;" in js
    html = _read("index.html")
    for tag in ('<script src="/assets/config.js"></script>', '<script src="/fee-tracker/hosted.js"></script>'):
        block = html[html.rindex("<!-- hosted-only -->", 0, html.index(tag)):]
        assert block.index(tag) < block.index("<!-- /hosted-only -->"), tag


def test_wording_stays_on_school_fees():
    text = _all_text().lower()
    for word in ("loan", "lend", "spv", "tranche", "securitis", "investor", "borrow", "credit score"):
        assert word not in text, word
    for phrase in ("withhold", "send him home", "send her home", "not be allowed"):
        assert phrase not in text, phrase


def test_contact_number_matches_the_collections_pages():
    current = re.search(r"https://wa\.me/(\d+)", (ROOT / "collections" / "recovery-cost" / "index.html").read_text(encoding="utf-8")).group(1)
    for name in ("index.html", "app.js"):
        numbers = set(re.findall(r"wa\.me/(\d{10,})", _read(name))) | set(re.findall(r"WATERLINE_WA = '(\d+)'", _read(name)))
        assert numbers == {current}, (name, numbers)
