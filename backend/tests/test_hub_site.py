"""Investment hub (phase 1 preview): the static pages, the release switch and
the move of the former homepage to /lenders/. No database needed."""

import json
import re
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
    """Every hub page plus the strings in hub.js (its comments removed)."""
    js = re.sub(r"/\*.*?\*/|^\s*//.*$", "", _text(ROOT / "assets" / "hub.js"), flags=re.S | re.M)
    return "\n".join(_text(p) for p in HUB_PAGES) + js


def _visible(html: str) -> str:
    html = re.sub(r"<script.*?</script>|<style.*?</style>", " ", html, flags=re.S)
    return re.sub(r"<[^>]+>", " ", html)


def test_pages_exist():
    names = {p.relative_to(HUB).as_posix() for p in HUB_PAGES}
    for page in ("index.html", "offers/index.html", "offer/index.html", "archive/index.html", "learn/index.html",
                 "about/index.html", "privacy/index.html", "terms/index.html", "admin/index.html",
                 "missing-offer/index.html", "confirm/index.html", "preferences/index.html"):
        assert page in names


def test_home_starts_with_the_agreed_headline():
    html = _text(HUB / "index.html")
    assert "<h1>Nigerian investment offers, in one place.</h1>" in html
    assert "Get the weekly list" in html


@pytest.mark.parametrize("page", OFFER_PAGES, ids=lambda p: p.relative_to(HUB).as_posix())
def test_notice_on_every_offer_page_marked_as_draft(page):
    html = _text(page)
    assert NOTICE in html
    assert "Draft notice: awaiting approval by a lawyer." in html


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


def test_release_switch_is_off_in_the_repository():
    cfg = site_release.load_config(ROOT)
    assert cfg == {"hub_release": False, "lenders_path": "/lenders/"}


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
    assert not (site / "admin").exists() and not (site / "missing-offer").exists()  # stay behind the password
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

    robots = build_blog_static._build_robots("https://waterline.ng")
    assert "Disallow: /hub/" in robots and "Disallow: /preview/" in robots
    assert "Disallow: /hub/" in _text(ROOT / "robots.txt")
    off = build_blog_static._build_sitemap([], "https://waterline.ng")
    assert "/lenders/" not in off and "<loc>https://waterline.ng/collections/</loc>" in off
    (tmp_path / "deploy").mkdir()
    (tmp_path / "deploy" / "site-release.json").write_text(json.dumps({"hub_release": True, "lenders_path": "/lenders/"}))
    monkeypatch.setattr(build_blog_static, "REPO_ROOT", tmp_path)
    on = build_blog_static._build_sitemap([], "https://waterline.ng")
    assert "<loc>https://waterline.ng/lenders/</loc>" in on
    for path in ("/", "/blog/", "/collections/", "/collections/schools/", "/collections/estates/", "/collections/recovery-cost/"):
        assert f"<loc>https://waterline.ng{path}</loc>" in on  # nothing public is removed
