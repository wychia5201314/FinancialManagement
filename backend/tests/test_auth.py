from datetime import timedelta

from sqlalchemy import func, select

from app.models import AuditLog, User, UserSession
from app.services.auth import utcnow
from tests.helpers import PASSWORD, USERNAME, code_for, enrol, make_user


def test_health(client):
    assert client.get("/api/health").json() == {"status": "ok"}


def test_first_login_enrols_totp_and_issues_recovery_codes(client, db):
    make_user(db)
    codes = enrol(client, db)
    assert len(codes) == 10 and len(set(codes)) == 10
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json() == {
        "username": USERNAME,
        "base_currency": "MYR",
        "timezone": "Asia/Kuala_Lumpur",
    }


def test_password_alone_does_not_grant_access(client, db):
    make_user(db)
    client.post("/api/auth/login", json={"username": USERNAME, "password": PASSWORD})
    assert client.get("/api/auth/me").status_code == 401


def test_second_login_requires_totp(client, db):
    make_user(db)
    enrol(client, db)
    client.post("/api/auth/logout")
    assert client.get("/api/auth/me").status_code == 401

    r = client.post("/api/auth/login", json={"username": USERNAME, "password": PASSWORD})
    assert r.json() == {"next": "totp"}
    # Setting up TOTP again from a half-signed-in session is refused.
    assert client.post("/api/auth/totp/setup").status_code == 400
    assert client.post("/api/auth/totp/verify", json={"code": "000000"}).status_code == 400
    r = client.post("/api/auth/totp/verify", json={"code": code_for(db, offset_steps=1)})
    assert r.status_code == 200 and r.json()["recovery_codes"] is None
    assert client.get("/api/auth/me").status_code == 200


def test_totp_code_cannot_be_replayed(client, db):
    make_user(db)
    enrol(client, db)
    used = code_for(db)
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"username": USERNAME, "password": PASSWORD})
    assert client.post("/api/auth/totp/verify", json={"code": used}).status_code == 400


def test_recovery_code_works_once(client, db):
    make_user(db)
    codes = enrol(client, db)
    for expected in (200, 400):
        client.post("/api/auth/logout")
        client.post("/api/auth/login", json={"username": USERNAME, "password": PASSWORD})
        r = client.post("/api/auth/totp/verify", json={"code": codes[0].lower()})
        assert r.status_code == expected


def test_wrong_password_and_unknown_user_look_the_same(client, db):
    make_user(db)
    a = client.post("/api/auth/login", json={"username": USERNAME, "password": "nope"})
    b = client.post("/api/auth/login", json={"username": "nobody", "password": "nope"})
    assert a.status_code == b.status_code == 400
    assert a.json() == b.json()


def test_lockout_after_repeated_failures(client, db):
    make_user(db)
    for _ in range(5):
        client.post("/api/auth/login", json={"username": USERNAME, "password": "wrong"})
    r = client.post("/api/auth/login", json={"username": USERNAME, "password": PASSWORD})
    assert r.status_code == 400 and "Too many" in r.json()["detail"]
    db.expire_all()
    actions = db.scalars(select(AuditLog.action)).all()
    assert actions.count("auth.login_failed") == 5 and "auth.locked" in actions


def test_idle_session_expires(client, db):
    make_user(db)
    enrol(client, db)
    db.expire_all()
    s = db.scalars(select(UserSession).where(UserSession.stage == "active")).one()
    s.last_seen_at = utcnow() - timedelta(hours=2)
    db.commit()
    assert client.get("/api/auth/me").status_code == 401
    assert db.scalar(select(func.count()).select_from(UserSession)) == 0


def test_session_token_rotates_on_login(client, db):
    make_user(db)
    client.post("/api/auth/login", json={"username": USERNAME, "password": PASSWORD})
    pending = client.cookies.get("fm_session")
    client.post("/api/auth/totp/setup")
    client.post("/api/auth/totp/verify", json={"code": code_for(db)})
    assert client.cookies.get("fm_session") != pending


def test_cookie_flags(client, db):
    make_user(db)
    r = client.post("/api/auth/login", json={"username": USERNAME, "password": PASSWORD})
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/api" in cookie


def test_state_changing_requests_need_csrf_header(client, db):
    make_user(db)
    r = client.post(
        "/api/auth/login",
        json={"username": USERNAME, "password": PASSWORD},
        headers={"X-Requested-With": ""},
    )
    assert r.status_code == 403


def test_change_password(client, db):
    make_user(db)
    enrol(client, db)
    new = "an even longer passphrase 2026"
    bad = client.post("/api/auth/password", json={"current_password": "wrong", "new_password": new})
    assert bad.status_code == 400
    short = client.post(
        "/api/auth/password", json={"current_password": PASSWORD, "new_password": "short"}
    )
    assert short.status_code == 400
    ok = client.post("/api/auth/password", json={"current_password": PASSWORD, "new_password": new})
    assert ok.status_code == 204
    client.post("/api/auth/logout")
    r = client.post("/api/auth/login", json={"username": USERNAME, "password": new})
    assert r.status_code == 200


def test_regenerate_recovery_codes(client, db):
    make_user(db)
    old = enrol(client, db)
    assert client.post("/api/auth/recovery-codes", json={"code": "123456"}).status_code == 400
    r = client.post("/api/auth/recovery-codes", json={"code": code_for(db, offset_steps=1)})
    assert r.status_code == 200
    new = r.json()["recovery_codes"]
    assert set(new).isdisjoint(old)


def test_secrets_are_not_stored_in_plain_text(client, db):
    make_user(db)
    codes = enrol(client, db)
    db.expire_all()
    user = db.scalars(select(User)).one()
    assert PASSWORD not in user.password_hash and user.password_hash.startswith("$argon2")
    assert len(user.totp_secret_enc) > 32  # Fernet token, not the base32 secret
    stored = [rc.code_hash for rc in user.recovery_codes]
    assert not any(c in stored for c in codes)
