"""Sales document packs: designed HTML filled from the record (name, segment
fee), a valid standard-library PDF, the ops library and preview, the
unlisted per-prospect link, and sending the pack by email (attachment or
link) and WhatsApp (document-header template with an uploaded media id, or
inside the 24-hour window as a captioned document)."""

import json
import re
import time
import zlib

from sqlalchemy import select

from app.collections import emailer, prospects, sales_docs, whatsapp
from app.collections.models import EmailMessage, Prospect, ProspectTouch, SegmentSetting, WaTemplate
from tests.collections_factory import make_ops
from tests.conftest import requires_db
from tests.test_collections_whatsapp import FakeGraph, _connect, _incoming, _signed

pytestmark = requires_db


def _prospect(db, **kw) -> Prospect:
    data = {"segment": "school", "org_name": "Greenfield <Academy> & Co", "email": "info@greenfield.example",
            "phone": "+2348031112222"} | kw
    p = Prospect(**data)
    db.add(p)
    db.flush()
    return p


def _pdf_text(data: bytes) -> str:
    """Text drawn in our PDFs (Tj strings of the Flate content streams)."""
    out = []
    for m in re.finditer(rb"stream\n(.*?)\nendstream", data, re.S):
        try:
            raw = zlib.decompress(m.group(1))
        except zlib.error:
            continue
        out += [s.decode("cp1252").replace("\\(", "(").replace("\\)", ")") for s in re.findall(rb"\((.*?)(?<!\\)\) Tj", raw)]
    return "\n".join(out)


def _check_pdf(data: bytes, pages: int = 4) -> None:
    assert data.startswith(b"%PDF-1.4") and data.rstrip().endswith(b"%%EOF")
    assert len(re.findall(rb"/Type /Page ", data)) == pages
    # every xref offset points at its object
    start = int(re.search(rb"startxref\n(\d+)", data).group(1))
    assert data[start:start + 4] == b"xref"
    offsets = [int(x) for x in re.findall(rb"(\d{10}) 00000 n ", data)]
    for n, off in enumerate(offsets, start=1):
        assert data[off:].startswith(b"%d 0 obj" % n)


def test_html_pack_is_filled_from_the_record_and_escaped(cl_db):
    page = sales_docs.render_html(cl_db, "school", "Greenfield <Academy> & Co")
    for section in ('id="intro"', 'id="how-it-works"', 'id="pricing"', 'id="sample-report"'):
        assert section in page
    assert "Prepared for Greenfield &lt;Academy&gt; &amp; Co" in page and "<Academy>" not in page
    assert "20% of confirmed recoveries" in page and ">20%<" in page
    assert "₦200,000" in page and "₦800,000" in page  # the worked example at the default fee
    assert "<svg" in page and "--accent" in page  # brand images and styles are inline
    assert "$" not in re.sub(r"<style>.*?</style>", "", page, flags=re.S)  # every placeholder was filled
    assert "Sample · anonymised" in page and "P-0142" in page and "toolbar" not in page.split("<body>")[1][:200]
    estate = sales_docs.render_html(cl_db, "estate", "Palm Court Estate", toolbar=True, pdf_url="https://api.test/x.pdf")
    assert "service charges" in estate and "R-0217" in estate and "P-0142" not in estate
    assert 'class="toolbar"' in estate and 'href="https://api.test/x.pdf"' in estate and "window.print()" in estate


def test_sample_report_has_no_real_names(cl_db):
    for seg in sales_docs.SEGMENTS:
        rows = sales_docs.content(seg)["report"]["rows"]
        assert all(re.fullmatch(r"[PR]-\d{4}", r[0]) for r in rows)  # references only, never a person's name
        assert "anonymised" in sales_docs.render_html(cl_db, seg).lower()


def test_fee_follows_the_segment_default(cl_db):
    cl_db.merge(SegmentSetting(key="estate", status="live", default_fee_schedule=json.dumps({"type": "flat", "percent": 15})))
    cl_db.flush()
    page = sales_docs.render_html(cl_db, "estate", "Palm Court Estate")
    assert "15% of confirmed recoveries" in page and "₦150,000" in page and "20% of confirmed" not in page
    assert "NGN 150,000" in _pdf_text(sales_docs.render_pdf(cl_db, "estate", "Palm Court Estate"))
    tiered = {"type": "tiered_by_age", "tiers": [{"max_days": 90, "percent": 15}, {"max_days": None, "percent": 25}]}
    cl_db.merge(SegmentSetting(key="estate", status="live", default_fee_schedule=json.dumps(tiered)))
    cl_db.flush()
    page = sales_docs.render_html(cl_db, "estate", "Palm Court Estate")
    assert "From 15%" in page and "25% (over 90 days overdue)" in page


def test_pdf_is_valid_and_personalised(cl_db):
    data = sales_docs.render_pdf(cl_db, "school", "Greenfield Academy, Lekki")
    _check_pdf(data)
    text = _pdf_text(data)
    assert "Prepared for Greenfield Academy, Lekki" in text and "NGN 1,000,000" in text and "P-0142" in text
    assert "/URI" in data.decode("latin-1")  # the site address is a link
    name, sample = sales_docs.sample_pdf(cl_db, "estate")
    _check_pdf(sample)
    assert name == "Waterline-Collections-Your-estate.pdf" and "Prepared for Your estate" in _pdf_text(sample)


def test_library_preview_and_prospect_pack(cl_api, cl_db):
    _, h = make_ops(cl_db, role="Ops")
    lib = cl_api.get("/collections/ops/sales-docs", headers=h).json()["packs"]
    assert [k["segment"] for k in lib] == ["school", "estate"]
    assert lib[0]["wa_template"] == {"name": "wl_prospect_school_pack_v1", "status": "NOT_SUBMITTED"}
    assert "20%" in lib[0]["fee_text"] and len(lib[0]["pages"]) == 4
    assert "Your school" in cl_api.get("/collections/ops/sales-docs/school/preview", headers=h).json()["html"]
    r = cl_api.get("/collections/ops/sales-docs/estate/pack.pdf", headers=h)
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert cl_api.get("/collections/ops/sales-docs/lender/preview", headers=h).status_code == 404
    assert cl_api.get("/collections/ops/sales-docs").status_code == 401

    p = _prospect(cl_db)
    d = cl_api.get(f"/collections/ops/prospects/{p.id}/pack", headers=h).json()
    assert "Greenfield &lt;Academy&gt; &amp; Co" in d["html"] and d["prospect"]["pack_url"] is None
    r = cl_api.get(f"/collections/ops/prospects/{p.id}/pack.pdf", headers=h)
    assert r.status_code == 200 and 'filename="Waterline-Collections-Greenfield-Academy-Co.pdf"' in r.headers["content-disposition"]
    _check_pdf(r.content)
    assert cl_api.post(f"/collections/ops/prospects/{p.id}/pack/printed", headers=h).json()["ok"]
    d = cl_api.get(f"/collections/ops/prospects/{p.id}", headers=h).json()
    docs = [t for t in d["touches"] if t["channel"] == "Document"]
    assert len(docs) == 2 and docs[0]["body"].startswith("[Printed or saved as PDF]")
    assert d["prospect"]["status"] == "New" and d["blocked"] == {}  # not a message: limits untouched
    lender = _prospect(cl_db, segment="lender", org_name="Acme MFB")
    assert cl_api.get(f"/collections/ops/prospects/{lender.id}/pack", headers=h).status_code == 409
    assert cl_api.get(f"/collections/ops/prospects/{lender.id}", headers=h).json()["prospect"]["pack_available"] is False


def test_unlisted_link_can_be_opened_and_turned_off(cl_api, cl_db):
    _, h = make_ops(cl_db, role="Ops")
    p = _prospect(cl_db, org_name="Palm Court Estate", segment="estate")
    r = cl_api.post(f"/collections/ops/prospects/{p.id}/pack/link", headers=h).json()
    assert r["created"] and r["url"].endswith(f"/collections/info/{p.doc_token}") and len(p.doc_token) == 32
    assert cl_api.post(f"/collections/ops/prospects/{p.id}/pack/link", headers=h).json() == {"url": r["url"], "created": False}

    page = cl_api.get(f"/collections/public/info/{p.doc_token}")
    assert page.status_code == 200 and page.headers["x-robots-tag"] == "noindex, nofollow"
    assert page.headers["cache-control"].startswith("no-store")
    body = page.json()
    assert "Prepared for Palm Court Estate" in body["html"] and f"/collections/public/info/{p.doc_token}.pdf" in body["html"]
    cl_db.refresh(p)
    assert p.doc_viewed_at is not None
    pdf = cl_api.get(f"/collections/public/info/{p.doc_token}.pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")

    assert cl_api.get("/collections/public/info/" + "x" * 32).status_code == 404
    assert cl_api.get("/collections/public/info/short").status_code == 404
    token = p.doc_token
    assert cl_api.delete(f"/collections/ops/prospects/{p.id}/pack/link", headers=h).json() == {"url": None}
    assert cl_api.get(f"/collections/public/info/{token}").status_code == 404
    assert cl_api.get(f"/collections/public/info/{token}.pdf").status_code == 404
    new = cl_api.post(f"/collections/ops/prospects/{p.id}/pack/link", headers=h).json()["url"]
    assert token not in new


def test_email_with_pack_attached_and_link(cl_api, cl_db, monkeypatch):
    sent = []
    monkeypatch.setattr(emailer.mailbox, "sending_config", lambda db: {"smtp_host": "smtp.test"})
    monkeypatch.setattr(emailer, "_deliver", lambda cfg, to, subject, body, **kw: sent.append((to, body, kw)))
    _, h = make_ops(cl_db, role="Ops")
    p = _prospect(cl_db)
    r = cl_api.post(f"/collections/ops/prospects/{p.id}/email", headers=h, json={
        "subject": "Hello", "body": "Dear Head of School,\n\nSee attached.\n\nOlu", "template_key": "intro",
        "attach_pack": True, "include_link": True})
    assert r.status_code == 200, r.text
    to, body, kw = sent[-1]
    cl_db.refresh(p)
    link = sales_docs.page_url(p.doc_token)
    assert body.index("See attached.") < body.index(link) < body.index("RC 6979200")  # link before the footer
    (name, data, mime), = kw["attachments"]
    assert name == "Waterline-Collections-Greenfield-Academy-Co.pdf" and mime == "application/pdf"
    _check_pdf(data)
    touch = cl_db.execute(select(ProspectTouch).where(ProspectTouch.prospect_id == p.id)).scalar_one()
    assert touch.status == "Sent" and link in touch.body and touch.body.endswith(f"[Document pack attached: {name}]")
    logged = cl_db.execute(select(EmailMessage).where(EmailMessage.prospect_id == p.id)).scalar_one()
    assert logged.body.endswith(f"[Attached: {name}]")

    # a lender has no pack: refused before anything is sent
    lender = _prospect(cl_db, segment="lender", org_name="Acme MFB", email="info@acme.example")
    r = cl_api.post(f"/collections/ops/prospects/{lender.id}/email", headers=h, json={
        "subject": "Hi", "body": "Hello", "attach_pack": True})
    assert r.status_code == 409 and "no document pack" in r.json()["detail"]
    assert len(sent) == 1


class UploadGraph(FakeGraph):
    def __init__(self):
        super().__init__()
        self.uploads = []

    def __call__(self, cfg, method, path, payload=None):
        if "/uploads?" in path:
            self.calls.append((method, path, payload))
            return {"id": "upload:SESSION1"}
        return super().__call__(cfg, method, path, payload)

    def raw(self, cfg, path, data, headers):
        self.uploads.append((path, data, headers))
        if path.endswith("/media"):
            return {"id": f"MEDIA{len(self.uploads)}"}
        return {"h": "4::HANDLE"}


def _connect_uploads(db, monkeypatch, app_id="1234567890") -> UploadGraph:
    _connect(db, monkeypatch)
    fake = UploadGraph()
    monkeypatch.setattr(whatsapp, "_call", fake)
    monkeypatch.setattr(whatsapp, "_call_bytes", fake.raw)
    if app_id:
        whatsapp.save_settings(db, {"app_id": app_id}, "admin")
    db.flush()
    return fake


def test_pack_template_is_submitted_with_a_sample_document(cl_api, cl_db, monkeypatch):
    _, admin_h = make_ops(cl_db, role="Admin")
    fake = _connect_uploads(cl_db, monkeypatch, app_id=None)
    FakeGraph.names = []
    rows = {t["name"]: t for t in cl_api.post("/collections/ops/channels/whatsapp/templates/submit",
                                              headers=admin_h).json()["templates"]}
    assert rows["wl_prospect_school_pack_v1"]["status"] == "ERROR" and "app ID" in rows["wl_prospect_school_pack_v1"]["reason"]
    assert rows["wl_prospect_school_intro_v1"]["status"] == "PENDING"  # the others still go
    assert not fake.uploads

    r = cl_api.put("/collections/ops/channels/whatsapp", headers=admin_h, json={"app_id": " 1234567890 "})
    assert r.status_code == 200 and r.json()["app_id"] == "1234567890"
    assert cl_api.put("/collections/ops/channels/whatsapp", headers=admin_h, json={"app_id": "abc"}).status_code == 422
    cl_api.post("/collections/ops/channels/whatsapp/templates/submit", headers=admin_h)
    posts = {c[2]["name"]: c[2] for c in fake.calls if c[0] == "POST" and "message_templates" in c[1]}
    for seg in ("school", "estate"):
        post = posts[f"wl_prospect_{seg}_pack_v1"]
        header, body = post["components"]
        assert post["category"] == "MARKETING"
        assert header == {"type": "HEADER", "format": "DOCUMENT", "example": {"header_handle": ["4::HANDLE"]}}
        assert body["text"].startswith("Dear {{recipient}}") and "RC 6979200" in body["text"] and "attached" in body["text"]
    session = [c for c in fake.calls if "/uploads?" in c[1]]
    assert session[0][1].startswith("/1234567890/uploads?file_name=Waterline-Collections-Your-school.pdf&file_length=")
    path, data, headers = fake.uploads[0]
    assert path == "/upload:SESSION1" and headers["file_offset"] == "0" and headers["Authorization"].startswith("OAuth ")
    assert data.startswith(b"%PDF")
    assert "Prepared for Your school" in _pdf_text(data)


def _approve_pack(db, segment="school"):
    db.add(WaTemplate(segment=f"prospect_{segment}", key="pack", version=1, variant="",
                      meta_name=f"wl_prospect_{segment}_pack_v1", status="APPROVED"))
    db.flush()


def test_whatsapp_first_contact_sends_the_pack_template_with_uploaded_media(cl_api, cl_db, monkeypatch):
    fake = _connect_uploads(cl_db, monkeypatch)
    _, h = make_ops(cl_db, role="Ops")
    p = _prospect(cl_db, email=None, org_name="Greenfield Academy")
    d = cl_api.get(f"/collections/ops/prospects/{p.id}", headers=h).json()
    assert d["whatsapp"]["pack"] == {"status": "NOT_SUBMITTED", "name": "wl_prospect_school_pack_v1"}
    assert "attached a short guide for Greenfield Academy" in d["drafts"]["pack"]["whatsapp"]
    r = cl_api.post(f"/collections/ops/prospects/{p.id}/whatsapp", headers=h,
                    json={"body": "x", "template_key": "intro", "attach_pack": True})
    assert r.status_code == 409 and "wl_prospect_school_pack_v1" in r.json()["detail"]
    r = cl_api.post(f"/collections/ops/prospects/{p.id}/whatsapp", headers=h,
                    json={"body": "x", "template_key": "intro", "include_link": True})
    assert r.status_code == 409 and "24 hours" in r.json()["detail"]
    assert not fake.uploads and not [c for c in fake.calls if c[1].endswith("/messages")]

    _approve_pack(cl_db)
    r = cl_api.post(f"/collections/ops/prospects/{p.id}/whatsapp", headers=h,
                    json={"body": "x", "template_key": "intro", "attach_pack": True})
    assert r.status_code == 200, r.text
    path, data, headers = fake.uploads[-1]
    assert path == "/1335405489665397/media" and headers["Content-Type"].startswith("multipart/form-data; boundary=")
    assert b'name="messaging_product"\r\n\r\nwhatsapp' in data and b'filename="Waterline-Collections-Greenfield-Academy.pdf"' in data
    assert b"%PDF-1.4" in data
    payload = fake.calls[-1][2]
    assert payload["template"]["name"] == "wl_prospect_school_pack_v1"
    header, body = payload["template"]["components"]
    assert header == {"type": "header", "parameters": [{"type": "document", "document": {
        "id": "MEDIA1", "filename": "Waterline-Collections-Greenfield-Academy.pdf"}}]}
    assert {x["parameter_name"]: x["text"] for x in body["parameters"]} == {
        "recipient": "Head of School", "sender_first": "Olu", "org_name": "Greenfield Academy"}
    touch = cl_db.execute(select(ProspectTouch).where(ProspectTouch.prospect_id == p.id)).scalar_one()
    assert touch.template_key == "pack" and touch.status == "Sent" and touch.wa_message_id
    assert touch.body.endswith("[Document pack attached: Waterline-Collections-Greenfield-Academy.pdf]")
    cl_db.refresh(p)
    assert p.status == "Contacted" and prospects.unanswered_count(cl_db, p) == 1


def test_whatsapp_upload_failure_is_kept_in_history(cl_api, cl_db, monkeypatch):
    _connect_uploads(cl_db, monkeypatch)
    _approve_pack(cl_db)

    def boom(cfg, path, data, headers):
        raise whatsapp.WhatsAppError("Media upload failed")

    monkeypatch.setattr(whatsapp, "_call_bytes", boom)
    _, h = make_ops(cl_db, role="Ops")
    p = _prospect(cl_db, email=None)
    r = cl_api.post(f"/collections/ops/prospects/{p.id}/whatsapp", headers=h,
                    json={"body": "x", "template_key": "intro", "attach_pack": True})
    assert r.status_code == 409 and "Media upload failed" in r.json()["detail"]
    touch = cl_db.execute(select(ProspectTouch).where(ProspectTouch.prospect_id == p.id)).scalar_one()
    assert touch.status == "Failed" and touch.template_key == "pack"


def test_whatsapp_inside_the_window_sends_a_captioned_document_with_the_link(cl_api, cl_db, monkeypatch):
    fake = _connect_uploads(cl_db, monkeypatch)
    _, h = make_ops(cl_db, role="Ops")
    p = _prospect(cl_db, email=None, segment="estate", org_name="Palm Court Estate")
    raw, headers = _signed(_incoming("2348031112222", "Please send details", "wamid.IN9", int(time.time())))
    assert cl_api.post("/collections/whatsapp/webhook", content=raw, headers=headers).status_code == 200
    r = cl_api.post(f"/collections/ops/prospects/{p.id}/whatsapp", headers=h,
                    json={"body": "x" * 1000, "template_key": "custom", "attach_pack": True})
    assert r.status_code == 409 and "1024" in r.json()["detail"]
    r = cl_api.post(f"/collections/ops/prospects/{p.id}/whatsapp", headers=h, json={
        "body": "Here's our guide.", "template_key": "custom", "attach_pack": True, "include_link": True})
    assert r.status_code == 200, r.text
    payload = fake.calls[-1][2]
    cl_db.refresh(p)
    assert payload["type"] == "document" and payload["document"]["id"].startswith("MEDIA")
    caption = payload["document"]["caption"]
    assert caption.startswith("Here's our guide.") and sales_docs.page_url(p.doc_token) in caption and "RC 6979200" in caption
    assert payload["document"]["filename"] == "Waterline-Collections-Palm-Court-Estate.pdf"
