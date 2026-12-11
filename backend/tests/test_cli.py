from sqlalchemy import select

from app import cli, security
from app.models import User


def test_create_user_and_reset_2fa(db, monkeypatch):
    monkeypatch.setattr(cli.getpass, "getpass", lambda _prompt: "a long enough password")
    assert cli.main(["create-user", "Owner"]) == 0
    assert cli.main(["create-user", "owner"]) == 1  # duplicate
    user = db.scalars(select(User)).one()
    assert user.username == "owner"
    user.totp_enabled = True
    db.commit()
    assert cli.main(["reset-2fa", "owner"]) == 0
    db.expire_all()
    assert db.scalars(select(User)).one().totp_enabled is False


def test_reset_password(db, monkeypatch):
    monkeypatch.setattr(cli.getpass, "getpass", lambda _prompt: "a long enough password")
    assert cli.main(["create-user", "owner"]) == 0
    assert cli.main(["reset-password", "nobody"]) == 1
    monkeypatch.setattr(cli.getpass, "getpass", lambda _prompt: "short")
    assert cli.main(["reset-password", "owner"]) == 1  # too short
    monkeypatch.setattr(cli.getpass, "getpass", lambda _prompt: "a brand new passphrase")
    assert cli.main(["reset-password", "owner"]) == 0
    db.expire_all()
    user = db.scalars(select(User)).one()
    assert security.verify_password(user.password_hash, "a brand new passphrase")
