"""Loans: the terms behind a loan, hire-purchase or study-loan account.

The loan account in the ledger holds what is owed. The terms here work out how each
instalment splits into principal (which reduces what is owed) and interest (an
expense), the original amortisation schedule, and when the loan will be paid off.
"""

from datetime import date
from decimal import Decimal

from sqlalchemy import CheckConstraint, ForeignKey, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin
from app.models.ledger import MONEY

PCT = Numeric(9, 4)
LOAN_METHODS = (
    "REDUCING",  # reducing balance: home loans, personal loans (interest on what is owed)
    "FLAT",  # flat rate: hire purchase (interest on the original amount, Rule of 78)
)
INTEREST_BASES = ("MONTHLY", "DAILY")  # monthly rest (rate / 12) or daily rest (days / 365)


class Loan(TimestampMixin, Base):
    __tablename__ = "loan"
    __table_args__ = (
        CheckConstraint(f"method IN {LOAN_METHODS}", name="method"),
        CheckConstraint(f"interest_basis IN {INTEREST_BASES}", name="interest_basis"),
        CheckConstraint("principal > 0", name="principal"),
        CheckConstraint("annual_rate >= 0 AND annual_rate < 100", name="rate"),
        CheckConstraint("term_months BETWEEN 1 AND 600", name="term"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("account.id", ondelete="CASCADE"), unique=True
    )
    method: Mapped[str] = mapped_column(String(10), default="REDUCING")
    interest_basis: Mapped[str] = mapped_column(String(8), default="MONTHLY")
    principal: Mapped[Decimal] = mapped_column(MONEY)
    annual_rate: Mapped[Decimal] = mapped_column(PCT)  # per cent a year, e.g. 4.15
    term_months: Mapped[int]
    first_payment: Mapped[date]
    # The bank's stated instalment; empty means work it out from the terms.
    instalment: Mapped[Decimal | None] = mapped_column(MONEY)
    payment_account_id: Mapped[int | None] = mapped_column(
        ForeignKey("account.id", ondelete="SET NULL")
    )
    interest_category_id: Mapped[int] = mapped_column(ForeignKey("account.id"))
    lender: Mapped[str | None] = mapped_column(String(100))
    note: Mapped[str | None]

    rate_changes: Mapped[list["LoanRateChange"]] = relationship(
        cascade="all, delete-orphan", order_by="LoanRateChange.effective"
    )


class LoanRateChange(Base):
    """A new interest rate from a date (variable-rate loans follow the bank's base rate)."""

    __tablename__ = "loan_rate_change"
    __table_args__ = (UniqueConstraint("loan_id", "effective"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    loan_id: Mapped[int] = mapped_column(ForeignKey("loan.id", ondelete="CASCADE"))
    effective: Mapped[date]
    annual_rate: Mapped[Decimal] = mapped_column(PCT)
    # The new instalment the bank set; empty means recalculated to keep the end date.
    instalment: Mapped[Decimal | None] = mapped_column(MONEY)
