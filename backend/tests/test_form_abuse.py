"""Abuse protection on the public forms that email a typed-in address:
sign-up (verification email), resend verification and forgot password.

Each protection is checked by counting the emails actually written to
cl_email for the address: a blocked request must add none, and the visitor
must get the same answer either way."""

import logging
import struct
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from app.collections import crypto, email_check, form_guard
from app.collections.models import (
    AuthToken,
    Client,
    ClientUser,
    EmailMessage,
    EmailSendLog,
    InboundMessage,
    Prospect,
)
from app.collections.timeutil import utcnow
from tests.collections_factory import make_client
from tests.conftest import requires_db

SIGNUP = "/collections/public/signup"
RESEND = "/collections/public/resend-verification"
FORGOT = "/collections/public/forgot-password"


def _payload(email="amaka@brightfuture.example", **overrides):
    body = {
        "segment": "school", "business_name": "Bright Future Academy", "business_type": "Secondary school",
        "contact_name": "Amaka Obi", "role": "Bursar", "email": email, "phone": "0803 123 4567", "state": "Lagos",
        "city": "Yaba", "bank_name": "Access Bank", "account_number": "0123456789",
        "account_name": "Bright Future Academy Ltd", "password": "school-fees-2026", "accept_terms": True,
        "accept_dpa": True, "accept_privacy": True,
    }
    body.update(overrides)
    return body


def _sent(db, email: str, kind: str) -> int:
    return db.execute(select(func.count(EmailMessage.id)).where(
        EmailMessage.to_index == crypto.blind_index(email), EmailMessage.kind == kind)).scalar_one()


def _accounts(db, email: str) -> int:
    return db.execute(select(func.count(ClientUser.id)).where(
        ClientUser.email_index == crypto.blind_index(email))).scalar_one()


def _unverified_user(db, email: str) -> ClientUser:
    _, user = make_client(db, name="Unverified School", email=email)
    user.email_verified_at = None
    db.flush()
    return user


def _fill_hourly_cap(db, form: str, n: int = 30) -> None:
    for i in range(n):
        db.add(EmailSendLog(form=form, email_index=crypto.blind_index(f"someone{i}@elsewhere.example"),
                            created_at=utcnow() - timedelta(minutes=5)))
    db.flush()


@pytest.fixture()
def turnstile_on(monkeypatch):
    """Turnstile configured; tokens "good-token" pass, anything else fails."""
    from app.config import get_settings

    monkeypatch.setenv("TURNSTILE_SITE_KEY", "test-site-key")
    monkeypatch.setenv("TURNSTILE_SECRET_KEY", "test-secret-value")
    get_settings.cache_clear()
    calls = []

    def fake_siteverify(secret, token):
        calls.append(token)
        return {"success": token == "good-token"}

    monkeypatch.setattr(form_guard, "_siteverify", fake_siteverify)
    yield calls
    get_settings.cache_clear()


# ---------------------------------------------------------------- the normal path still works


@requires_db
def test_normal_signup_sends_exactly_one_verification_email(cl_api, cl_db, turnstile_on):
    email = "amaka@brightfuture.example"
    r = cl_api.post(SIGNUP, json=_payload(email, turnstile_token="good-token"))
    assert r.status_code == 201, r.text
    assert _sent(cl_db, email, "client_verify_email") == 1
    assert _accounts(cl_db, email) == 1
    assert turnstile_on == ["good-token"]
    assert cl_db.execute(select(func.count(EmailSendLog.id)).where(
        EmailSendLog.form == "signup", EmailSendLog.email_index == crypto.blind_index(email))).scalar_one() == 1


@requires_db
def test_normal_resend_and_forgot_each_send_one_email(cl_api, cl_db, turnstile_on):
    unverified = "new.bursar@school.example"
    _unverified_user(cl_db, unverified)
    _, verified = make_client(cl_db, name="Verified School", email="head@verified.example")
    r1 = cl_api.post(RESEND, json={"email": unverified, "turnstile_token": "good-token"})
    r2 = cl_api.post(FORGOT, json={"email": verified.email, "turnstile_token": "good-token"})
    assert r1.status_code == r2.status_code == 200
    assert _sent(cl_db, unverified, "client_verify_email") == 1
    assert _sent(cl_db, verified.email, "client_reset_password") == 1


# ---------------------------------------------------------------- 1. Turnstile


@requires_db
@pytest.mark.parametrize("token", [None, "", "forged-token"])
def test_signup_without_a_valid_token_stores_and_sends_nothing(cl_api, cl_db, turnstile_on, token):
    email = "victim@stranger.example"
    good = cl_api.post(SIGNUP, json=_payload("real@person.example", turnstile_token="good-token"))
    r = cl_api.post(SIGNUP, json=_payload(email, business_name="Bot Academy", turnstile_token=token))
    assert r.status_code == good.status_code == 201
    assert r.json() == good.json()  # same answer as a real sign-up
    assert _sent(cl_db, email, "client_verify_email") == 0
    assert _accounts(cl_db, email) == 0
    assert cl_db.execute(select(Client).where(Client.business_name == "Bot Academy")).first() is None


@requires_db
def test_resend_and_forgot_without_a_valid_token_send_nothing(cl_api, cl_db, turnstile_on):
    email = "pending@school.example"
    _unverified_user(cl_db, email)
    tokens_before = cl_db.execute(select(func.count(AuthToken.id))).scalar_one()
    for token in (None, "forged-token"):
        body = {"email": email, **({"turnstile_token": token} if token else {})}
        good_resend = "If that address needs confirming"
        assert good_resend in cl_api.post(RESEND, json=body).json()["message"]
        assert "If an account exists" in cl_api.post(FORGOT, json=body).json()["message"]
    assert _sent(cl_db, email, "client_verify_email") == 0
    assert _sent(cl_db, email, "client_reset_password") == 0
    assert cl_db.execute(select(func.count(AuthToken.id))).scalar_one() == tokens_before  # nothing stored


@requires_db
def test_turnstile_unconfigured_skips_check_with_one_warning(cl_api, cl_db, caplog):
    caplog.set_level(logging.WARNING, logger="app.collections.form_guard")
    cl_api.post(SIGNUP, json=_payload("one@first.example"))
    cl_api.post(SIGNUP, json=_payload("two@second.example", business_name="Second Academy"))
    assert _sent(cl_db, "one@first.example", "client_verify_email") == 1
    assert _sent(cl_db, "two@second.example", "client_verify_email") == 1
    warnings = [r for r in caplog.records if "Turnstile not configured" in r.getMessage()]
    assert len(warnings) == 1
    assert cl_api.get("/collections/public/config").json()["turnstile_site_key"] is None


@requires_db
def test_site_key_is_published_only_when_both_keys_are_set(cl_api, turnstile_on):
    assert cl_api.get("/collections/public/config").json()["turnstile_site_key"] == "test-site-key"


def test_turnstile_fails_closed_when_cloudflare_is_unreachable(monkeypatch):
    from app.config import get_settings

    monkeypatch.setenv("TURNSTILE_SITE_KEY", "k")
    monkeypatch.setenv("TURNSTILE_SECRET_KEY", "s")
    get_settings.cache_clear()

    def boom(secret, token):
        raise OSError("network down")

    monkeypatch.setattr(form_guard, "_siteverify", boom)
    try:
        assert form_guard.turnstile_ok("some-token") is False
    finally:
        get_settings.cache_clear()


# ---------------------------------------------------------------- 2. one email per address per day


@requires_db
def test_repeat_resend_within_a_day_sends_nothing(cl_api, cl_db):
    email = "pending@school.example"
    _unverified_user(cl_db, email)
    answers = {cl_api.post(RESEND, json={"email": email}).json()["message"] for _ in range(3)}
    assert len(answers) == 1
    assert _sent(cl_db, email, "client_verify_email") == 1


@requires_db
def test_repeat_forgot_within_a_day_sends_nothing(cl_api, cl_db):
    _, user = make_client(cl_db, name="Forgetful School", email="forgetful@school.example")
    answers = {cl_api.post(FORGOT, json={"email": user.email}).json()["message"] for _ in range(3)}
    assert len(answers) == 1
    assert _sent(cl_db, user.email, "client_reset_password") == 1


@requires_db
def test_forgot_sends_again_after_a_day(cl_api, cl_db):
    _, user = make_client(cl_db, name="Next Day School", email="nextday@school.example")
    cl_db.add(EmailSendLog(form="forgot_password", email_index=crypto.blind_index(user.email),
                           created_at=utcnow() - timedelta(hours=25)))
    cl_db.flush()
    cl_api.post(FORGOT, json={"email": user.email})
    assert _sent(cl_db, user.email, "client_reset_password") == 1


@requires_db
def test_repeat_signup_for_the_same_address_never_resends_or_leaks(cl_api, cl_db):
    email = "amaka@brightfuture.example"
    first = cl_api.post(SIGNUP, json=_payload(email))
    again = cl_api.post(SIGNUP, json=_payload(email, business_name="Someone Else"))
    assert first.status_code == again.status_code == 201
    assert first.json() == again.json()  # no "already exists": the answer doesn't reveal the account
    assert _sent(cl_db, email, "client_verify_email") == 1
    assert _accounts(cl_db, email) == 1


@requires_db
def test_unknown_and_known_addresses_get_the_same_answers(cl_api, cl_db):
    _, user = make_client(cl_db, name="Known School", email="known@school.example")
    for path in (RESEND, FORGOT):
        known = cl_api.post(path, json={"email": user.email})
        unknown = cl_api.post(path, json={"email": "nobody@nowhere.example"})
        assert (known.status_code, known.json()) == (unknown.status_code, unknown.json())
    assert _sent(cl_db, "nobody@nowhere.example", "client_reset_password") == 0


# ---------------------------------------------------------------- 3. site-wide hourly cap


@requires_db
def test_signup_over_the_hourly_cap_stores_and_sends_nothing(cl_api, cl_db, caplog):
    _fill_hourly_cap(cl_db, "signup")  # 30 sign-up emails already this hour
    caplog.set_level(logging.WARNING, logger="app.collections.form_guard")
    email = "thirty.first@school.example"
    r = cl_api.post(SIGNUP, json=_payload(email))
    assert r.status_code == 201
    assert "Check your email" in r.json()["message"]
    assert _sent(cl_db, email, "client_verify_email") == 0
    assert _accounts(cl_db, email) == 0
    cl_api.post(SIGNUP, json=_payload("thirty.second@school.example"))
    assert len([r for r in caplog.records if "hourly email cap" in r.getMessage()]) == 1  # one log line


@requires_db
def test_resend_and_forgot_over_the_hourly_cap_send_nothing(cl_api, cl_db):
    _fill_hourly_cap(cl_db, "resend_verification")
    _fill_hourly_cap(cl_db, "forgot_password")
    pending = "pending@school.example"
    _unverified_user(cl_db, pending)
    _, verified = make_client(cl_db, name="Verified School", email="head@verified.example")
    assert "If that address" in cl_api.post(RESEND, json={"email": pending}).json()["message"]
    assert "If an account exists" in cl_api.post(FORGOT, json={"email": verified.email}).json()["message"]
    assert _sent(cl_db, pending, "client_verify_email") == 0
    assert _sent(cl_db, verified.email, "client_reset_password") == 0


@requires_db
def test_sends_older_than_an_hour_do_not_count_toward_the_cap(cl_api, cl_db):
    for i in range(30):
        cl_db.add(EmailSendLog(form="signup", email_index=crypto.blind_index(f"old{i}@x.example"),
                               created_at=utcnow() - timedelta(minutes=61)))
    cl_db.flush()
    cl_api.post(SIGNUP, json=_payload("fresh@school.example"))
    assert _sent(cl_db, "fresh@school.example", "client_verify_email") == 1


@requires_db
def test_hourly_cap_comes_from_config(cl_api, cl_db, monkeypatch):
    from app.config import get_settings

    monkeypatch.setenv("COLLECTIONS_FORM_EMAIL_HOURLY_CAP", "2")
    get_settings.cache_clear()
    try:
        _fill_hourly_cap(cl_db, "signup", n=2)
        cl_api.post(SIGNUP, json=_payload("third@school.example"))
        assert _sent(cl_db, "third@school.example", "client_verify_email") == 0
    finally:
        get_settings.cache_clear()


# ---------------------------------------------------------------- 4. address check


@requires_db
@pytest.mark.parametrize("email", ["someone@mailinator.com", "x@sub.yopmail.com", "no-mx@deadmail.example"])
def test_signup_with_an_undeliverable_address_is_refused_and_sends_nothing(cl_api, cl_db, monkeypatch, email):
    monkeypatch.setattr(email_check, "has_mail_server", lambda domain: domain != "deadmail.example")
    r = cl_api.post(SIGNUP, json=_payload(email))
    assert r.status_code == 422
    assert "email" in r.json()["detail"]["fields"]
    assert _sent(cl_db, email, "client_verify_email") == 0
    assert _accounts(cl_db, email) == 0


@requires_db
def test_forgot_to_an_address_whose_domain_stopped_taking_mail_sends_nothing(cl_api, cl_db, monkeypatch):
    _, user = make_client(cl_db, name="Old Domain School", email="bursar@gone.example")
    monkeypatch.setattr(email_check, "has_mail_server", lambda domain: False)
    r = cl_api.post(FORGOT, json={"email": user.email})
    assert r.status_code == 200 and "If an account exists" in r.json()["message"]
    assert _sent(cl_db, user.email, "client_reset_password") == 0


def test_syntax_and_disposable_checks():
    assert email_check.syntax_ok("ade@school.com.ng")
    for bad in ("", "no-at-sign", "a@b", "a..b@c.com", ".a@b.com", "a@-b.com", "a@b.com-", "x" * 65 + "@b.com"):
        assert not email_check.syntax_ok(bad), bad
    assert email_check.is_disposable("mailinator.com")
    assert email_check.is_disposable("abc.guerrillamail.com")
    assert not email_check.is_disposable("gmail.com")
    assert email_check.problem("bad@@x.com") == "syntax"
    assert email_check.problem("a@yopmail.com") == "disposable"


def _dns_answer(qid: int, rcode: int, mx: list[tuple[int, bytes]]) -> bytes:
    """A hand-built DNS response for example.org with the given MX records
    (preference, encoded exchange name; the name may be a compression pointer)."""
    qname = b"\x07example\x03org\x00"
    out = struct.pack(">HHHHHH", qid, 0x8180 | rcode, 1, len(mx), 0, 0) + qname + struct.pack(">HH", 15, 1)
    for pref, exchange in mx:
        rdata = struct.pack(">H", pref) + exchange
        out += b"\xc0\x0c" + struct.pack(">HHIH", 15, 1, 300, len(rdata)) + rdata
    return out


def test_dns_parser_reads_mx_null_mx_and_nxdomain():
    assert email_check._parse(_dns_answer(7, 0, [(10, b"\x02mx\xc0\x0c")]), 7) == (0, ["mx.example.org"])
    assert email_check._parse(_dns_answer(7, 0, [(0, b"\x00")]), 7) == (0, ["."])
    assert email_check._parse(_dns_answer(7, 3, []), 7) == (3, [])
    with pytest.raises(email_check.DnsError):
        email_check._parse(_dns_answer(8, 0, []), 7)  # someone else's answer


@pytest.mark.parametrize("answer, expected", [
    ((0, ["mx1.example.org"]), True),
    ((0, ["."]), False),  # null MX: the domain takes no mail
    ((3, []), False),  # NXDOMAIN
])
def test_has_mail_server_from_mx(monkeypatch, answer, expected):
    email_check.clear_cache()
    monkeypatch.setattr(email_check, "query_mx", lambda domain: answer)
    assert email_check.has_mail_server("example.org") is expected


def test_no_mx_falls_back_to_an_address_record(monkeypatch):
    import socket

    email_check.clear_cache()
    monkeypatch.setattr(email_check, "query_mx", lambda domain: (0, []))
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [("AF_INET", 1, 6, "", ("192.0.2.1", 25))])
    assert email_check.has_mail_server("a-only.example") is True
    email_check.clear_cache()

    def no_host(*a, **k):
        raise socket.gaierror("no address")

    monkeypatch.setattr(socket, "getaddrinfo", no_host)
    assert email_check.has_mail_server("a-only.example") is False


def test_dns_errors_mean_do_not_send(monkeypatch):
    email_check.clear_cache()

    def timeout(domain):
        raise email_check.DnsError("timed out")

    monkeypatch.setattr(email_check, "query_mx", timeout)
    assert email_check.has_mail_server("slow.example") is False
    assert email_check.problem("ade@slow.example") == "no_mail_server"
    email_check.clear_cache()


# ---------------------------------------------------------------- 5. unsubscribes, do-not-contact, bounces


@requires_db
def test_address_that_said_stop_gets_nothing(cl_api, cl_db):
    email = "stop@school.example"
    _unverified_user(cl_db, email)
    cl_db.add(InboundMessage(channel="Email", from_address=email, from_index=crypto.blind_index(email), body="STOP",
                             received_at=utcnow(), auto_action="opted_out"))
    cl_db.flush()
    r = cl_api.post(RESEND, json={"email": email})
    assert r.status_code == 200 and "If that address" in r.json()["message"]
    assert cl_api.post(FORGOT, json={"email": email}).status_code == 200
    assert _sent(cl_db, email, "client_verify_email") == 0
    assert _sent(cl_db, email, "client_reset_password") == 0


@requires_db
def test_do_not_contact_prospect_address_gets_no_signup_email(cl_api, cl_db):
    email = "office@dnc-school.example"
    cl_db.add(Prospect(segment="school", org_name="DNC School", email=email, status="Do not contact"))
    cl_db.flush()
    r = cl_api.post(SIGNUP, json=_payload(email))
    assert r.status_code == 201 and "Check your email" in r.json()["message"]
    assert _sent(cl_db, email, "client_verify_email") == 0
    assert _accounts(cl_db, email) == 0


@requires_db
def test_hard_bounced_address_gets_nothing_but_other_failures_dont_count(cl_api, cl_db):
    bounced, flaky = "gone@school.example", "flaky@school.example"
    for email in (bounced, flaky):
        _unverified_user(cl_db, email)
    cl_db.add(EmailMessage(to_address=bounced, to_index=crypto.blind_index(bounced), subject="s", body="b",
                           kind="client_verify_email", status="Failed",
                           error="{'gone@school.example': (550, b'5.1.1 User unknown')}"))
    cl_db.add(EmailMessage(to_address=flaky, to_index=crypto.blind_index(flaky), subject="s", body="b",
                           kind="client_verify_email", status="Failed",
                           error="(535, b'5.7.8 Authentication failed')"))  # our login, not their address
    cl_db.flush()
    cl_api.post(RESEND, json={"email": bounced})
    cl_api.post(RESEND, json={"email": flaky})
    assert _sent(cl_db, bounced, "client_verify_email") == 1  # just the seeded failure
    assert _sent(cl_db, flaky, "client_verify_email") == 2  # the seeded failure + the new send
