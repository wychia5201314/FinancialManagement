"""Controls: statement reconciliation, the period lock, scheduled transactions."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin
from app.models.ledger import MONEY

FREQUENCIES = ("WEEKLY", "FORTNIGHTLY", "MONTHLY", "QUARTERLY", "HALF_YEARLY", "YEARLY")


class Reconciliation(TimestampMixin, Base):
    """One account checked against one bank or card statement. Amounts are in the
    account's own currency."""

    __tablename__ = "reconciliation"
    __table_args__ = (
        CheckConstraint("status IN ('IN_PROGRESS', 'FINISHED', 'UNDONE')", name="status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("account.id", ondelete="CASCADE"), index=True
    )
    statement_date: Mapped[date]
    statement_balance: Mapped[Decimal] = mapped_column(MONEY)
    opening_balance: Mapped[Decimal] = mapped_column(MONEY)  # reconciled before this one
    status: Mapped[str] = mapped_column(String(12), default="IN_PROGRESS")
    finished_at: Mapped[datetime | None]
    # Postings marked reconciled when this finished, so it can be undone exactly.
    posting_ids: Mapped[list[int]] = mapped_column(JSONB, default=list)
    adjustment_txn_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("txn.id", ondelete="SET NULL")
    )


class AppSetting(Base):
    """Small key/value settings, e.g. the period lock date."""

    __tablename__ = "app_setting"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[Any] = mapped_column(JSONB)


class Schedule(TimestampMixin, Base):
    """A recurring transaction: salary, loan instalment, insurance premium, bills."""

    __tablename__ = "schedule"
    __table_args__ = (
        CheckConstraint(f"frequency IN {FREQUENCIES}", name="frequency"),
        CheckConstraint("remind_days BETWEEN 0 AND 60", name="remind_days"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    # What to record: {"payee", "memo", "reference", "tags", "postings": [...]} as for a
    # transaction, without the date.
    template: Mapped[dict[str, Any]] = mapped_column(JSONB)
    frequency: Mapped[str] = mapped_column(String(12), default="MONTHLY")
    next_date: Mapped[date]
    # Day of month to keep for monthly and longer schedules (31 = last day).
    anchor_day: Mapped[int]
    end_date: Mapped[date | None]
    auto_post: Mapped[bool] = mapped_column(default=False)
    remind_days: Mapped[int] = mapped_column(default=7)
    is_active: Mapped[bool] = mapped_column(default=True)
    last_posted: Mapped[date | None]
    # A loan instalment: each one is split into principal and interest when recorded.
    loan_id: Mapped[int | None] = mapped_column(ForeignKey("loan.id", ondelete="CASCADE"))
