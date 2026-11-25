"""The ops console menu (collections/assets/ops.js): seven areas, every page
that used to be in the menu still reachable (in an area, or redirected to the
page that now holds it), Admin-only pages listed for Admins only, and no copy
saying WhatsApp opens on the ops person's computer."""

import re
from pathlib import Path

OPS_JS = (Path(__file__).resolve().parents[2] / "collections" / "assets" / "ops.js").read_text()

# The menu before the restructure, plus the Admin-only and account pages that were appended to it.
OLD_MENU = ["overview", "approvals", "queue", "inbox", "outbox", "replies", "expenses", "followups", "clients", "fees",
            "invoices", "segments", "waitlist", "prospects", "facebook", "templates", "config", "audit", "channels",
            "team", "account"]


def _areas() -> dict[str, list[tuple[str, str, bool]]]:
    block = OPS_JS[OPS_JS.index("var AREAS = ["):OPS_JS.index("];", OPS_JS.index("var AREAS = ["))]
    areas = {}
    for label, pages in re.findall(r"\{ label: '([^']+)', pages: \[(.*?)\] \}", block, re.S):
        areas[label] = [(k, name, bool(admin)) for k, name, admin in re.findall(r"\['(\w+)', '([^']+)'(, true)?\]", pages)]
    return areas


def _moved() -> dict[str, str]:
    block = OPS_JS[OPS_JS.index("var MOVED = {"):OPS_JS.index("};", OPS_JS.index("var MOVED = {"))]
    return dict(re.findall(r"(\w+): \['(\w+)'", block))


def _routes() -> set[str]:
    return set(re.findall(r"^  R\.(\w+) = function", OPS_JS, re.M))


def test_seven_areas_in_order():
    assert list(_areas()) == ["Home", "Leads", "Inbox", "Collection", "Money", "Publish", "Settings"]
    pages = {label: [p[0] for p in ps] for label, ps in _areas().items()}
    assert pages["Collection"] == ["queue", "clients", "proofs"]
    assert pages["Money"] == ["invoices", "fees", "expenses"]
    assert pages["Publish"] == ["facebook", "shoutouts"]
    assert pages["Settings"] == ["channels", "templates", "segments", "config", "team", "audit", "account"]


def test_every_old_page_is_still_reachable():
    in_menu = {p[0] for ps in _areas().values() for p in ps}
    moved, routes = _moved(), _routes()
    for page in OLD_MENU:
        target = page if page in in_menu else moved.get(page)
        if page == "prospects":
            target = "leads"  # R.prospects keeps the prospect pages and sends the old list address to Leads
            assert "prospects" in routes
        assert target in in_menu, f"{page} is no longer reachable"
        assert target in routes, f"no page renders #{target}"
    assert moved["approvals"] == "clients" and "approvals: ['clients', 'f=Pending']" in OPS_JS


def test_admin_only_pages_stay_admin_only():
    admin = {p[0] for ps in _areas().values() for p in ps if p[2]}
    assert admin == {"channels", "team"}
    for page in admin:
        body = OPS_JS[OPS_JS.index(f"R.{page} = function"):]
        assert body.split("\n")[1].strip().startswith("if (ME.role !== 'Admin')"), f"#{page} must check the role"


def test_follow_ups_renamed_and_no_stale_whatsapp_copy():
    names = {p[1] for ps in _areas().values() for p in ps}
    assert "Payment proofs & disputes" in names and "Follow-ups" not in names
    assert "on this computer" not in OPS_JS
    assert "Send from the Waterline phone, then mark each one" not in OPS_JS
