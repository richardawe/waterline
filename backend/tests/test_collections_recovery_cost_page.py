"""Static checks for the public success-fee FAQ page (/collections/recovery-cost/).

The page is hand-written HTML, so these guard the things that silently drift:
the FAQPage JSON-LD must match the visible questions and answers, the fee
figures must stay consistent, and the page must stay linked and in the sitemap.
"""

import html
import importlib.util
import json
import re
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "build_blog_static", Path(__file__).resolve().parent.parent / "scripts" / "build_blog_static.py"
)
build_blog_static = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build_blog_static)

ROOT = Path(__file__).resolve().parents[2]
PAGE = ROOT / "collections" / "recovery-cost" / "index.html"
URL = "https://waterline.ng/collections/recovery-cost/"


def _text(fragment: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", fragment)).split())


def _page() -> str:
    return PAGE.read_text(encoding="utf-8")


def _faq_schema(src: str) -> dict:
    blocks = re.findall(r'<script type="application/ld\+json">(.*?)</script>', src, re.S)
    assert len(blocks) == 1
    items = json.loads(blocks[0])
    faqs = [i for i in items if i.get("@type") == "FAQPage"]
    assert len(faqs) == 1
    return faqs[0]


def test_faq_schema_matches_visible_questions_and_answers():
    src = _page()
    visible = re.findall(r'<article class="qa"[^>]*>\s*<h2>(.*?)</h2>(.*?)</article>', src, re.S)
    schema = _faq_schema(src)["mainEntity"]
    assert len(visible) == len(schema) >= 5
    for (q_html, a_html), entry in zip(visible, schema):
        assert entry["@type"] == "Question"
        assert entry["name"] == _text(q_html)
        assert entry["acceptedAnswer"]["@type"] == "Answer"
        answer = " ".join(_text(p) for p in re.findall(r"<p>(.*?)</p>", a_html, re.S))
        assert " ".join(entry["acceptedAnswer"]["text"].split()) == answer


def test_page_covers_the_required_topics():
    src = _page()
    text = _text(src)
    assert "<title>How Much Does Fee &amp; Service Charge Recovery Cost in Nigeria?" in src
    assert f'<link rel="canonical" href="{URL}">' in src
    assert "10% to 25%" in text  # market range
    assert "20% of the money you recover" in text
    assert "no setup fee, no monthly fee" in text.lower()
    assert "Schools" in text and "Estates" in text
    assert "WhatsApp" in text
    names = [q["name"] for q in _faq_schema(src)["mainEntity"]]
    assert "How does WhatsApp recovery work?" in names
    assert "Who is it for?" in names
    assert "Is there any upfront cost?" in names


def test_page_keeps_structured_finance_language_out():
    text = _text(_page()).lower()
    for word in ("spv", "tranche", "securitis", "investor"):
        assert word not in text


def test_page_is_linked_from_home_schools_and_estates():
    for rel in ("index.html", "collections/index.html", "collections/schools/index.html", "collections/estates/index.html"):
        assert 'href="/collections/recovery-cost/"' in (ROOT / rel).read_text(encoding="utf-8"), rel


def test_page_is_in_the_sitemap():
    xml = build_blog_static._build_sitemap([], "https://waterline.ng")
    assert f"<loc>{URL}</loc>" in xml
    assert f"<loc>{URL}</loc>" in (ROOT / "sitemap.xml").read_text(encoding="utf-8")
