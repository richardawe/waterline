"""Email content for the investor list. Rendered, recorded and never sent in
phase 1 (see app/hub/brevo.py). Every email carries the notice and an
unsubscribe link; list emails also carry the subscriber's anonymous
forwarding link."""

from datetime import date
from html import escape

from app.config import get_settings
from app.hub import service
from app.hub import instruments as ins

HUB_PATH = "/hub/"  # preview address; becomes "/" after a release


def site_url(path: str) -> str:
    return get_settings().blog_site_base_url.rstrip("/") + HUB_PATH + path.lstrip("/")


def confirm_url(token: str) -> str:
    return site_url(f"confirm/?t={token}")


def manage_url(token: str) -> str:
    return site_url(f"preferences/?t={token}")


def forward_url(code: str) -> str:
    return site_url(f"?f={code}")


def _footer_text(manage_token: str, forward_code: str | None) -> str:
    lines = ["", service.NOTICE, f"({service.NOTICE_STATUS})", ""]
    if forward_code:
        lines.append(f"Know someone who would find this useful? Forward this link: {forward_url(forward_code)}")
    lines.append(f"Change alerts or unsubscribe: {manage_url(manage_token)}")
    return "\n".join(lines)


def _wrap_html(body_text: str) -> str:
    paragraphs = "".join(f"<p>{escape(p)}</p>" for p in body_text.split("\n") if p.strip())
    return f"<!doctype html><html><body style=\"font-family:Arial,sans-serif;line-height:1.5\">{paragraphs}</body></html>"


def confirmation(name: str, token: str, manage_token: str) -> tuple[str, str, str]:
    subject = "Confirm your Waterline weekly list sign-up"
    text = (
        f"Hello {name},\n"
        "Please confirm your email address to get the weekly list of Nigerian investment offers.\n"
        f"Confirm: {confirm_url(token)}\n"
        "If you did not sign up, ignore this email and nothing more will be sent."
        + _footer_text(manage_token, None)
    )
    return subject, text, _wrap_html(text)


def _rate_line(o: dict) -> str:
    if not o["rates"]:
        return f"Rate: {service.NOT_PUBLISHED}"
    return "; ".join(f"{r['label']}: {r['value_pct']}%" for r in o["rates"])


def offer_lines(o: dict) -> list[str]:
    name = " ".join(p for p in (o["name"], o["series"], o["tranche"]) if p)
    test = f" [{service.TEST_DATA_LABEL}]" if o["is_test_data"] else ""
    minimum = f"₦{o['minimum_subscription_ngn']:,}" if o["minimum_subscription_ngn"] is not None else service.NOT_PUBLISHED
    tenor = f"{o['tenor_days']} days" if o["tenor_days"] is not None else service.NOT_PUBLISHED
    closing = o["closing_date"] or (f"Data as of {o.get('data_date')}" if o.get("data_date") else service.NOT_PUBLISHED)
    return [
        f"- {o['instrument_label']}: {name}{test}",
        f"  {_rate_line(o)}. Tenor: {tenor}. Minimum: {minimum}. Closing date: {closing}.",
        f"  Source: {o['source_url'] or service.NOT_PUBLISHED} (checked {o['source_checked_on'] or service.NOT_PUBLISHED})",
    ]


def weekly(edition_date: date, offers: list[dict], name: str, manage_token: str, forward_code: str) -> tuple[str, str, str]:
    day = f"{edition_date.day} {edition_date:%B %Y}"
    subject = f"Waterline weekly list: {day}"
    lines = [f"Hello {name},", f"Open Nigerian investment offers for {edition_date:%A} {day}."]
    if any(o["is_test_data"] for o in offers):
        lines.append(f"{service.TEST_DATA_LABEL}: this edition contains test rows that are not real open offers.")
    if not offers:
        lines.append("No approved offers this week.")
    for o in offers:
        lines += offer_lines(o)
    text = "\n".join(lines) + _footer_text(manage_token, forward_code)
    return subject, text, _wrap_html(text)


def alert(offer: dict) -> tuple[str, str]:
    name = " ".join(p for p in (offer["name"], offer["series"], offer["tranche"]) if p)
    subject = f"Waterline alert: {offer['instrument_label']}, {name}"
    text = "\n".join(["A new offer matches your alert choices.", *offer_lines(offer),
                      "", service.NOTICE, f"({service.NOTICE_STATUS})",
                      "Each email will include your own unsubscribe and alert settings link."])
    return subject, text


def instrument_label(key: str) -> str:
    t = ins.get_type(key)
    return t.label if t else key
