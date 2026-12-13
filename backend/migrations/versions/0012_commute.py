"""commute: public transport trips read from SimplyGo screenshots

Revision ID: 0012
Revises: 0011
Create Date: 2026-12-13 17:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012"
down_revision: str | None = "0011"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "commute_trip",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("txn_id", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("trip_date", sa.Date(), nullable=False),
        sa.Column("trip_time", sa.Time(), nullable=True),
        sa.Column("mode", sa.String(length=40), nullable=True),
        sa.Column("route", sa.String(length=200), nullable=True),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("ref", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("kind IN ('FARE', 'TOPUP')", name=op.f("ck_commute_trip_kind")),
        sa.ForeignKeyConstraint(
            ["txn_id"], ["txn.id"], name=op.f("fk_commute_trip_txn_id_txn"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_commute_trip")),
        sa.UniqueConstraint("ref", name=op.f("uq_commute_trip_ref")),
    )
    op.create_index(op.f("ix_commute_trip_txn_id"), "commute_trip", ["txn_id"])
    op.create_index(op.f("ix_commute_trip_trip_date"), "commute_trip", ["trip_date"])


def downgrade() -> None:
    op.drop_table("commute_trip")
