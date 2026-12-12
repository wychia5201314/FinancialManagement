"""Investments and foreign currencies.

An investment account is kept at cost in the ledger: its book balance is cash plus the
cost of what it holds. Buying moves cash into cost within the same account, so it needs
no ledger entry; a sale posts only the realised gain or loss, and a dividend posts the
income. Holdings (units and cost) come from the investment transactions, valued with
the latest price. Foreign-currency accounts keep each posting's amount in their own
currency (``Posting.fx_amount``) beside the ringgit amount at the day's rate, and are
valued at the latest exchange rate.
"""

from datetime import date
from decimal import Decimal

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin
from app.models.ledger import MONEY

QTY = Numeric(24, 6)  # units: unit trusts are priced to 4 decimals and held to 2-4
PRICE = Numeric(19, 6)
RATE = Numeric(19, 8)

SECURITY_KINDS = ("SHARE", "UNIT_TRUST", "ETF", "REIT", "BOND", "OTHER")
INV_ACTIONS = (
    "BUY",  # units in, cash out (cost = units x price + fees)
    "SELL",  # units out, cash in; the gain against cost is posted to income
    "DIV",  # cash dividend or distribution into the account (fees = withholding tax)
    "REINVEST",  # dividend paid in new units
    "BONUS",  # free units (bonus issue): units in, cost unchanged
    "SPLIT",  # units multiplied by ratio (2 for a 1-into-2 split, 0.5 for consolidation)
    "SHARES_IN",  # units moved in from elsewhere at a stated cost
    "SHARES_OUT",  # units moved out at their cost
    "INTEREST",  # interest on cash in the account
    "FEE",  # a fee charged to the account
)
COST_METHODS = ("AVERAGE", "FIFO")


class FxRate(Base):
    """Ringgit per one unit of a currency on a day, e.g. USD 4.4215."""

    __tablename__ = "fx_rate"
    __table_args__ = (
        UniqueConstraint("currency", "rate_date"),
        CheckConstraint("rate > 0", name="positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    currency: Mapped[str] = mapped_column(String(3))
    rate_date: Mapped[date]
    rate: Mapped[Decimal] = mapped_column(RATE)


class Security(TimestampMixin, Base):
    __tablename__ = "security"
    __table_args__ = (
        CheckConstraint(f"kind IN {SECURITY_KINDS}", name="kind"),
        CheckConstraint("lot_size >= 1", name="lot_size"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(16), default="SHARE")
    currency: Mapped[str] = mapped_column(String(3), default="MYR")
    exchange: Mapped[str | None] = mapped_column(String(32))
    lot_size: Mapped[int] = mapped_column(default=100)  # Bursa trades in lots of 100
    note: Mapped[str | None]
    # The market data symbol for automatic prices, e.g. 1155.KL (Bursa), AAPL, D05.SI.
    # Empty: prices are entered by hand (unit trusts have no market feed).
    quote_symbol: Mapped[str | None] = mapped_column(String(32))


class SecurityPrice(Base):
    __tablename__ = "security_price"
    __table_args__ = (
        UniqueConstraint("security_id", "price_date"),
        CheckConstraint("price >= 0", name="not_negative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    security_id: Mapped[int] = mapped_column(ForeignKey("security.id", ondelete="CASCADE"))
    price_date: Mapped[date]
    price: Mapped[Decimal] = mapped_column(PRICE)


class InvTxn(TimestampMixin, Base):
    """One action in an investment account. Amounts are in the account's currency."""

    __tablename__ = "inv_txn"
    __table_args__ = (
        CheckConstraint(f"action IN {INV_ACTIONS}", name="action"),
        CheckConstraint("quantity IS NULL OR quantity >= 0", name="quantity"),
        CheckConstraint("fees >= 0", name="fees"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    account_id: Mapped[int] = mapped_column(
        ForeignKey("account.id", ondelete="CASCADE"), index=True
    )
    security_id: Mapped[int | None] = mapped_column(ForeignKey("security.id", ondelete="RESTRICT"))
    action: Mapped[str] = mapped_column(String(12))
    trade_date: Mapped[date]
    quantity: Mapped[Decimal | None] = mapped_column(QTY)
    price: Mapped[Decimal | None] = mapped_column(PRICE)
    fees: Mapped[Decimal] = mapped_column(MONEY, default=Decimal(0))
    # Cash amount: dividend or interest received, fee paid, cost for SHARES_IN.
    amount: Mapped[Decimal | None] = mapped_column(MONEY)
    ratio: Mapped[Decimal | None] = mapped_column(QTY)  # SPLIT only
    # Income category for DIV/INTEREST (default Dividends / Interest), expense for FEE.
    category_id: Mapped[int | None] = mapped_column(ForeignKey("account.id", ondelete="SET NULL"))
    memo: Mapped[str | None]
    # The ledger transaction carrying the money effect (income, gain, fee), if any.
    txn_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("txn.id", ondelete="SET NULL")
    )
    import_batch_id: Mapped[int | None] = mapped_column(
        ForeignKey("import_batch.id", ondelete="SET NULL"), index=True
    )
