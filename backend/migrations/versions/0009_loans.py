"""loans: loan terms, rate changes, and schedules that record loan instalments

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-12 16:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "loan",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("method", sa.String(length=10), nullable=False),
        sa.Column("interest_basis", sa.String(length=8), nullable=False),
        sa.Column("principal", sa.Numeric(19, 4), nullable=False),
        sa.Column("annual_rate", sa.Numeric(9, 4), nullable=False),
        sa.Column("term_months", sa.Integer(), nullable=False),
        sa.Column("first_payment", sa.Date(), nullable=False),
        sa.Column("instalment", sa.Numeric(19, 4), nullable=True),
        sa.Column("payment_account_id", sa.Integer(), nullable=True),
        sa.Column("interest_category_id", sa.Integer(), nullable=False),
        sa.Column("lender", sa.String(length=100), nullable=True),
        sa.Column("note", sa.String(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("method IN ('REDUCING', 'FLAT')", name=op.f("ck_loan_method")),
        sa.CheckConstraint(
            "interest_basis IN ('MONTHLY', 'DAILY')", name=op.f("ck_loan_interest_basis")
        ),
        sa.CheckConstraint("principal > 0", name=op.f("ck_loan_principal")),
        sa.CheckConstraint("annual_rate >= 0 AND annual_rate < 100", name=op.f("ck_loan_rate")),
        sa.CheckConstraint("term_months BETWEEN 1 AND 600", name=op.f("ck_loan_term")),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["account.id"],
            name=op.f("fk_loan_account_id_account"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["payment_account_id"],
            ["account.id"],
            name=op.f("fk_loan_payment_account_id_account"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["interest_category_id"],
            ["account.id"],
            name=op.f("fk_loan_interest_category_id_account"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_loan")),
        sa.UniqueConstraint("account_id", name=op.f("uq_loan_account_id")),
    )
    op.create_table(
        "loan_rate_change",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("loan_id", sa.Integer(), nullable=False),
        sa.Column("effective", sa.Date(), nullable=False),
        sa.Column("annual_rate", sa.Numeric(9, 4), nullable=False),
        sa.Column("instalment", sa.Numeric(19, 4), nullable=True),
        sa.ForeignKeyConstraint(
            ["loan_id"],
            ["loan.id"],
            name=op.f("fk_loan_rate_change_loan_id_loan"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_loan_rate_change")),
        sa.UniqueConstraint("loan_id", "effective", name=op.f("uq_loan_rate_change_loan_id")),
    )
    op.add_column("schedule", sa.Column("loan_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        op.f("fk_schedule_loan_id_loan"),
        "schedule",
        "loan",
        ["loan_id"],
        ["id"],
        ondelete="CASCADE",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("fk_schedule_loan_id_loan"), "schedule", type_="foreignkey")
    op.drop_column("schedule", "loan_id")
    op.drop_table("loan_rate_change")
    op.drop_table("loan")
