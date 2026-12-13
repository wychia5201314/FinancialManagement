"""Alerts: what the app tells you about (bills due, budgets, spending, backups), and
the devices it can reach with a push notification."""

from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Notification(Base):
    __tablename__ = "notification"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    kind: Mapped[str] = mapped_column(String(24))  # bill, budget, spending, price, system, …
    # One notification per event: e.g. "bill:12:2026-12-25", "budget:40:2026-12:100".
    key: Mapped[str] = mapped_column(String(120), unique=True)
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)
    read_at: Mapped[datetime | None]
    # Where it was sent: {"push": 2, "email": true}, or the error.
    delivery: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class PushSubscription(Base):
    """A browser or installed app that accepts push notifications (Web Push)."""

    __tablename__ = "push_subscription"

    id: Mapped[int] = mapped_column(primary_key=True)
    endpoint: Mapped[str] = mapped_column(Text, unique=True)
    keys: Mapped[dict[str, Any]] = mapped_column(JSONB)
    label: Mapped[str | None] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_ok: Mapped[datetime | None]
