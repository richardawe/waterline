"""School and estate shoutouts: consent records on the client never block a
shoutout (reminders instead); a person must Approve before publishing or
downloading; publishing goes through the Facebook Page flow; the pack is the
image + caption for posting by hand to WhatsApp; copy naming a debtor or
with a personal phone number is refused; history shows on the client."""

import io
import json
import zipfile
from datetime import timedelta

from sqlalchemy import select

from app.collections import settings_store, shoutouts
from app.collections.models import AuditLog, ClientConsent, ClientStatus, FbPost, Shoutout
from app.collections.timeutil import lagos_date, utcnow
from tests.collections_factory import make_account, make_client, make_ops
from tests.conftest import requires_db
from tests.test_collections_facebook import _connect

pytestmark = requires_db

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
BASE = "/collections/ops"


def _audits(db, action):
    return db.execute(select(AuditLog).where(AuditLog.action == action)).scalars().all()


def _create(cl_api, h, client_id, image=True, **fields):
    data = {"client_id": client_id, "body": "Welcome to the Waterline family, Greenfield School!",
            "headline": "Welcome, Greenfield School", "caption": "Welcome to the Waterline family, Greenfield School!",
            **fields}
    files = {"image": ("share.png", PNG, "image/png")} if image else None
    return cl_api.post(f"{BASE}/shoutouts", headers=h, data=data, files=files)


def _consent(cl_api, h, client_id, **kw):
    body = {"consented_by": "Mrs Funke Bello", "consented_by_role": "Proprietress",
            "consented_on": lagos_date(utcnow()).isoformat(), "how": "Email", "allow_name": True, **kw}
    return cl_api.post(f"{BASE}/clients/{client_id}/consent", headers=h, json=body)


def test_consent_record_history_and_latest_in_force(cl_api, cl_db):
    _, h = make_ops(cl_db, role="Ops")
    client, _ = make_client(cl_db)
    r = cl_api.get(f"{BASE}/clients/{client.id}/consent", headers=h).json()
    assert r["current"] is None and "No permission is on record" in r["reminders"][0]

    r = _consent(cl_api, h, client.id, allow_logo=True, note="Agreed by email on the 3rd")
    assert r.status_code == 201, r.text
    assert r.json()["consented_by"] == "Mrs Funke Bello" and r.json()["allow_logo"] and not r.json()["allow_photo"]
    assert r.json()["recorded_by"] == "Olu Ops"
    # withdrawn: a newer record with nothing ticked is the one in force
    assert _consent(cl_api, h, client.id, allow_name=False).status_code == 201
    r = cl_api.get(f"{BASE}/clients/{client.id}/consent", headers=h).json()
    assert len(r["history"]) == 2 and r["current"]["allow_name"] is False
    assert any("doesn't cover using the school's name" in m for m in r["reminders"])

    future = (lagos_date(utcnow()) + timedelta(days=2)).isoformat()
    assert _consent(cl_api, h, client.id, consented_on=future).status_code == 422
    assert _consent(cl_api, h, client.id, how="Carrier pigeon").status_code == 422
    audits = [a for a in _audits(cl_db, "client.consent_recorded") if a.client_id == client.id]
    assert len(audits) == 2 and all(a.client_id == client.id for a in audits)


def test_no_consent_does_not_block_but_reminds(cl_api, cl_db, monkeypatch):
    _connect(cl_db, monkeypatch)
    _, admin_h = make_ops(cl_db, role="Admin")
    client, _ = make_client(cl_db)
    r = _create(cl_api, admin_h, client.id)
    assert r.status_code == 201, r.text
    s = r.json()
    assert s["consent_on_record"] is False and "Get the school's permission before posting" in s["reminders"][0]
    s = cl_api.post(f"{BASE}/shoutouts/{s['id']}/approve", headers=admin_h).json()
    assert s["status"] == "Approved" and s["reminders"]
    assert json.loads([a for a in _audits(cl_db, "shoutout.approved") if a.client_id == client.id][0].after)["consent_on_record"] is False
    r = cl_api.post(f"{BASE}/shoutouts/{s['id']}/publish", headers=admin_h)
    assert r.status_code == 200 and r.json()["status"] == "Published"


def test_reminders_name_parts_not_covered(cl_db):
    client, _ = make_client(cl_db, name="Palm Court Estate", segment="estate")
    c = ClientConsent(client_id=client.id, consented_by="Mr Chidi Eze", consented_on=lagos_date(utcnow()),
                      allow_name=True, allow_logo=False, allow_quote=True, allow_photo=False)
    assert shoutouts.reminders(client, c) == []
    msgs = shoutouts.reminders(client, c, uses_logo=True, has_quote=True, uses_photo=True)
    assert any("estate's logo" in m for m in msgs) and any("photo" in m for m in msgs)
    assert not any("quote" in m for m in msgs) and msgs[-1] == "Check with the estate before posting."


def test_workflow_needs_a_human_approve_then_publishes_through_facebook(cl_api, cl_db, monkeypatch):
    fake = _connect(cl_db, monkeypatch)
    _, ops_h = make_ops(cl_db, role="Ops")
    _, admin_h = make_ops(cl_db, role="Admin")
    client, _ = make_client(cl_db)
    _consent(cl_api, ops_h, client.id, allow_logo=True)

    # a draft without an image can't be approved yet
    s = _create(cl_api, ops_h, client.id, image=False, ai_assisted="true", quote="Parents love it.").json()
    assert s["status"] == "Draft" and s["ai_assisted"] and s["can_approve"] is False
    assert any("doesn't cover quotes" in m for m in s["reminders"])
    assert cl_api.post(f"{BASE}/shoutouts/{s['id']}/approve", headers=admin_h).status_code == 422
    # nothing goes out before Approve
    assert cl_api.post(f"{BASE}/shoutouts/{s['id']}/publish", headers=admin_h).status_code == 409
    assert cl_api.get(f"{BASE}/shoutouts/{s['id']}/pack.zip", headers=admin_h).status_code == 409

    r = cl_api.put(f"{BASE}/shoutouts/{s['id']}", headers=ops_h,
                   data={"body": s["body"], "headline": "Welcome!", "caption": "Welcome, Greenfield School! 🎉",
                         "uses_logo": "true"}, files={"image": ("share.png", PNG, "image/png")})
    s = r.json()
    assert r.status_code == 200 and s["has_image"] and s["ai_assisted"]  # stays marked AI-assisted
    # Ops can't approve while Facebook posts need approval (the default)
    assert cl_api.post(f"{BASE}/shoutouts/{s['id']}/approve", headers=ops_h).status_code == 403
    s = cl_api.post(f"{BASE}/shoutouts/{s['id']}/approve", headers=admin_h).json()
    assert s["status"] == "Approved" and s["approved_by"] == "Olu Ops" and s["can_download"]
    assert not [c for c in fake.calls if c[1].endswith("/feed")]  # Approve doesn't post

    # editing an approved shoutout sends it back for approval
    s = cl_api.put(f"{BASE}/shoutouts/{s['id']}", headers=ops_h,
                   data={"body": s["body"], "headline": "Welcome!", "caption": "Welcome aboard, Greenfield School!"}).json()
    assert s["status"] == "Draft" and s["approved_by"] is None and s["has_image"]
    s = cl_api.post(f"{BASE}/shoutouts/{s['id']}/approve", headers=admin_h).json()

    assert cl_api.post(f"{BASE}/shoutouts/{s['id']}/publish", headers=ops_h).status_code == 403
    r = cl_api.post(f"{BASE}/shoutouts/{s['id']}/publish", headers=admin_h)
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["status"] == "Published" and s["facebook"]["status"] == "Published"
    assert s["facebook"]["permalink"] == "https://facebook.com/123/posts/456"
    feed = [c for c in fake.calls if c[1].endswith("/feed")][0]
    assert feed[2]["message"] == "Welcome aboard, Greenfield School!" and feed[2]["attached_media"]
    fb = cl_db.execute(select(FbPost)).scalar_one()
    sh = cl_db.get(Shoutout, s["id"])
    assert fb.image_key != sh.image_key and fb.approved_by == sh.approved_by
    # it shows in the Facebook tab like any other post, and can't be edited or published again
    posts = cl_api.get(f"{BASE}/facebook/posts", headers=admin_h).json()["posts"]
    assert [p["id"] for p in posts] == [fb.id]
    assert cl_api.post(f"{BASE}/shoutouts/{s['id']}/publish", headers=admin_h).status_code == 409
    assert cl_api.put(f"{BASE}/shoutouts/{s['id']}", headers=admin_h, data={"body": "x"}).status_code == 409
    for action in ("shoutout.created", "shoutout.approved", "shoutout.published"):
        assert _audits(cl_db, action), action


def test_ops_can_approve_when_facebook_approval_is_off(cl_api, cl_db, monkeypatch):
    _connect(cl_db, monkeypatch)
    settings_store.set_value(cl_db, "facebook_posts_need_approval", False)
    _, ops_h = make_ops(cl_db, role="Ops")
    client, _ = make_client(cl_db)
    s = _create(cl_api, ops_h, client.id).json()
    assert s["can_approve"]
    assert cl_api.post(f"{BASE}/shoutouts/{s['id']}/approve", headers=ops_h).json()["status"] == "Approved"
    assert cl_api.post(f"{BASE}/shoutouts/{s['id']}/publish", headers=ops_h).json()["status"] == "Published"


def test_refuses_debtor_names_and_personal_phone_numbers(cl_api, cl_db):
    _, h = make_ops(cl_db, role="Admin")
    client, _ = make_client(cl_db)
    make_account(cl_db, client, name="Adaeze Okafor", phone="+2348035551234")
    for field, text in [("body", "Thanks to Okafor Adaeze and the school!"), ("caption", "Call 0803 555 1234"),
                        ("quote", "Adaeze Okafor says hi"), ("headline", "Adaeze Okafor"),
                        ("caption", "Call Mrs Bello on 0809 111 2222 to enrol")]:
        r = _create(cl_api, h, client.id, **{field: text})
        assert r.status_code == 422, (field, text)
        assert "Adaeze" not in r.text and "555" not in r.text and "111" not in r.text
    assert "personal phone number" in _create(cl_api, h, client.id, caption="WhatsApp +234 809 111 2222").text
    # Waterline's own number and ordinary dates and figures are fine
    ok = _create(cl_api, h, client.id, caption="Since 2026-11-25. Questions? WhatsApp Waterline on +234 911 310 4482.")
    assert ok.status_code == 201, ok.text
    assert not cl_db.execute(select(Shoutout).where(Shoutout.caption.contains("0803"))).first()

    # copy that became unsafe after it was written (a new debtor) is refused at approval and download
    sid = ok.json()["id"]
    cl_db.get(Shoutout, sid).body = "Thank you Ngozi Eze"
    make_account(cl_db, client, name="Ngozi Eze", phone="+2348035559999")
    cl_db.flush()
    assert cl_api.post(f"{BASE}/shoutouts/{sid}/approve", headers=h).status_code == 422
    cl_db.get(Shoutout, sid).status = "Approved"
    cl_db.flush()
    assert cl_api.get(f"{BASE}/shoutouts/{sid}/pack.zip", headers=h).status_code == 422


def test_pack_has_image_and_caption_for_manual_whatsapp(cl_api, cl_db):
    _, h = make_ops(cl_db, role="Admin")
    client, _ = make_client(cl_db, name="Palm Court Estate", segment="estate")
    s = _create(cl_api, h, client.id, caption="Welcome, Palm Court Estate!").json()
    cl_api.post(f"{BASE}/shoutouts/{s['id']}/approve", headers=h)
    r = cl_api.get(f"{BASE}/shoutouts/{s['id']}/pack.zip", headers=h)
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert "waterline-shoutout-palm-court-estate.zip" in r.headers["content-disposition"]
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert sorted(z.namelist()) == ["caption.txt", "how-to-post.txt", "palm-court-estate-shoutout.png"]
    assert z.read("palm-court-estate-shoutout.png") == PNG
    assert z.read("caption.txt").decode().strip() == "Welcome, Palm Court Estate!"
    how = z.read("how-to-post.txt").decode()
    assert "WhatsApp Status" in how and "Channel" in how and "can't post to Status or Channels" in how
    assert "permission" in how
    assert cl_db.get(Shoutout, s["id"]).pack_downloaded_at is not None
    assert _audits(cl_db, "shoutout.pack_downloaded")


def test_page_not_connected_still_allows_the_pack(cl_api, cl_db):
    _, h = make_ops(cl_db, role="Admin")
    client, _ = make_client(cl_db)
    s = _create(cl_api, h, client.id).json()
    cl_api.post(f"{BASE}/shoutouts/{s['id']}/approve", headers=h)
    r = cl_api.post(f"{BASE}/shoutouts/{s['id']}/publish", headers=h)
    assert r.status_code == 409 and "download the pack" in r.text
    assert cl_api.get(f"{BASE}/shoutouts/{s['id']}/pack.zip", headers=h).status_code == 200


def test_facebook_failure_is_kept_and_retry_reuses_the_post(cl_api, cl_db, monkeypatch):
    fake = _connect(cl_db, monkeypatch)
    _, h = make_ops(cl_db, role="Admin")
    client, _ = make_client(cl_db)
    s = _create(cl_api, h, client.id).json()
    cl_api.post(f"{BASE}/shoutouts/{s['id']}/approve", headers=h)
    fake.fail = "/feed"
    r = cl_api.post(f"{BASE}/shoutouts/{s['id']}/publish", headers=h)
    assert r.status_code == 502
    s = cl_api.get(f"{BASE}/clients/{client.id}/shoutouts", headers=h).json()["shoutouts"][0]
    assert s["status"] == "Failed" and "Something went wrong" in s["error"] and s["can_publish"]
    fake.fail = None
    assert cl_api.post(f"{BASE}/shoutouts/{s['id']}/publish", headers=h).json()["status"] == "Published"
    posts = cl_db.execute(select(FbPost)).scalars().all()
    assert len(posts) == 1 and posts[0].status == "Published"


def test_history_on_client_and_eligible_clients_only(cl_api, cl_db):
    _, h = make_ops(cl_db, role="Ops")
    a, _ = make_client(cl_db, name="Greenfield School")
    b, _ = make_client(cl_db, name="Palm Court Estate", segment="estate")
    pending, _ = make_client(cl_db, name="Not Yet School", status=ClientStatus.PENDING)
    lender, _ = make_client(cl_db, name="Some MFB", segment="lender")
    _create(cl_api, h, a.id)
    _create(cl_api, h, b.id, body="Welcome, Palm Court Estate!", headline="", caption="")
    for c in (pending, lender):
        assert _create(cl_api, h, c.id).status_code == 404
    hist = cl_api.get(f"{BASE}/clients/{a.id}/shoutouts", headers=h).json()
    assert [s["client_name"] for s in hist["shoutouts"]] == ["Greenfield School"] and hist["reminders"]
    d = cl_api.get(f"{BASE}/shoutouts", headers=h).json()
    names = {c["name"] for c in d["clients"]}
    assert {"Greenfield School", "Palm Court Estate"} <= names and not names & {"Not Yet School", "Some MFB"}
    assert len([s for s in d["shoutouts"] if s["client_id"] in (a.id, b.id)]) == 2
    assert d["can_approve"] is False and d["need_approval"] is True
    assert set(d["links"]) == {"school", "estate"}


def test_delete_only_before_publishing(cl_api, cl_db):
    _, h = make_ops(cl_db, role="Ops")
    _, other_h = make_ops(cl_db, role="Ops")
    client, _ = make_client(cl_db)
    s = _create(cl_api, h, client.id).json()
    assert cl_api.delete(f"{BASE}/shoutouts/{s['id']}", headers=other_h).status_code == 409
    assert cl_api.delete(f"{BASE}/shoutouts/{s['id']}", headers=h).status_code == 200
    assert cl_db.get(Shoutout, s["id"]) is None
