"""Imports: Quicken (QIF) migration and bank statement (CSV) batches, CSV profiles, rules."""

from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin


class ImportBatch(TimestampMixin, Base):
    """One uploaded file. Staged for review, then committed (and possibly undone).

    Everything a commit creates carries ``import_batch_id``, so a batch can be
    undone completely.
    """

    __tablename__ = "import_batch"
    __table_args__ = (
        CheckConstraint("kind IN ('QIF', 'CSV')", name="kind"),
        CheckConstraint("status IN ('STAGED', 'COMMITTED', 'UNDONE')", name="status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(8))
    filename: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(16), default="STAGED")
    # CSV imports go into one chosen account.
    account_id: Mapped[int | None] = mapped_column(ForeignKey("account.id", ondelete="SET NULL"))
    raw_text: Mapped[str] = mapped_column(Text)
    # Choices made during review: date order, account/category mapping, CSV columns.
    options: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    # Parsed and matched data, recomputed whenever the options change.
    staged: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    # What the commit did (counts, and anything needed to undo it).
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    # Figures typed in from Quicken's own reports, to check year-end balances.
    verification: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    committed_at: Mapped[datetime | None]
    undone_at: Mapped[datetime | None]


class CsvProfile(TimestampMixin, Base):
    """Saved column layout for one bank's CSV statements."""

    __tablename__ = "csv_profile"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    options: Mapped[dict[str, Any]] = mapped_column(JSONB)


class ImportRule(TimestampMixin, Base):
    """Auto-categorisation: when a bank description matches, set payee and/or category."""

    __tablename__ = "import_rule"
    __table_args__ = (
        CheckConstraint("match_op IN ('contains', 'starts_with', 'equals')", name="match_op"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    priority: Mapped[int] = mapped_column(default=100)
    match_op: Mapped[str] = mapped_column(String(16), default="contains")
    match_value: Mapped[str] = mapped_column(String(200))
    set_payee: Mapped[str | None] = mapped_column(String(200))
    set_account_id: Mapped[int | None] = mapped_column(
        ForeignKey("account.id", ondelete="SET NULL")
    )
