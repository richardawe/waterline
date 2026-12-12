"""Download capture for the free School Fee Tracker (/fee-tracker/).

Before the offline copy or starter pack downloads, the page asks for an email
(nothing else) and posts it here with which file was chosen. Ops see every
download in the console (Leads → Fee tracker downloads). These tests cover
validation, what is stored (encrypted email, file, time), repeat downloads,
and that the ops list is ops-only.
"""

from datetime import timedelta

import pytest
from sqlalchemy import delete, select, text

from app.collections.crypto import blind_index
from app.collections.models import FeeTrackerDownload
from tests.collections_factory import make_ops
from tests.conftest import requires_db

pytestmark = requires_db

URL = "/collections/public/fee-tracker/downloads"


@pytest.fixture(autouse=True)
def _empty_table(cl_db):
    """Start from no downloads (inside the test's transaction, rolled back afterwards)."""
    cl_db.execute(delete(FeeTrackerDownload))
    cl_db.flush()


def _rows(db):
    return db.execute(select(FeeTrackerDownload).order_by(FeeTrackerDownload.created_at)).scalars().all()


def test_records_email_file_and_time(cl_api, cl_db):
    r = cl_api.post(URL, json={"email": "  Bursar@Brightfuture.SCH.ng ", "file": "html"})
    assert r.status_code == 201, r.text
    assert r.json() == {"ok": True, "returning": False, "recorded": True}
    [row] = _rows(cl_db)
    assert row.email == "bursar@brightfuture.sch.ng"
    assert row.file == "html"
    assert row.created_at is not None
    assert row.email_index == blind_index("bursar@brightfuture.sch.ng")
    # the address is encrypted at rest, not stored in plain text
    raw = cl_db.execute(text("SELECT email FROM cl_fee_tracker_download WHERE id = :i"), {"i": row.id}).scalar_one()
    assert "bursar@" not in raw


def test_zip_download_is_recorded_as_zip(cl_api, cl_db):
    assert cl_api.post(URL, json={"email": "head@school.ng", "file": "zip"}).status_code == 201
    assert [r.file for r in _rows(cl_db)] == ["zip"]


@pytest.mark.parametrize("email", ["", "not-an-email", "a@b", "two words@school.ng", "x" * 250 + "@school.ng"])
def test_rejects_a_bad_email(cl_api, cl_db, email):
    r = cl_api.post(URL, json={"email": email, "file": "html"})
    assert r.status_code == 422
    assert _rows(cl_db) == []


def test_bad_email_says_so_for_the_page(cl_api):
    r = cl_api.post(URL, json={"email": "nope", "file": "html"})
    assert r.json()["detail"]["message"] == "Enter a valid email address."
    assert r.json()["detail"]["fields"]["email"]


@pytest.mark.parametrize("body", [{"email": "a@school.ng", "file": "exe"}, {"email": "a@school.ng"}, {"file": "html"}])
def test_rejects_an_unknown_file_or_missing_field(cl_api, cl_db, body):
    assert cl_api.post(URL, json=body).status_code == 422
    assert _rows(cl_db) == []


def test_only_the_email_is_taken(cl_api, cl_db):
    r = cl_api.post(URL, json={"email": "a@school.ng", "file": "html", "school_name": "Bright Future", "phone": "08031234567"})
    assert r.status_code == 201
    cols = {c.name for c in FeeTrackerDownload.__table__.columns}
    assert cols == {"id", "email", "email_index", "file", "created_at", "updated_at"}


def test_same_email_and_file_again_soon_is_one_download(cl_api, cl_db):
    assert cl_api.post(URL, json={"email": "a@school.ng", "file": "html"}).status_code == 201
    again = cl_api.post(URL, json={"email": "A@School.ng", "file": "html"})
    assert again.status_code == 200
    assert again.json() == {"ok": True, "returning": True, "recorded": False}
    assert len(_rows(cl_db)) == 1


def test_same_email_other_file_or_later_is_a_new_download(cl_api, cl_db):
    assert cl_api.post(URL, json={"email": "a@school.ng", "file": "html"}).status_code == 201
    other = cl_api.post(URL, json={"email": "a@school.ng", "file": "zip"})
    assert other.status_code == 201 and other.json()["returning"] is True
    # an hour later the same file counts again
    for row in _rows(cl_db):
        row.created_at = row.created_at - timedelta(hours=1)
    cl_db.flush()
    later = cl_api.post(URL, json={"email": "a@school.ng", "file": "html"})
    assert later.status_code == 201 and later.json() == {"ok": True, "returning": True, "recorded": True}
    assert sorted(r.file for r in _rows(cl_db)) == ["html", "html", "zip"]


def test_different_emails_are_separate(cl_api, cl_db):
    for e in ("a@school.ng", "b@school.ng"):
        assert cl_api.post(URL, json={"email": e, "file": "html"}).json()["returning"] is False
    assert len(_rows(cl_db)) == 2


def test_rate_limited(cl_api):
    codes = [cl_api.post(URL, json={"email": f"p{i}@school.ng", "file": "html"}).status_code for i in range(21)]
    assert codes[:20] == [201] * 20 and codes[20] == 429


def test_ops_see_every_download(cl_api, cl_db):
    cl_api.post(URL, json={"email": "a@school.ng", "file": "html"})
    cl_api.post(URL, json={"email": "a@school.ng", "file": "zip"})
    cl_api.post(URL, json={"email": "b@school.ng", "file": "zip"})
    _, headers = make_ops(cl_db, role="Ops")
    r = cl_api.get("/collections/ops/fee-tracker-downloads", headers=headers)
    assert r.status_code == 200, r.text
    d = r.json()
    assert (d["total"], d["unique_emails"], d["html"], d["zip"], d["last_7_days"]) == (3, 2, 1, 2, 3)
    assert sorted((x["email"], x["file"]) for x in d["downloads"]) == [
        ("a@school.ng", "html"), ("a@school.ng", "zip"), ("b@school.ng", "zip")]
    assert sum(x["returning"] for x in d["downloads"]) == 1
    assert all(x["created_at"] for x in d["downloads"])
    assert cl_api.get("/collections/ops/overview", headers=headers).json()["fee_tracker_downloads_7d"] == 3


def test_ops_list_needs_an_ops_login(cl_api):
    assert cl_api.get("/collections/ops/fee-tracker-downloads").status_code == 401
