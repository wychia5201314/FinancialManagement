"""The ledger: chart of accounts, payees, transactions and their postings (double entry).

Accounts and categories share one table. Balance-sheet accounts (ASSET, LIABILITY,
EQUITY) hold money; INCOME and EXPENSE accounts are the categories. A transaction
is a header plus two or more postings whose amounts sum to exactly zero. The
database enforces that with a deferred constraint trigger (migration 0002).

Sign convention: a posting amount is positive for a debit and negative for a credit.
- Asset balance = sum of postings (positive = money you have)
- Liability balance = sum of postings (negative = money you owe)
- Expense category: positive = spent. Income category: negative = earned.
So net worth is simply the sum of all asset and liability postings.
"""

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    ForeignKey,
    Index,
    Numeric,
    String,
    Table,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin

ACCOUNT_TYPES = ("ASSET", "LIABILITY", "EQUITY", "INCOME", "EXPENSE")
BALANCE_SHEET_TYPES = ("ASSET", "LIABILITY", "EQUITY")
CATEGORY_TYPES = ("INCOME", "EXPENSE")

# Subtypes for real accounts, with Malaysian savings and retirement vehicles.
SUBTYPES: dict[str, tuple[str, ...]] = {
    "ASSET": (
        "CHECKING",
        "SAVINGS",
        "CASH",
        "EWALLET",
        "FIXED_DEPOSIT",
        "EPF",
        "ASB",
        "TABUNG_HAJI",
        "PRS",
        "SSPN",
        "INVESTMENT",
        "PROPERTY",
        "VEHICLE",
        "RECEIVABLE",
        "OTHER_ASSET",
    ),
    "LIABILITY": (
        "CREDIT_CARD",
        "LOAN",
        "MORTGAGE",
        "HIRE_PURCHASE",
        "STUDY_LOAN",
        "OTHER_LIABILITY",
    ),
    "EQUITY": ("OPENING_BALANCE", "OTHER_EQUITY"),
    "INCOME": ("CATEGORY",),
    "EXPENSE": ("CATEGORY",),
}

CLEARED_STATES = ("U", "C", "R")  # uncleared, cleared, reconciled
MONEY = Numeric(19, 4)


class Account(TimestampMixin, Base):
    __tablename__ = "account"
    __table_args__ = (
        CheckConstraint(f"type IN {ACCOUNT_TYPES}", name="type"),
        CheckConstraint("parent_id <> id", name="not_own_parent"),
        # Names are unique among siblings, ignoring case.
        Index(
            "uq_account_parent_name",
            text("coalesce(parent_id, 0)"),
            text("lower(name)"),
            unique=True,
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("account.id", ondelete="RESTRICT"))
    name: Mapped[str] = mapped_column(String(100))
    type: Mapped[str] = mapped_column(String(16))
    subtype: Mapped[str] = mapped_column(String(32))
    currency: Mapped[str] = mapped_column(String(3), default="MYR")
    note: Mapped[str | None]
    # System accounts (e.g. Opening Balance Equity) can be renamed but not deleted.
    system_code: Mapped[str | None] = mapped_column(String(32), unique=True)
    is_closed: Mapped[bool] = mapped_column(default=False)
    # Investment accounts: how the cost of units sold is worked out.
    cost_method: Mapped[str] = mapped_column(String(8), default="AVERAGE", server_default="AVERAGE")
    sort_order: Mapped[int] = mapped_column(default=0)
    # Set when an import created this account or category (removed again on undo if unused).
    import_batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("import_batch.id", ondelete="SET NULL")
    )

    parent: Mapped["Account | None"] = relationship(remote_side="Account.id")

    @property
    def is_category(self) -> bool:
        return self.type in CATEGORY_TYPES


class Payee(TimestampMixin, Base):
    __tablename__ = "payee"
    __table_args__ = (Index("uq_payee_name", text("lower(name)"), unique=True),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    default_account_id: Mapped[int | None] = mapped_column(
        ForeignKey("account.id", ondelete="SET NULL")
    )
    import_batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("import_batch.id", ondelete="SET NULL")
    )


txn_tag = Table(
    "txn_tag",
    Base.metadata,
    Column("txn_id", BigInteger, ForeignKey("txn.id", ondelete="CASCADE"), primary_key=True),
    Column("tag_id", BigInteger, ForeignKey("tag.id", ondelete="CASCADE"), primary_key=True),
)


class Tag(Base):
    __tablename__ = "tag"
    __table_args__ = (Index("uq_tag_name", text("lower(name)"), unique=True),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    name: Mapped[str] = mapped_column(String(64))


class Txn(TimestampMixin, Base):
    __tablename__ = "txn"
    __table_args__ = (CheckConstraint("status IN ('POSTED', 'VOID')", name="status"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    txn_date: Mapped[date] = mapped_column(index=True)
    payee_id: Mapped[int | None] = mapped_column(
        ForeignKey("payee.id", ondelete="SET NULL"), index=True
    )
    memo: Mapped[str | None]
    reference: Mapped[str | None] = mapped_column(String(64))  # cheque no., bank reference
    status: Mapped[str] = mapped_column(String(8), default="POSTED")
    import_batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("import_batch.id", ondelete="SET NULL"), index=True
    )
    # Fingerprint of the bank statement row this came from, to spot re-imports.
    import_ref: Mapped[str | None] = mapped_column(String(64), index=True)
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())

    payee: Mapped[Payee | None] = relationship()
    postings: Mapped[list["Posting"]] = relationship(
        back_populates="txn", cascade="all, delete-orphan", order_by="Posting.id"
    )
    tags: Mapped[list[Tag]] = relationship(secondary=txn_tag, order_by="Tag.name")


class Posting(Base):
    __tablename__ = "posting"
    __table_args__ = (
        CheckConstraint("amount <> 0", name="nonzero"),
        CheckConstraint(f"cleared IN {CLEARED_STATES}", name="cleared"),
        CheckConstraint(
            "fx_amount IS NULL OR (fx_amount <> 0 AND sign(fx_amount) = sign(amount))",
            name="fx_sign",
        ),
        Index("ix_posting_account_txn", "account_id", "txn_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    txn_id: Mapped[int] = mapped_column(ForeignKey("txn.id", ondelete="CASCADE"), index=True)
    account_id: Mapped[int] = mapped_column(ForeignKey("account.id", ondelete="RESTRICT"))
    amount: Mapped[Decimal] = mapped_column(MONEY)  # always in ringgit
    # For a foreign-currency account: the amount in the account's own currency.
    fx_amount: Mapped[Decimal | None] = mapped_column(MONEY)
    memo: Mapped[str | None]
    cleared: Mapped[str] = mapped_column(String(1), default="U")

    txn: Mapped[Txn] = relationship(back_populates="postings")
    account: Mapped[Account] = relationship()
