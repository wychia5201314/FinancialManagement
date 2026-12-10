"""LHDN income tax reliefs: a cap table per year of assessment, what counts towards each
relief (categories, tags, accounts), and amounts entered by hand (e.g. EPF from the EA form)."""

from decimal import Decimal

from sqlalchemy import CheckConstraint, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin
from app.models.ledger import MONEY


class TaxRelief(Base):
    """One line of the relief table for a year of assessment. Caps change with each
    Budget, so every year has its own rows; nothing is hard-coded."""

    __tablename__ = "tax_relief"
    __table_args__ = (
        UniqueConstraint("ya", "code"),
        CheckConstraint("kind IN ('CLAIM', 'AUTO')", name="kind"),
        CheckConstraint("cap IS NULL OR cap >= 0", name="cap"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    ya: Mapped[int]
    code: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(200))
    cap: Mapped[Decimal | None] = mapped_column(MONEY)  # None: no limit (e.g. per child)
    # A sub-limit inside another relief (e.g. dental within medical expenses).
    parent_code: Mapped[str | None] = mapped_column(String(32))
    # AUTO: given to every resident (individual relief); CLAIM: from spending or by hand.
    kind: Mapped[str] = mapped_column(String(8), default="CLAIM")
    note: Mapped[str | None]
    sort_order: Mapped[int] = mapped_column(default=0)


class TaxReliefMap(Base):
    """What counts towards a relief (by relief code, so it carries across years):
    spending in a category, transactions with a tag, or deposits into an account."""

    __tablename__ = "tax_relief_map"
    __table_args__ = (
        CheckConstraint(
            "(category_id IS NOT NULL)::int + (tag_id IS NOT NULL)::int"
            " + (account_id IS NOT NULL)::int = 1",
            name="one_source",
        ),
        UniqueConstraint("category_id"),
        UniqueConstraint("tag_id"),
        UniqueConstraint("account_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    relief_code: Mapped[str] = mapped_column(String(32))
    category_id: Mapped[int | None] = mapped_column(ForeignKey("account.id", ondelete="CASCADE"))
    tag_id: Mapped[int | None] = mapped_column(ForeignKey("tag.id", ondelete="CASCADE"))
    account_id: Mapped[int | None] = mapped_column(ForeignKey("account.id", ondelete="CASCADE"))


class TaxClaim(TimestampMixin, Base):
    """An amount entered by hand for a relief in a year (EPF from the EA form, a child)."""

    __tablename__ = "tax_claim"

    id: Mapped[int] = mapped_column(primary_key=True)
    ya: Mapped[int]
    relief_code: Mapped[str] = mapped_column(String(32))
    amount: Mapped[Decimal] = mapped_column(MONEY)
    note: Mapped[str | None]
