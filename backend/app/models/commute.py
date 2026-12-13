"""Public transport trips (SimplyGo / EZ-Link), read from the app's history screenshots.

Each fare or top-up is kept here with its route and time, linked to the transaction it
was recorded in (one per day, or one per trip), so the commute report can show routes,
modes and times as well as the cost.
"""

from datetime import date, datetime, time
from decimal import Decimal

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class CommuteTrip(Base):
    __tablename__ = "commute_trip"
    __table_args__ = (CheckConstraint("kind IN ('FARE', 'TOPUP')", name="kind"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    txn_id: Mapped[int] = mapped_column(ForeignKey("txn.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(8), default="FARE")
    trip_date: Mapped[date] = mapped_column(index=True)
    trip_time: Mapped[time | None]
    mode: Mapped[str | None] = mapped_column(String(40))  # "Bus 190", "MRT", "LRT"
    route: Mapped[str | None] = mapped_column(String(200))  # "Orchard > Newton"
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))  # in the card's currency, positive
    # Fingerprint of the screenshot row, so the same trip is never recorded twice.
    ref: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
