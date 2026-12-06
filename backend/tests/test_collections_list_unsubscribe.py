"""List-Unsubscribe on debtor outreach email: the signed one-click link and
mailto are added only to outreach (never to transactional mail), GET is a
confirm page that changes nothing, and POST opts the debtor out like STOP."""

from datetime import timedelta

import pytest
from sqlalchemy import select, text

from app.collections import audit, crypto, emailer, outreach, service
from app.collections.models import EmailMessage, OutreachItem
from tests.collections_factory import a_weekday, make_account, make_client, wat
from tests.conftest import requires_db

MON = a_weekday()
URL = "https://api.example.test/collections/d/unsubscribe/acc-1/abc"
CFG = {"from": "Waterline Collections <collections@waterline.ng>"}


# ---------------------------------------------------------------- no database


def test_build_message_with_url_has_both_headers():
    msg = emailer.build_message(CFG, "ada@example.com", "Hi", "hello", message_id="<x@waterline.ng>",
                                list_unsubscribe=URL)
    assert msg["List-Unsubscribe"] == f"<{URL}>, <mailto:collections@waterline.ng?subject=unsubscribe>"
    assert msg["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"


def test_build_message_without_url_has_neither_header():
    msg = emailer.build_message(CFG, "ada@example.com", "Hi", "hello", message_id="<x@waterline.ng>")
    assert msg["List-Unsubscribe"] is None and msg["List-Unsubscribe-Post"] is None


def test_unsubscribe_sig_is_bound_to_the_account():
    sig = crypto.unsubscribe_sig("acc-1")
    assert crypto.verify_unsubscribe_sig("acc-1", sig)
    assert not crypto.verify_unsubscribe_sig("acc-2", sig)
    assert not crypto.verify_unsubscribe_sig("acc-1", sig[:-1] + ("0" if sig[-1] != "0" else "1"))
    assert not crypto.verify_unsubscribe_sig("acc-1", "")
    assert crypto.unsubscribe_sig("acc-1") == sig  # stable: no expiry, old emails keep working


# ---------------------------------------------------------------- with database


def _capture(monkeypatch) -> list:
    sent = []
    monkeypatch.setattr(emailer.mailbox, "sending_config", lambda db: {"smtp_host": "smtp.test"})
    monkeypatch.setattr(emailer, "_deliver", lambda cfg, to, subject, body, **kw: sent.append((to, subject, kw)))
    return sent


def _queued(db, account):
    return db.execute(
        select(OutreachItem).where(OutreachItem.account_id == account.id, OutreachItem.status == "Queued")
    ).scalars().all()


def _path(account) -> str:
    return f"/collections/d/unsubscribe/{account.id}/{crypto.unsubscribe_sig(account.id)}"


@requires_db
def test_outreach_email_carries_list_unsubscribe_and_transactional_does_not(cl_db, monkeypatch):
    sent = _capture(monkeypatch)
    client, _ = make_client(cl_db)
    account = make_account(cl_db, client, email="ada@example.com")
    outreach.build_queue(cl_db, wat(MON, 8))
    [item] = _queued(cl_db, account)
    outreach.skip(cl_db, item, "Not on WhatsApp", None, audit.SYSTEM, now=wat(MON, 9))
    assert item.channel == "Email"
    [(to, _, kw)] = [s for s in sent if s[0] == "ada@example.com"]
    url = outreach.unsubscribe_url(account)
    assert kw["list_unsubscribe"] == url
    assert url.endswith(f"/collections/d/unsubscribe/{account.id}/{crypto.unsubscribe_sig(account.id)}")

    sent.clear()
    monkeypatch.setattr(service, "_ops_address", lambda: "ops@example.com")
    service.notify_ops(cl_db, "Client flagged", "x", "ops_client_flagged")
    emailer.send(cl_db, "tosin@example.com", "Expense paid", "paid", kind="expense_paid")
    service.notify_client(cl_db, client.id, "Proof of payment to confirm", "x", "client_proof_submitted")
    assert sent and all("list_unsubscribe" not in kw for _, _, kw in sent)


@requires_db
def test_post_unsubscribes_and_is_idempotent(cl_api, cl_db):
    client, _ = make_client(cl_db)
    account = make_account(cl_db, client, email="ada@example.com")
    r = cl_api.post(_path(account), data={"List-Unsubscribe": "One-Click"})
    assert r.status_code == 200 and "You're unsubscribed" in r.text
    cl_db.refresh(account)
    first = account.opted_out_at
    assert first is not None
    r = cl_api.post(_path(account), data={"List-Unsubscribe": "One-Click"})
    assert r.status_code == 200 and "You're unsubscribed" in r.text
    cl_db.refresh(account)
    assert account.opted_out_at == first
    # body is optional: the signed path is the authorisation
    other = make_account(cl_db, client, phone="+2348039999999")
    assert cl_api.post(_path(other)).status_code == 200
    cl_db.refresh(other)
    assert other.opted_out_at is not None


@requires_db
def test_get_is_a_confirm_page_and_changes_nothing(cl_api, cl_db):
    client, _ = make_client(cl_db)
    account = make_account(cl_db, client)
    r = cl_api.get(_path(account))
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert "Stop messages?" in r.text and '<form method="post"' in r.text
    assert 'name="List-Unsubscribe" value="One-Click"' in r.text
    assert "noindex" in r.text and "noindex" in r.headers["x-robots-tag"]
    cl_db.refresh(account)
    assert account.opted_out_at is None
    cl_api.post(_path(account))
    r = cl_api.get(_path(account))
    assert r.status_code == 200 and "You're unsubscribed" in r.text and "<form" not in r.text


@requires_db
@pytest.mark.parametrize("method", ["get", "post"])
def test_bad_signature_or_unknown_account_is_404(cl_api, cl_db, method):
    client, _ = make_client(cl_db)
    account = make_account(cl_db, client)
    other = make_account(cl_db, client, phone="+2348038888888")
    call = getattr(cl_api, method)
    assert call(f"/collections/d/unsubscribe/{account.id}/{'0' * 64}").status_code == 404
    assert call(f"/collections/d/unsubscribe/{account.id}/{crypto.unsubscribe_sig(other.id)}").status_code == 404
    assert call(f"/collections/d/unsubscribe/nope/{crypto.unsubscribe_sig('nope')}").status_code == 404
    cl_db.refresh(account)
    assert account.opted_out_at is None


@requires_db
def test_unsubscribed_account_gets_no_further_outreach(cl_api, cl_db, monkeypatch):
    sent = _capture(monkeypatch)
    client, _ = make_client(cl_db)
    account = make_account(cl_db, client, email="ada@example.com")
    outreach.build_queue(cl_db, wat(MON, 8))
    [item] = _queued(cl_db, account)
    assert cl_api.post(_path(account), data={"List-Unsubscribe": "One-Click"}).status_code == 200
    cl_db.refresh(account)
    cl_db.refresh(item)
    assert item.status == "Skipped" and item.skip_reason == "Opted out"
    assert outreach.contactable(account, client) == "opted out"
    outreach.build_queue(cl_db, wat(MON + timedelta(days=1), 8))
    assert _queued(cl_db, account) == []
    assert not [s for s in sent if s[0] == "ada@example.com"]
    rows = cl_db.execute(select(EmailMessage).where(EmailMessage.account_id == account.id,
                                                   EmailMessage.kind == "debtor_outreach")).scalars().all()
    assert rows == []
    via = cl_db.execute(
        text("SELECT after FROM cl_audit_log WHERE entity_id = :i AND action = 'account.opted_out'"),
        {"i": account.id},
    ).scalar_one()
    assert "email unsubscribe" in str(via)
