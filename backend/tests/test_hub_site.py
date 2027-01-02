"""Investment hub (phase 1 preview): the static pages, the release switch and
the move of the former homepage to /lenders/. No database needed."""

import json
import re
from html.parser import HTMLParser
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
HUB = ROOT / "hub"
HUB_PAGES = sorted(HUB.rglob("*.html"))
PUBLIC_PAGES = [p for p in HUB_PAGES if "admin" not in p.parts]
OFFER_PAGES = [HUB / "index.html", HUB / "offers" / "index.html", HUB / "offer" / "index.html", HUB / "archive" / "index.html"]
NOTICE = ("Waterline publishes information only. We do not sell securities, take investments or give investment advice. "
          "Check the official offer documents and speak to a licensed adviser before investing.")
NODE = shutil.which("node")

sys.path.insert(0, str(ROOT / "scripts"))
import site_release  # noqa: E402


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _site_text() -> str:
    """Every hub page plus the strings in hub.js and hub-charts.js (comments removed)."""
    js = "".join(re.sub(r"/\*.*?\*/|^\s*//.*$", "", _text(ROOT / "assets" / name), flags=re.S | re.M)
                 for name in ("hub.js", "hub-charts.js"))
    return "\n".join(_text(p) for p in HUB_PAGES) + js


def _visible(html: str) -> str:
    html = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html, flags=re.S)
    return re.sub(r"<[^>]+>", " ", html)


def test_pages_exist():
    names = {p.relative_to(HUB).as_posix() for p in HUB_PAGES}
    for page in ("index.html", "offers/index.html", "offer/index.html", "archive/index.html", "learn/index.html",
                 "about/index.html", "privacy/index.html", "terms/index.html", "admin/index.html",
                 "missing-offer/index.html", "confirm/index.html", "preferences/index.html", "trends/index.html"):
        assert page in names


def test_home_starts_with_the_agreed_headline():
    html = _text(HUB / "index.html")
    assert "<h1>Nigerian investment offers, in one place.</h1>" in html
    assert "Get the weekly list" in html


@pytest.mark.parametrize("page", OFFER_PAGES, ids=lambda p: p.relative_to(HUB).as_posix())
def test_offer_pages_carry_no_draft_label(page):
    html = _text(page)
    assert "hub-draft" not in html and "lawyer" not in html  # legal clearance confirmed 2 Jan 2027


NOTICE_ONLY_ON = {"about", "terms", "design-system"}  # design-system: not released, shows the component


@pytest.mark.parametrize("page", PUBLIC_PAGES, ids=lambda p: p.relative_to(HUB).as_posix())
def test_notice_is_not_repeated_but_every_page_links_about_terms_and_privacy(page):
    """Richard, 2 Jan 2027: the notice is in the footer links, so it is not
    repeated on every page. About and Terms carry the full wording."""
    html = _text(page)
    if page.parent.name not in NOTICE_ONLY_ON:
        assert "hub-notice" not in html and "<strong>Notice.</strong>" not in html and NOTICE not in html
    footer = re.search(r"<footer>.*?</footer>", html, re.S).group(0)
    for name in ("about", "terms", "privacy"):
        assert f'href="../{name}/"' in footer or f'href="{name}/"' in footer, name


def test_about_and_terms_carry_the_full_notice():
    about = _text(HUB / "about" / "index.html")
    assert f"<p>{NOTICE}</p>" in about  # a visible paragraph, not behind "More"
    assert NOTICE in _text(HUB / "terms" / "index.html")
    for page in ("about", "terms"):
        html = _text(HUB / page / "index.html")
        for more in re.findall(r"<details.*?</details>", html, re.S):
            assert NOTICE not in more, page


def test_public_pages_carry_no_lawyer_draft_labels():
    for page in PUBLIC_PAGES:
        html = _text(page)
        assert "hub-test-note" not in html and "awaiting review" not in html.lower(), page
        assert "awaiting approval by a lawyer" not in html.lower(), page


@pytest.mark.parametrize("page", HUB_PAGES, ids=lambda p: p.relative_to(HUB).as_posix())
def test_preview_pages_are_noindex_and_load_the_api_config_first(page):
    html = _text(page)
    assert '<meta name="robots" content="noindex,nofollow,noarchive">' in html
    assert html.index("/assets/config.js") < html.index("/assets/hub.js")
    assert "clarity.js" not in html  # no session recording on the preview


def test_no_fee_partner_or_referral_links():
    for page in HUB_PAGES:
        for href in re.findall(r'href="([^"]+)"', _text(page)):
            assert not re.search(r"[?&](utm_|ref=|referral|aff|partner|promo)", href, re.I), (page, href)
            assert not re.search(r"(affiliate|referral|partner|sponsor)", href, re.I), (page, href)
    visible = _visible(_site_text()).lower()
    for word in ("referral fee", "affiliate", "sponsored", "our partner", "partner offer", "commission"):
        assert word not in visible


def test_no_payment_reservation_or_invest_action():
    text = _site_text()
    visible = _visible(text)
    assert not re.search(r">\s*(Invest|Invest now|Buy|Buy now|Pay|Pay now|Reserve|Subscribe now|Apply now)\s*<", text, re.I)
    for phrase in ("pay now", "make a payment", "reserve your", "reservation", "expression of interest", "bank details",
                   "account number:", "wallet", "checkout", "paystack", "flutterwave"):
        assert phrase not in visible.lower(), phrase
    assert not re.search(r'<form[^>]+action=', text)  # forms only post to the hub API from script


def test_no_advice_or_pressure_words():
    visible = _visible(_site_text()).lower()
    for word in (r"\bbest\b", r"\bsafe\b", r"\bsafest\b", r"\bguaranteed\b", r"top pick", r"\bscore", r"selling fast",
                 r"countdown", r"hurry", r"don't miss", r"limited time", r"only \d+ left", r"recommended"):
        assert not re.search(word, visible), word


def test_collections_stays_out_of_the_main_navigation_but_linked():
    for page in PUBLIC_PAGES:
        html = _text(page)
        nav = re.search(r'<nav aria-label="Main">.*?</nav>', html, re.S).group(0)
        assert "collections" not in nav.lower()
        assert 'href="/collections/"' in html  # footer link keeps it reachable


def test_signup_form_has_the_agreed_fields_and_unticked_consent():
    html = _text(HUB / "index.html")
    for name in ("name", "email", "investor_type", "organisation_role", "investment_size", "preferred_tenor", "weekly_consent", "alert_consent"):
        assert f'name="{name}"' in html
    for box in re.findall(r'<input type="checkbox"[^>]*>', html):
        assert "checked" not in box
    for banned in ("bvn\"", "nin\"", "account_number", "id_document"):
        assert f'name="{banned}' not in html.lower()
    assert "partner" not in _visible(html).lower()  # partner consent stays hidden until a partner is confirmed


def test_issuer_submission_page_is_free_and_needs_a_source():
    html = _text(HUB / "missing-offer" / "index.html")
    assert "free" in html and "nothing to pay" in html
    assert 'name="source_url" type="url" required' in html
    assert 'name="email"' not in html and 'name="phone"' not in html  # offer facts and a source link only


def test_homepage_fragment_map_matches_the_release_script():
    html = _text(HUB / "index.html")
    mapping = json.loads(re.search(r"var m=(\{.*?\});", html).group(1))
    assert mapping == site_release.FRAGMENT_REDIRECTS
    assert "access" in mapping and mapping["access"] == "#access"


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_hub_formatting_suite_passes():
    files = sorted(str(p) for p in (Path(__file__).parent / "js" / "hub").glob("*.test.mjs"))
    run = subprocess.run([NODE, "--test", "--test-reporter=tap", *files], capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stdout[-4000:] + run.stderr[-2000:]
    assert int(re.search(r"^# pass (\d+)", run.stdout, re.M).group(1)) >= 6


# --- release switch and the former homepage ----------------------------------

def _copy_site(tmp_path: Path, release: bool, lenders_path: str = "/lenders/") -> Path:
    site = tmp_path / "site"
    site.mkdir()
    for name in ("index.html", "sitemap.xml", "robots.txt"):
        shutil.copy(ROOT / name, site / name)
    shutil.copytree(HUB, site / "hub")
    shutil.copytree(ROOT / "collections", site / "collections")
    (site / "deploy").mkdir()
    (site / "deploy" / "site-release.json").write_text(json.dumps({"hub_release": release, "lenders_path": lenders_path}))
    shutil.copy(ROOT / "deploy" / ".htaccess.preview.template", site / ".htaccess")
    return site


def _tree(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


def test_release_switch_is_on_in_the_repository():
    cfg = site_release.load_config(ROOT)
    assert cfg == {"hub_release": True, "lenders_path": "/lenders/"}


def test_release_off_changes_nothing(tmp_path):
    site = _copy_site(tmp_path, release=False)
    before = _tree(site)
    assert site_release.apply(site) == []
    assert _tree(site) == before


def test_release_moves_the_former_homepage_to_lenders_unchanged(tmp_path):
    site = _copy_site(tmp_path, release=True)
    original = _text(ROOT / "index.html")
    collections_before = _tree(site / "collections")
    site_release.apply(site)
    lenders = _text(site / "lenders" / "index.html")
    # Only the asset paths (one folder down) and the canonical link change.
    normalised = lenders.replace('href="/assets/', 'href="assets/').replace(
        '<link rel="canonical" href="https://waterline.ng/lenders/">', '<link rel="canonical" href="https://waterline.ng/">')
    assert normalised == original
    body = lambda h: h[h.index("<body"):]  # noqa: E731
    assert body(lenders) == body(original)  # wording, layout and links untouched
    assert 'id="access"' in lenders and 'href="/collections/"' in lenders
    for href in re.findall(r'(?:href|src)="([^"#]+)', lenders):
        assert href.startswith(("/", "https://", "mailto:")), href  # nothing relative left to break
    # The new homepage is at /, without the preview-only parts.
    home = _text(site / "index.html")
    assert "Nigerian investment offers, in one place." in home
    assert "preview-only" not in home and "noindex" not in home
    assert '<meta name="wl-lenders-path" content="/lenders/">' in home
    for page in site_release.PUBLIC_HUB_PAGES:
        assert (site / page / "index.html").exists()
    assert not (site / "admin").exists()  # admin stays under /hub/, behind the password and admin credentials
    # The missing-offer form is public at /missing-offer/, and public pages link there.
    assert (site / "missing-offer" / "index.html").exists()
    assert "noindex" not in _text(site / "missing-offer" / "index.html")
    for page in ["index.html"] + [f"{p}/index.html" for p in site_release.PUBLIC_HUB_PAGES]:
        assert "preview-only" not in _text(site / page) and "hub-preview-bar" not in _text(site / page), page
    for page in ["index.html"] + [f"{p}/index.html" for p in site_release.PUBLIC_HUB_PAGES]:
        assert "/hub/missing-offer/" not in _text(site / page), page
    # Redirects, sitemap, and /collections/ untouched.
    ht = _text(site / ".htaccess")
    assert "RewriteRule ^waterline\\.html$ /lenders/ [R=301,L]" in ht
    assert "RewriteRule ^lenders/index\\.html$ /lenders/ [R=301,L]" in ht
    assert not re.search(r"RewriteRule \^\$", ht)  # / itself is never redirected
    assert "collections" not in ht.split(site_release.HTACCESS_BEGIN)[1]
    assert "<loc>https://waterline.ng/lenders/</loc>" in _text(site / "sitemap.xml")
    assert "<loc>https://waterline.ng/collections/</loc>" in _text(site / "sitemap.xml")
    assert _tree(site / "collections") == collections_before
    # Applying twice does not duplicate the redirects.
    site_release.apply(site)
    assert _text(site / ".htaccess").count(site_release.HTACCESS_BEGIN) == 1


def test_lenders_address_changes_in_one_place(tmp_path):
    site = _copy_site(tmp_path, release=True, lenders_path="/for-lenders/")
    site_release.apply(site)
    assert (site / "for-lenders" / "index.html").exists() and not (site / "lenders").exists()
    assert "/for-lenders/ [R=301,L]" in _text(site / ".htaccess")
    assert '<meta name="wl-lenders-path" content="/for-lenders/">' in _text(site / "index.html")
    assert "<loc>https://waterline.ng/for-lenders/</loc>" in _text(site / "sitemap.xml")
    redirects = site_release.redirect_list("/for-lenders/")
    assert ("/#access", "/for-lenders/#access") in [(a, b) for a, b, _ in redirects]


@pytest.mark.parametrize("bad", ["/collections/", "/hub/", "/", "lenders", "/Lenders/", "/offers/", "/../x/"])
def test_lenders_path_cannot_take_an_existing_address(tmp_path, bad):
    site = _copy_site(tmp_path, release=True, lenders_path=bad)
    with pytest.raises(SystemExit):
        site_release.load_config(site)


def test_release_script_refuses_to_force_a_release_in_the_repository():
    assert site_release.main(["--force-release"]) == 2


def test_blog_build_keeps_hub_out_of_robots_and_adds_lenders_only_after_release(tmp_path, monkeypatch):
    from scripts import build_blog_static

    (tmp_path / "deploy").mkdir()
    cfg = tmp_path / "deploy" / "site-release.json"
    monkeypatch.setattr(build_blog_static, "REPO_ROOT", tmp_path)
    cfg.write_text(json.dumps({"hub_release": False, "lenders_path": "/lenders/"}))
    robots_off = build_blog_static._build_robots("https://waterline.ng")
    assert "Disallow: /hub/" in robots_off and "Disallow: /preview/" in robots_off
    assert "Allow: /offers/" not in robots_off
    off = build_blog_static._build_sitemap([], "https://waterline.ng")
    assert "/lenders/" not in off and "<loc>https://waterline.ng/collections/</loc>" in off
    cfg.write_text(json.dumps({"hub_release": True, "lenders_path": "/lenders/"}))
    robots_on = build_blog_static._build_robots("https://waterline.ng")
    # The public pages at the site root are crawlable; /hub/ (password-protected) is not.
    for page in site_release.PUBLIC_HUB_PAGES:
        assert f"Allow: /{page}/" in robots_on
    assert build_blog_static.HUB_PUBLIC_ROUTES == [f"/{p}/" for p in site_release.PUBLIC_HUB_PAGES]
    for rule in ("/hub/", "/preview/", "/admin.html", "/collections/app/", "/collections/ops/", "/collections/p/"):
        assert f"Disallow: {rule}" in robots_on
    # The committed robots.txt matches the released state.
    committed = _text(ROOT / "robots.txt")
    assert "Disallow: /hub/" in committed and "Disallow: /collections/info/" in committed
    for page in site_release.PUBLIC_HUB_PAGES:
        assert f"Allow: /{page}/" in committed
    on = build_blog_static._build_sitemap([], "https://waterline.ng")
    assert "<loc>https://waterline.ng/lenders/</loc>" in on
    for path in ("/", "/blog/", "/collections/", "/collections/schools/", "/collections/estates/", "/collections/recovery-cost/"):
        assert f"<loc>https://waterline.ng{path}</loc>" in on  # nothing public is removed


# --- phase 1b: visual-first pages ---------------------------------------------

class _Outline(HTMLParser):
    """Collects the body text under each heading of <main>, skipping what is
    not body text: "More" toggles (<details>), figures and diagrams (<svg>,
    <figure>), forms, the required notice (<aside>), chips and step lists."""

    SKIP = {"details", "figure", "svg", "form", "aside", "script", "style", "ol"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.in_main = False
        self.skip = []  # stack of tags we are skipping
        self.sections = []  # [heading, [blocks]]
        self.block = None  # [tag, classes, text]
        self.stack = []

    def handle_startendtag(self, tag, attrs):
        pass  # self-closing (<path/>, <input/>): no text, no nesting

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "main":
            self.in_main = True
        if not self.in_main:
            return
        if self.skip:
            if tag not in ("br", "img", "input", "path", "rect", "circle", "line", "meta", "link"):
                self.skip.append(tag)
            return
        cls = a.get("class") or ""
        # Icon lists, link rows and loading/empty placeholders (replaced by script) are not body text.
        if tag in self.SKIP or "hub-iconlist" in cls or "hub-links" in cls or "hub-empty" in cls:
            self.skip.append(tag)
            return
        if re.fullmatch(r"h[1-3]", tag):
            self.sections.append(["", []])
            self.block = ["heading", "", ""]
        elif tag in ("p", "li") and self.block is None:
            parent = self.stack[-1] if self.stack else ("", "")
            self.block = [tag, parent[1] if tag == "li" else cls, ""]
        if tag not in ("br", "img", "input", "meta", "link"):
            self.stack.append((tag, cls))

    def handle_endtag(self, tag):
        if not self.in_main:
            return
        if tag == "main":
            self.in_main = False
            return
        if self.skip:
            self.skip.pop()
            return
        if self.stack:
            self.stack.pop()
        if self.block and (re.fullmatch(r"h[1-3]", tag) and self.block[0] == "heading"):
            self.sections[-1][0] = self.block[2].strip()
            self.block = None
        elif self.block and tag == self.block[0]:
            if self.sections and self.block[2].strip():
                self.sections[-1][1].append((self.block[0], self.block[1], self.block[2].strip()))
            self.block = None

    def handle_data(self, data):
        if self.in_main and not self.skip and self.block is not None:
            self.block[2] += data


def _outline(page: Path):
    o = _Outline()
    o.feed(_text(page))
    return o.sections


def _words(text: str) -> int:
    return len([w for w in text.split() if re.search(r"\w", w)])


@pytest.mark.parametrize("page", PUBLIC_PAGES, ids=lambda p: p.relative_to(HUB).as_posix())
def test_no_more_than_one_short_line_under_each_heading(page):
    """Outside "More" toggles: at most one line (one paragraph of 16 words or
    fewer) under each heading. Learn adds its 3 short bullets per explainer."""
    learn = page.parent.name == "learn"
    sections = _outline(page)
    assert sections or page.parent.name == "offer", "no headings found"  # the offer page's heading comes from the API
    for heading, blocks in sections:
        lines = [b for b in blocks if not (learn and b[0] == "li" and "hub-bullets" in b[1])]
        bullets = [b for b in blocks if learn and b[0] == "li" and "hub-bullets" in b[1]]
        assert len(lines) <= 1, (heading, lines)
        for b in lines:
            assert _words(b[2]) <= 16 or b[2] == NOTICE, (heading, b[2])  # About shows the full notice
        assert len(bullets) <= 3, (heading, bullets)
        for b in bullets:
            assert _words(b[2]) <= 10, (heading, b[2])


def test_learn_explainers_are_a_diagram_plus_three_bullets_with_more():
    html = _text(HUB / "learn" / "index.html")
    sections = re.findall(r'<section aria-labelledby="([^"]+)">(.*?)</section>', html, re.S)
    assert len(sections) == 6
    for sid, body in sections:
        assert '<details class="hub-more"><summary>More</summary>' in body, sid
        if sid != "other-instruments":
            svg = re.search(r'<svg class="hub-diagram"[^>]*role="img"[^>]*aria-labelledby="([^" ]+) ([^"]+)"', body)
            assert svg, sid
            assert f'id="{svg.group(1)}"' in body and f'id="{svg.group(2)}"' in body  # title and desc
            assert body.count("<li>", body.index('class="hub-bullets"')) >= 3
    yd = dict(sections)["yield-and-discount"]
    assert "yield = d ÷ (1 − d × days ÷ 365)" in yd


def test_chart_sections_start_hidden_and_fill_only_from_the_trends_api():
    home = _text(HUB / "index.html")
    trends = _text(HUB / "trends" / "index.html")
    for html, ids in ((home, ("yield-section", "mix-section")), (trends, ("tbill-section", "savings-section", "funds-section"))):
        for sid in ids:
            assert re.search(rf'<section[^>]+id="{sid}"[^>]*\bhidden\b', html), sid
    assert re.search(r'<div class="wrap" id="headline" hidden>', home)
    js = _text(ROOT / "assets" / "hub.js")
    assert '"/hub/public/trends"' in js  # approved rows only (see test_hub_phase1b)


def test_no_cdn_or_new_third_party_script():
    """Charts are inline SVG from our own assets; no chart library or CDN."""
    allowed_links = ("https://fonts.googleapis.com", "https://fonts.gstatic.com")  # the existing site fonts
    for page in HUB_PAGES:
        html = _text(page)
        for src in re.findall(r'<script[^>]+src="([^"]+)"', html):
            assert src.startswith("/assets/"), (page, src)
        for href in re.findall(r'<link[^>]+href="(https?://[^"]+)"', html):
            assert href.startswith(allowed_links) or "waterline.ng" in href, (page, href)
    for name in ("hub.js", "hub-charts.js"):
        assert not re.search(r"(https?:)?//(cdn|unpkg|jsdelivr|cdnjs)", _text(ROOT / "assets" / name)), name


def test_trends_page_is_in_the_release_and_the_nav():
    assert "trends" in site_release.PUBLIC_HUB_PAGES
    for page in PUBLIC_PAGES:
        nav = re.search(r'<nav aria-label="Main">.*?</nav>', _text(page), re.S).group(0)
        assert "trends/" in nav, page


def test_backend_release_state_follows_the_deployed_switch(tmp_path):
    from app.hub import release

    out = tmp_path / "hub_release.json"
    assert site_release.main(["--backend-state", str(out)]) == 0
    # The committed switch is on, so the deployed backend is released. Nothing else is in the file.
    assert json.loads(out.read_text()) == {"hub_release": True}
    site = _copy_site(tmp_path, release=False)
    off = tmp_path / "off.json"
    assert site_release.main(["--root", str(site), "--backend-state", str(off)]) == 0
    assert json.loads(off.read_text()) == {"hub_release": False}
    assert release.RELEASE_FILE.name == "hub_release.json" and release.RELEASE_FILE.parent.name == "backend"


def test_deploy_bundles_the_release_state_into_the_backend():
    wf = _text(ROOT / ".github" / "workflows" / "deploy.yml")
    backend_job = wf.split("deploy-backend:")[1]
    step = backend_job.index("scripts/site_release.py --backend-state backend/hub_release.json")
    assert step < backend_job.index("Deploy backend source via FTP")
    assert "hub_release.json" in _text(ROOT / "backend" / ".gitignore")


def test_public_pages_never_ask_for_a_password():
    js = _text(ROOT / "assets" / "hub.js")
    # No prompt, no stored secret, no hidden-text input, no preview header.
    secret_input = re.compile(r"type=.pass" + "word", re.I)
    for gone in ("X-Hub-Preview", "hub-gate", "prompt("):
        assert gone not in js, gone
    # sessionStorage holds only a random tab id and answered flags (2 Jan 2027),
    # through one helper: never a password or any other secret.
    code = re.sub(r"^\s*//.*$", "", js, flags=re.M)
    start = code.index("function store(k, v)")
    end = code.index("\n  }", start)
    uses = [m.start() for m in re.finditer("sessionStorage", code)]
    assert uses and all(start < i < end for i in uses), "sessionStorage is used outside store()"
    assert sorted(set(re.findall(r'store\("([a-z:-]+)"', js))) == ["wl-hub-demand:", "wl-hub-invest", "wl-hub-session"]
    assert not secret_input.search(js)
    js_code = re.sub(r"/\*.*?\*/|^\s*//.*$", "", js, flags=re.S | re.M)
    assert "pass" + "word" not in js_code.lower()  # the word appears only in comments
    for page in PUBLIC_PAGES:
        html = _text(page)
        assert not secret_input.search(html) and "/hub/missing-offer/" not in html, page
    admin = _text(HUB / "admin" / "index.html")
    assert "X-Hub-Preview" not in admin and "lg-preview" not in admin
    assert "Authorization" in admin  # admin still signs in with the admin API credentials
