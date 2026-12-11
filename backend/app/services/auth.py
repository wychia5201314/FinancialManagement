"""Login, two-factor and session lifecycle."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app import security
from app.config import get_settings
from app.models import RecoveryCode, User, UserSession
from app.services import audit


def utcnow() -> datetime:
    return datetime.now(UTC)


class AuthError(Exception):
    """Login refused. The message is safe to show the user."""


@dataclass
class ClientInfo:
    ip: str | None
    user_agent: str | None


def _is_locked(user: User, now: datetime) -> bool:
    return user.locked_until is not None and user.locked_until > now


def _register_failure(db: Session, user: User, client: ClientInfo, action: str) -> None:
    s = get_settings()
    user.failed_logins += 1
    if user.failed_logins >= s.max_failed_logins:
        user.locked_until = utcnow() + timedelta(minutes=s.lockout_minutes)
        user.failed_logins = 0
        audit.record(db, "auth.locked", user_id=user.id, ip=client.ip)
    audit.record(db, action, user_id=user.id, ip=client.ip)


def _create_session(db: Session, user: User, stage: str, client: ClientInfo) -> str:
    s = get_settings()
    now = utcnow()
    ttl = (
        timedelta(minutes=s.pending_2fa_minutes)
        if stage == "pending_2fa"
        else timedelta(hours=s.session_absolute_hours)
    )
    token = security.new_session_token()
    db.add(
        UserSession(
            token_hash=security.hash_token(token),
            user_id=user.id,
            stage=stage,
            last_seen_at=now,
            expires_at=now + ttl,
            ip=client.ip,
            user_agent=(client.user_agent or "")[:512] or None,
        )
    )
    return token


def login_password(
    db: Session, username: str, password: str, client: ClientInfo
) -> tuple[str, User]:
    """Step 1: check the password. Returns a token for a ``pending_2fa`` session."""
    now = utcnow()
    user = db.scalar(select(User).where(User.username == username.strip().lower()))
    ok = security.verify_password(user.password_hash if user else None, password)
    if user is None:
        audit.record(db, "auth.login_unknown_user", after={"username": username[:64]}, ip=client.ip)
        raise AuthError("Invalid username or password.")
    if _is_locked(user, now):
        audit.record(db, "auth.login_while_locked", user_id=user.id, ip=client.ip)
        raise AuthError("Too many failed attempts. Try again later.")
    if not ok:
        _register_failure(db, user, client, "auth.login_failed")
        raise AuthError("Invalid username or password.")
    audit.record(db, "auth.password_ok", user_id=user.id, ip=client.ip)
    return _create_session(db, user, "pending_2fa", client), user


def start_totp_setup(db: Session, user: User) -> str:
    """Create (or re-create) an unconfirmed TOTP secret. Returns the otpauth:// URI."""
    if user.totp_enabled:
        raise AuthError("Two-factor authentication is already set up.")
    secret = security.new_totp_secret()
    user.totp_secret_enc = security.encrypt(secret)
    return security.totp_uri(secret, user.username)


def verify_second_factor(
    db: Session, session: UserSession, code: str, client: ClientInfo
) -> tuple[str, list[str] | None]:
    """Step 2: check a TOTP or recovery code and upgrade the session.

    Returns the new session token (the old one is discarded, so a token seen
    before login can't be reused) and, on first enrolment, the recovery codes.
    """
    user = session.user
    now = utcnow()
    if _is_locked(user, now):
        raise AuthError("Too many failed attempts. Try again later.")
    if user.totp_secret_enc is None:
        raise AuthError("Set up two-factor authentication first.")

    secret = security.decrypt(user.totp_secret_enc)
    counter = security.verify_totp(secret, code, user.totp_last_counter)
    recovery_used = False
    if counter is None and user.totp_enabled:
        recovery_used = _use_recovery_code(db, user, code, now)
    if counter is None and not recovery_used:
        _register_failure(db, user, client, "auth.2fa_failed")
        raise AuthError("Invalid code.")

    if counter is not None:
        user.totp_last_counter = counter
    new_codes = None
    if not user.totp_enabled:
        user.totp_enabled = True
        new_codes = _replace_recovery_codes(db, user)
        audit.record(db, "auth.2fa_enrolled", user_id=user.id, ip=client.ip)
    if recovery_used:
        audit.record(db, "auth.recovery_code_used", user_id=user.id, ip=client.ip)

    user.failed_logins = 0
    user.locked_until = None
    user.last_login_at = now
    db.delete(session)
    token = _create_session(db, user, "active", client)
    audit.record(db, "auth.login", user_id=user.id, ip=client.ip)
    return token, new_codes


def _use_recovery_code(db: Session, user: User, code: str, now: datetime) -> bool:
    rc = db.scalar(
        select(RecoveryCode).where(
            RecoveryCode.user_id == user.id,
            RecoveryCode.code_hash == security.hash_recovery_code(code),
            RecoveryCode.used_at.is_(None),
        )
    )
    if rc is None:
        return False
    rc.used_at = now
    return True


def _replace_recovery_codes(db: Session, user: User) -> list[str]:
    db.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user.id))
    codes = security.new_recovery_codes()
    for c in codes:
        db.add(RecoveryCode(user_id=user.id, code_hash=security.hash_recovery_code(c)))
    return codes


def regenerate_recovery_codes(db: Session, user: User, code: str, client: ClientInfo) -> list[str]:
    """Issue a fresh set of recovery codes. Needs a current authenticator code."""
    assert user.totp_secret_enc is not None  # noqa: S101 - active sessions have 2FA
    counter = security.verify_totp(
        security.decrypt(user.totp_secret_enc), code, user.totp_last_counter
    )
    if counter is None:
        _register_failure(db, user, client, "auth.2fa_failed")
        raise AuthError("Invalid code.")
    user.totp_last_counter = counter
    codes = _replace_recovery_codes(db, user)
    audit.record(db, "auth.recovery_codes_regenerated", user_id=user.id, ip=client.ip)
    return codes


def resolve_session(db: Session, token: str | None) -> UserSession | None:
    """Look up a session by cookie token, expiring it if idle or past its lifetime."""
    if not token:
        return None
    session = db.get(UserSession, security.hash_token(token))
    if session is None:
        return None
    now = utcnow()
    idle_limit = timedelta(minutes=get_settings().session_idle_minutes)
    if session.expires_at <= now or (
        session.stage == "active" and now - session.last_seen_at > idle_limit
    ):
        db.delete(session)
        return None
    session.last_seen_at = now
    return session


def logout(db: Session, session: UserSession, client: ClientInfo) -> None:
    audit.record(db, "auth.logout", user_id=session.user_id, ip=client.ip)
    db.delete(session)


def change_password(
    db: Session, user: User, current: str, new: str, keep_token_hash: str, client: ClientInfo
) -> None:
    if not security.verify_password(user.password_hash, current):
        _register_failure(db, user, client, "auth.password_change_failed")
        raise AuthError("Current password is incorrect.")
    validate_new_password(new)
    user.password_hash = security.hash_password(new)
    # Sign out every other session.
    db.execute(
        delete(UserSession).where(
            UserSession.user_id == user.id, UserSession.token_hash != keep_token_hash
        )
    )
    audit.record(db, "auth.password_changed", user_id=user.id, ip=client.ip)


def validate_new_password(password: str) -> None:
    if len(password) < security.MIN_PASSWORD_LENGTH:
        raise AuthError(
            f"Password must be at least {security.MIN_PASSWORD_LENGTH} characters long."
        )


def create_user(db: Session, username: str, password: str) -> User:
    username = username.strip().lower()
    if not username or len(username) > 64:
        raise AuthError("Username must be 1–64 characters.")
    validate_new_password(password)
    if db.scalar(select(User).where(User.username == username)):
        raise AuthError(f"User {username!r} already exists.")
    user = User(username=username, password_hash=security.hash_password(password))
    db.add(user)
    db.flush()
    audit.record(db, "user.created", user_id=user.id, entity="app_user", entity_id=user.id)
    return user


def reset_password(db: Session, user: User, password: str) -> None:
    """Admin recovery from the server console: sets a new password and signs out everywhere."""
    validate_new_password(password)
    user.password_hash = security.hash_password(password)
    user.failed_logins = 0
    user.locked_until = None
    db.execute(delete(UserSession).where(UserSession.user_id == user.id))
    audit.record(db, "auth.password_reset", user_id=user.id)


def reset_2fa(db: Session, user: User) -> None:
    """Admin recovery from the server console: clears TOTP so it is enrolled again at next login."""
    user.totp_enabled = False
    user.totp_secret_enc = None
    user.totp_last_counter = None
    user.failed_logins = 0
    user.locked_until = None
    db.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user.id))
    db.execute(delete(UserSession).where(UserSession.user_id == user.id))
    audit.record(db, "auth.2fa_reset", user_id=user.id)
