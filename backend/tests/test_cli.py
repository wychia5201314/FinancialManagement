from sqlalchemy import select

from app import cli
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
