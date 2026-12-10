"""Budgets (an amount per category per month), per-category budget settings, and goals."""

from datetime import date
from decimal import Decimal

from sqlalchemy import ARRAY, CheckConstraint, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin
from app.models.ledger import MONEY

# 50/30/20 groups. TAX is taken off income first (50/30/20 works on after-tax pay).
BUDGET_GROUPS = ("NEEDS", "WANTS", "TAX")


class BudgetLine(Base):
    """The planned amount for one category in one month. Always positive: money you plan
    to spend for an expense category, or to receive for an income category."""

    __tablename__ = "budget_line"
    __table_args__ = (
        UniqueConstraint("category_id", "month"),
        CheckConstraint("amount >= 0", name="not_negative"),
        CheckConstraint("extract(day from month) = 1", name="first_of_month"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("account.id", ondelete="CASCADE"))
    month: Mapped[date]
    amount: Mapped[Decimal] = mapped_column(MONEY)


class BudgetSetting(Base):
    """How a category behaves in the budget. A category without a row inherits its
    parent's group, and has no rollover."""

    __tablename__ = "budget_setting"
    __table_args__ = (CheckConstraint(f"grp IS NULL OR grp IN {BUDGET_GROUPS}", name="grp"),)

    category_id: Mapped[int] = mapped_column(
        ForeignKey("account.id", ondelete="CASCADE"), primary_key=True
    )
    # Unspent (or overspent) money carries into next month: for irregular costs.
    rollover: Mapped[bool] = mapped_column(default=False)
    grp: Mapped[str | None] = mapped_column(String(8))


class Goal(TimestampMixin, Base):
    """A savings goal or sinking fund. Progress is the balance of the linked accounts,
    or an amount kept by hand when no account is linked."""

    __tablename__ = "goal"
    __table_args__ = (
        CheckConstraint("kind IN ('TARGET', 'EMERGENCY')", name="kind"),
        CheckConstraint("kind = 'EMERGENCY' OR target_amount > 0", name="has_target"),
        CheckConstraint("emergency_months BETWEEN 1 AND 24", name="months"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    kind: Mapped[str] = mapped_column(String(10), default="TARGET")
    target_amount: Mapped[Decimal | None] = mapped_column(MONEY)
    emergency_months: Mapped[int] = mapped_column(default=6)
    target_date: Mapped[date | None]
    account_ids: Mapped[list[int]] = mapped_column(ARRAY(Integer), default=list)
    saved_manual: Mapped[Decimal] = mapped_column(MONEY, default=Decimal(0))
    note: Mapped[str | None]
    is_archived: Mapped[bool] = mapped_column(default=False)
