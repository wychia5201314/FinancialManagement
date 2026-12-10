import time

import pyotp
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app import security
from app.models import User
from app.services import auth as auth_service

USERNAME = "owner"
PASSWORD = "correct horse battery staple"


def make_user(db: Session) -> User:
    user = auth_service.create_user(db, USERNAME, PASSWORD)
    db.commit()
    return user


def code_for(db: Session, offset_steps: int = 0) -> str:
    db.expire_all()
    user = db.query(User).one()
    secret = security.decrypt(user.totp_secret_enc)
    counter = int(time.time()) // 30 + offset_steps
    return pyotp.TOTP(secret).generate_otp(counter)


def enrol(client: TestClient, db: Session) -> list[str]:
    """Full first login: password, TOTP setup, confirm. Returns the recovery codes."""
    r = client.post("/api/auth/login", json={"username": USERNAME, "password": PASSWORD})
    assert r.status_code == 200 and r.json() == {"next": "totp_setup"}
    r = client.post("/api/auth/totp/setup")
    assert r.status_code == 200 and r.json()["otpauth_uri"].startswith("otpauth://totp/")
    r = client.post("/api/auth/totp/verify", json={"code": code_for(db)})
    assert r.status_code == 200, r.text
    return r.json()["recovery_codes"]
