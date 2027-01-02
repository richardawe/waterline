"""Investment hub data system (docs/design-system.md, "Data system"): the
pages load it, About shows its four steps in one row on wide screens and
stacked on phones with no "More" buttons, the showcase stays out of the
public release, and the stylesheet keeps tap targets at 44 px. No database
needed; the behaviour of the components is tested with node
(backend/tests/js/hub/hub_data_system.test.mjs)."""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HUB = ROOT / "hub"
CSS = (ROOT / "assets" / "hub-data.css").read_text(encoding="utf-8")
DOC = (ROOT / "docs" / "design-system.md").read_text(encoding="utf-8")

sys.path.insert(0, str(ROOT / "scripts"))
import site_release  # noqa: E402


def _page(*parts: str) -> str:
    return (HUB.joinpath(*parts) / "index.html").read_text(encoding="utf-8")


def _rule(selector: str) -> str:
    m = re.search(re.escape(selector) + r"\{([^}]*)\}", CSS)
    assert m, selector
    return m.group(1)


def test_the_four_redesigned_pages_and_the_showcase_load_the_data_system():
    for parts in ((), ("trends",), ("offers",), ("about",), ("design-system",)):
        html = _page(*parts)
        assert html.index("/assets/hub.css") < html.index("/assets/hub-data.css"), parts


def test_about_steps_one_row_on_wide_screens_and_stacked_on_phones():
    html = _page("about")
    steps = re.search(r'<ol class="hub-flow wl-steps">(.*?)</ol>', html, re.S).group(1)
    assert len(re.findall(r"<li>", steps)) == 4
    assert _rule(".wl-steps") == "grid-template-columns:1fr"
    assert "@media(min-width:720px){.wl-steps{grid-template-columns:repeat(4,minmax(0,1fr))}}" in CSS


def test_about_has_no_more_buttons_and_keeps_their_text_and_the_contact_email():
    html = _page("about")
    assert "<details" not in html and "<summary>More</summary>" not in html
    for text in ("It does not sell securities, take money or orders, or hold anyone's funds.",
                 "It does not give investment advice, and it does not recommend or rank offers.",
                 "It takes no fees, paid placements or referral payments, and has no partners.",
                 "Every row links to its source and shows the date it was checked."):
        assert text in html, text
    assert html.count("richard.awe@3d7tech.com") == 2  # the mailto link and its text


def test_homepage_trends_and_offers_have_the_new_slots():
    home = _page()
    assert re.search(r'<section[^>]+id="snapshot-section"[^>]*\bhidden\b', home)
    trends = _page("trends")
    assert re.search(r'<section[^>]+id="strip-section"[^>]*\bhidden\b', trends)
    offers = _page("offers")
    assert 'id="offer-bar"' in offers and 'id="offer-filters" class="hub-filters wl-filter-panel"' in offers


def test_filter_chips_wrap_in_the_panel_instead_of_scrolling_sideways():
    assert _rule(".wl-filter-panel .hub-fchips") == "flex-wrap:wrap;overflow:visible"
    # Wide screens keep the panel open and hide the phone-only button.
    assert ".wl-filter-btn,.wl-panel-actions [data-done]{display:none}" in CSS


def test_tap_targets_are_at_least_44px():
    assert "--wl-tap:44px" in CSS
    for sel in (".wl-seeall", ".wl-search input", ".wl-filter-btn", ".wl-panel-actions .btn", ".wl-snap-link", ".wl-toggle"):
        body = _rule(sel)
        assert "min-height:var(--wl-tap)" in body, sel
    assert "min-height:56px" in _rule(".wl-group>summary")


def test_dark_tokens_are_a_class_so_no_live_page_changes_colour():
    assert ".wl-dark{" in CSS and "prefers-color-scheme" not in CSS
    for parts in ((), ("trends",), ("offers",), ("about",)):
        assert "wl-dark" not in _page(*parts), parts
    assert 'class="wl-theme' in _page("design-system") and "wl-dark" in _page("design-system")


def test_showcase_is_noindex_labels_samples_and_is_not_released():
    html = _page("design-system")
    assert '<meta name="robots" content="noindex,nofollow,noarchive">' in html
    assert "<!--preview-only-->" not in html  # noindex is not stripped from it
    assert "design-system" not in site_release.PUBLIC_HUB_PAGES
    assert "Every figure here is a sample value, not a published figure." in html
    assert html.count("Sample values") >= 1 and "SAMPLE" in html
    assert "Waterline publishes information only." in html


def test_the_design_doc_keeps_the_site_rules_and_adds_the_data_system():
    assert '# Waterline design system ("Hybrid")' in DOC and "## Rules" in DOC  # existing rules kept
    assert "## Data system" in DOC
    for phrase in ("364-day T-bill stop rate", "median", "17.72%", "₦20bn", "23 Dec 2026", ".wl-dark", "44 px", "/hub/design-system/"):
        assert phrase in DOC, phrase
