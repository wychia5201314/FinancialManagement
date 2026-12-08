import ipaddress
from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import User, UserSession
from app.services import auth as auth_service
from app.services.auth import AuthError, ClientInfo


def _valid_ip(host: str | None) -> str | None:
    try:
        return str(ipaddress.ip_address(host)) if host else None
    except ValueError:
        return None


def client_info(request: Request) -> ClientInfo:
    # Behind Caddy, uvicorn's --proxy-headers sets request.client from X-Forwarded-For.
    return ClientInfo(
        ip=_valid_ip(request.client.host if request.client else None),
        user_agent=request.headers.get("user-agent"),
    )


def _session_from_cookie(request: Request, db: Session) -> UserSession | None:
    token = request.cookies.get(get_settings().session_cookie_name)
    session = auth_service.resolve_session(db, token)
    if token and session is None:
        db.commit()  # keep the deletion of an expired session
    return session


def pending_session(request: Request, db: Session = Depends(get_db)) -> UserSession:
    session = _session_from_cookie(request, db)
    if session is None or session.stage != "pending_2fa":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in with your password first.")
    return session


def active_session(request: Request, db: Session = Depends(get_db)) -> UserSession:
    session = _session_from_cookie(request, db)
    if session is None or session.stage != "active":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in.")
    return session


def current_user(session: UserSession = Depends(active_session)) -> User:
    return session.user


def set_session_cookie(response: Response, token: str, max_age_seconds: int) -> None:
    s = get_settings()
    response.set_cookie(
        s.session_cookie_name,
        token,
        max_age=max_age_seconds,
        httponly=True,
        secure=s.cookie_secure,
        samesite="strict",
        path="/api",
    )


def clear_session_cookie(response: Response) -> None:
    s = get_settings()
    response.delete_cookie(
        s.session_cookie_name, path="/api", secure=s.cookie_secure, httponly=True, samesite="strict"
    )


@contextmanager
def auth_errors(db: Session) -> Iterator[None]:
    """Turn AuthError into HTTP 400, committing first so failure counters and audit rows stick."""
    try:
        yield
    except AuthError as e:
        db.commit()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from e
