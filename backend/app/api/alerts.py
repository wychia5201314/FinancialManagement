"""Notifications (the bell), alert settings, and push subscriptions."""

from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.db import get_db
from app.models import Notification, PushSubscription, User
from app.services import alerts
from app.services.ledger import LedgerError

router = APIRouter(prefix="/api", tags=["alerts"])


class Toggle(BaseModel):
    on: bool


class Days(Toggle):
    days: int = Field(ge=0, le=30)


class Pct(Toggle):
    near: int = Field(ge=50, le=100)


class Amount(Toggle):
    amount: float = Field(ge=0, le=10_000_000)


class Quiet(BaseModel):
    from_: str = Field(alias="from", pattern=r"^(\d{2}:\d{2})?$")
    to: str = Field(pattern=r"^(\d{2}:\d{2})?$")

    model_config = {"populate_by_name": True}


class SettingsIn(BaseModel):
    bills: Days
    budget: Pct
    large: Amount
    unusual: Toggle
    price_rise: Toggle
    low_balance: Amount
    system: Toggle
    push: bool
    email: bool
    quiet: Quiet


class SubscriptionIn(BaseModel):
    endpoint: str = Field(max_length=2000, pattern=r"^https://")
    keys: dict[str, str]
    label: str | None = Field(default=None, max_length=100)


def _settings_out(db: Session) -> dict:
    return {
        **alerts.settings(db),
        "email_configured": alerts.email_configured(),
        "devices": [
            {"id": s.id, "label": s.label, "created_at": s.created_at.isoformat()}
            for s in db.scalars(select(PushSubscription).order_by(PushSubscription.id))
        ],
    }


@router.get("/notifications")
def notifications(db: Session = Depends(get_db), _user: User = Depends(current_user)):
    rows = db.scalars(select(Notification).order_by(Notification.created_at.desc()).limit(50))
    unread = db.scalar(select(func.count()).where(Notification.read_at.is_(None)))
    return {"unread": unread, "items": [alerts.notification_out(n) for n in rows]}


@router.post("/notifications/read")
def mark_read(
    ids: list[int] | None = None,
    db: Session = Depends(get_db),
    _user: User = Depends(current_user),
):
    q = update(Notification).where(Notification.read_at.is_(None))
    if ids:
        q = q.where(Notification.id.in_(ids))
    db.execute(q.values(read_at=datetime.now(UTC)))
    db.commit()
    return {"ok": True}


@router.get("/alerts/settings")
def get_settings_(db: Session = Depends(get_db), _user: User = Depends(current_user)):
    return _settings_out(db)


@router.put("/alerts/settings")
def put_settings(
    body: SettingsIn, db: Session = Depends(get_db), _user: User = Depends(current_user)
):
    alerts.save_settings(db, body.model_dump(by_alias=True))
    db.commit()
    return _settings_out(db)


@router.get("/alerts/push-key")
def push_key(db: Session = Depends(get_db), _user: User = Depends(current_user)):
    key = alerts.vapid(db)["public"]
    db.commit()
    return {"key": key}


@router.post("/alerts/push-subscriptions", status_code=201)
def subscribe(
    body: SubscriptionIn, db: Session = Depends(get_db), _user: User = Depends(current_user)
):
    if not {"p256dh", "auth"} <= set(body.keys):
        raise LedgerError("The browser's subscription is missing its keys.")
    sub = db.scalar(select(PushSubscription).where(PushSubscription.endpoint == body.endpoint))
    if sub is None:
        sub = PushSubscription(endpoint=body.endpoint, keys=body.keys, label=body.label)
        db.add(sub)
    else:
        sub.keys, sub.label = body.keys, body.label or sub.label
    db.commit()
    return {"id": sub.id}


@router.delete("/alerts/push-subscriptions/{sub_id}", status_code=204)
def unsubscribe(sub_id: int, db: Session = Depends(get_db), _user: User = Depends(current_user)):
    sub = db.get(PushSubscription, sub_id)
    if sub is not None:
        db.delete(sub)
        db.commit()
    return Response(status_code=204)


@router.post("/alerts/test")
def test(
    channel: Literal["all", "push", "email"] = "all",
    db: Session = Depends(get_db),
    _user: User = Depends(current_user),
):
    now = datetime.now(UTC)
    n = Notification(
        kind="test",
        key=f"test:{now.isoformat()}",
        title="Test alert",
        body="Alerts from your finances reach this device.",
        url="/settings",
    )
    db.add(n)
    db.flush()
    alerts.deliver(db, [n], now, force=True)
    db.commit()
    return alerts.notification_out(n) | {"delivery": n.delivery}


@router.post("/alerts/check")
def check_now(db: Session = Depends(get_db), _user: User = Depends(current_user)):
    new = alerts.check(db)
    db.commit()
    return {"new": [alerts.notification_out(n) for n in new]}
