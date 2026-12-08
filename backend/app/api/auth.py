from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import (
    active_session,
    auth_errors,
    clear_session_cookie,
    client_info,
    current_user,
    pending_session,
    set_session_cookie,
)
from app.config import get_settings
from app.db import get_db
from app.models import User, UserSession
from app.services import auth as auth_service

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginIn(BaseModel):
    username: str = Field(max_length=64)
    password: str = Field(max_length=1024)


class LoginOut(BaseModel):
    next: str  # "totp" or "totp_setup"


class TotpSetupOut(BaseModel):
    otpauth_uri: str


class CodeIn(BaseModel):
    code: str = Field(max_length=32)


class VerifyOut(BaseModel):
    recovery_codes: list[str] | None = None


class MeOut(BaseModel):
    username: str
    base_currency: str
    timezone: str


class PasswordChangeIn(BaseModel):
    current_password: str = Field(max_length=1024)
    new_password: str = Field(max_length=1024)


class RecoveryCodesOut(BaseModel):
    recovery_codes: list[str]


@router.post("/login", response_model=LoginOut)
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    with auth_errors(db):
        token, user = auth_service.login_password(
            db, body.username, body.password, client_info(request)
        )
    set_session_cookie(response, token, get_settings().pending_2fa_minutes * 60)
    return LoginOut(next="totp" if user.totp_enabled else "totp_setup")


@router.post("/totp/setup", response_model=TotpSetupOut)
def totp_setup(session: UserSession = Depends(pending_session), db: Session = Depends(get_db)):
    with auth_errors(db):
        uri = auth_service.start_totp_setup(db, session.user)
    return TotpSetupOut(otpauth_uri=uri)


@router.post("/totp/verify", response_model=VerifyOut)
def totp_verify(
    body: CodeIn,
    request: Request,
    response: Response,
    session: UserSession = Depends(pending_session),
    db: Session = Depends(get_db),
):
    with auth_errors(db):
        token, codes = auth_service.verify_second_factor(
            db, session, body.code, client_info(request)
        )
    set_session_cookie(response, token, get_settings().session_absolute_hours * 3600)
    return VerifyOut(recovery_codes=codes)


@router.post("/logout", status_code=204)
def logout(
    request: Request,
    response: Response,
    session: UserSession = Depends(active_session),
    db: Session = Depends(get_db),
):
    auth_service.logout(db, session, client_info(request))
    clear_session_cookie(response)
    response.status_code = 204
    return response


@router.get("/me", response_model=MeOut)
def me(user: User = Depends(current_user)):
    s = get_settings()
    return MeOut(username=user.username, base_currency=s.base_currency, timezone=s.timezone)


@router.post("/password", status_code=204)
def change_password(
    body: PasswordChangeIn,
    request: Request,
    response: Response,
    session: UserSession = Depends(active_session),
    db: Session = Depends(get_db),
):
    with auth_errors(db):
        auth_service.change_password(
            db,
            session.user,
            body.current_password,
            body.new_password,
            session.token_hash,
            client_info(request),
        )
    response.status_code = 204
    return response


@router.post("/recovery-codes", response_model=RecoveryCodesOut)
def regenerate_recovery_codes(
    body: CodeIn,
    request: Request,
    session: UserSession = Depends(active_session),
    db: Session = Depends(get_db),
):
    with auth_errors(db):
        codes = auth_service.regenerate_recovery_codes(
            db, session.user, body.code, client_info(request)
        )
    return RecoveryCodesOut(recovery_codes=codes)
