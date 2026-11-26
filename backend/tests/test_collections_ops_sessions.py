"""Ops portal session lengths: non-admin Ops users get a 30-day sliding session,
Admins keep the 12-hour one, and logout / deactivation still end it at once."""

from datetime import timedelta

import pytest

from sqlalchemy import select

from app.collections import crypto
from app.collections.auth import OPS_PERSISTENT_SESSION_TTL, OPS_SESSION_TTL
from app.collections.models import AuthSession
from app.collections.timeutil import utcnow
from tests.collections_factory import PASSWORD, make_ops, dummy_password as new_password
from tests.conftest import requires_db

pytestmark = requires_db

SLACK = timedelta(minutes=5)


def _row(db, token: str) -> AuthSession:
    return db.execute(select(AuthSession).where(AuthSession.token_hash == crypto.hash_token(token))).scalar_one()


def _login(api, user) -> dict:
    from app.collections import totp

    r = api.post("/collections/public/ops-login",
                 json={"email": user.email, "password": PASSWORD, "code": totp.code_at(user.totp_secret, __import__("time").time())})
    assert r.status_code == 200, r.text
    return r.json()


def _left(db, token: str) -> timedelta:
    return _row(db, token).expires_at - utcnow()


def test_admin_session_keeps_12_hours(cl_api, cl_db):
    admin, _ = make_ops(cl_db, role="Admin")
    body = _login(cl_api, admin)
    assert body["persistent"] is False
    left = _left(cl_db, body["token"])
    assert OPS_SESSION_TTL - SLACK < left <= OPS_SESSION_TTL
    assert left < timedelta(days=1)

    # using it does not extend it
    h = {"Authorization": f"Bearer {body['token']}"}
    before = _row(cl_db, body["token"]).expires_at
    assert cl_api.get("/collections/ops/me", headers=h).status_code == 200
    assert _row(cl_db, body["token"]).expires_at == before


def test_ops_session_lasts_30_days(cl_api, cl_db):
    ops, _ = make_ops(cl_db, role="Ops")
    body = _login(cl_api, ops)
    assert body["persistent"] is True
    left = _left(cl_db, body["token"])
    assert OPS_PERSISTENT_SESSION_TTL - SLACK < left <= OPS_PERSISTENT_SESSION_TTL
    assert left > timedelta(days=29)


def test_ops_session_survives_overnight_and_slides(cl_api, cl_db):
    ops, _ = make_ops(cl_db, role="Ops")
    token = _login(cl_api, ops)["token"]
    h = {"Authorization": f"Bearer {token}"}
    # Pretend it was issued 13 hours ago (past the old 12-hour limit) and a day has gone by.
    row = _row(cl_db, token)
    row.expires_at = utcnow() + OPS_PERSISTENT_SESSION_TTL - timedelta(days=1)
    cl_db.flush()
    assert cl_api.get("/collections/ops/me", headers=h).status_code == 200
    assert _left(cl_db, token) > OPS_PERSISTENT_SESSION_TTL - SLACK  # renewed


def test_expired_ops_session_is_rejected(cl_api, cl_db):
    ops, _ = make_ops(cl_db, role="Ops")
    token = _login(cl_api, ops)["token"]
    _row(cl_db, token).expires_at = utcnow() - timedelta(seconds=1)
    cl_db.flush()
    assert cl_api.get("/collections/ops/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_ops_logout_ends_long_session_immediately(cl_api, cl_db):
    ops, _ = make_ops(cl_db, role="Ops")
    token = _login(cl_api, ops)["token"]
    h = {"Authorization": f"Bearer {token}"}
    assert cl_api.post("/collections/ops/logout", headers=h).status_code == 200
    assert cl_api.get("/collections/ops/me", headers=h).status_code == 401


def test_deactivating_ops_user_ends_long_session(cl_api, cl_db):
    _, admin_h = make_ops(cl_db, role="Admin")
    ops, _ = make_ops(cl_db, role="Ops")
    h = {"Authorization": f"Bearer {_login(cl_api, ops)['token']}"}
    assert cl_api.put(f"/collections/ops/team/{ops.id}/active", json={"is_active": False}, headers=admin_h).status_code == 200
    assert cl_api.get("/collections/ops/me", headers=h).status_code == 401


def test_promoted_to_admin_long_session_no_longer_works(cl_api, cl_db):
    ops, _ = make_ops(cl_db, role="Ops")
    h = {"Authorization": f"Bearer {_login(cl_api, ops)['token']}"}
    ops.role = "Admin"
    cl_db.flush()
    assert cl_api.get("/collections/ops/me", headers=h).status_code == 401
    # a fresh sign-in gets the normal Admin session
    body = _login(cl_api, ops)
    assert body["persistent"] is False and _left(cl_db, body["token"]) <= OPS_SESSION_TTL


def test_client_sessions_unchanged(cl_db):
    from app.collections.auth import create_session
    from tests.collections_factory import make_client

    _, user = make_client(cl_db, email="sess@school.example")
    token = create_session(cl_db, "client", user.id, None)
    cl_db.flush()
    assert timedelta(days=7) - SLACK < _left(cl_db, token) <= timedelta(days=7)


def _change_password(api, h):
    return api.post("/collections/ops/me/password", headers=h,
                    json={"current_password": PASSWORD, "new_password": new_password()})


@pytest.mark.parametrize("role", ["Ops", "Admin"])
def test_password_change_ends_all_existing_sessions(cl_api, cl_db, role):
    user, _ = make_ops(cl_db, role=role)
    first = {"Authorization": f"Bearer {_login(cl_api, user)['token']}"}
    second = {"Authorization": f"Bearer {_login(cl_api, user)['token']}"}  # e.g. another browser
    assert cl_api.get("/collections/ops/me", headers=second).status_code == 200

    r = _change_password(cl_api, first)
    assert r.status_code == 200, r.text
    assert r.json()["persistent"] is (role == "Ops")

    # every session that existed before the change is gone, including the one used to change it
    assert cl_api.get("/collections/ops/me", headers=first).status_code == 401
    assert cl_api.get("/collections/ops/me", headers=second).status_code == 401
    assert cl_db.execute(select(AuthSession).where(AuthSession.actor_id == user.id)).scalars().all() == [
        _row(cl_db, r.json()["token"])]

    # the caller's replacement session works and keeps the role's normal length
    fresh = {"Authorization": f"Bearer {r.json()['token']}"}
    assert cl_api.get("/collections/ops/me", headers=fresh).status_code == 200
    ttl = OPS_PERSISTENT_SESSION_TTL if role == "Ops" else OPS_SESSION_TTL
    assert ttl - SLACK < _left(cl_db, r.json()["token"]) <= ttl


def test_wrong_current_password_ends_no_sessions(cl_api, cl_db):
    user, _ = make_ops(cl_db, role="Ops")
    h = {"Authorization": f"Bearer {_login(cl_api, user)['token']}"}
    r = cl_api.post("/collections/ops/me/password", headers=h, json={"current_password": new_password(), "new_password": new_password()})
    assert r.status_code == 403
    assert cl_api.get("/collections/ops/me", headers=h).status_code == 200
