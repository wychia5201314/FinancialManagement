"""budget: monthly amounts per category, rollover and 50/30/20 settings, savings goals

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-10 15:31:55.389577
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# 50/30/20 groups for the default categories (migration 0002). Children inherit their
# parent's group unless they have their own.
DEFAULT_GROUPS = {
    "NEEDS": [
        "Housing",
        "Utilities",
        "Food",
        "Transport",
        "Health",
        "Insurance",
        "Education",
        "Family",
        "Financial",
    ],
    "WANTS": ["Personal", "Lifestyle", "Giving", "Food : Dining Out", "Food : Food Delivery"],
    "TAX": ["Taxes"],
}


def seed(conn) -> None:
    """Give the default categories their 50/30/20 group. Also used by the tests."""
    for grp, names in DEFAULT_GROUPS.items():
        for name in names:
            parent, _, child = name.partition(" : ")
            if child:
                row = conn.execute(
                    sa.text(
                        "SELECT c.id FROM account c JOIN account p ON p.id = c.parent_id "
                        "WHERE p.parent_id IS NULL AND p.name = :p AND c.name = :c "
                        "AND c.type = 'EXPENSE'"
                    ),
                    {"p": parent, "c": child},
                ).first()
            else:
                row = conn.execute(
                    sa.text(
                        "SELECT id FROM account WHERE parent_id IS NULL AND name = :n "
                        "AND type = 'EXPENSE'"
                    ),
                    {"n": name},
                ).first()
            if row:
                conn.execute(
                    sa.text(
                        "INSERT INTO budget_setting (category_id, rollover, grp) "
                        "VALUES (:id, false, :g) ON CONFLICT DO NOTHING"
                    ),
                    {"id": row[0], "g": grp},
                )


revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "goal",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("kind", sa.String(length=10), nullable=False),
        sa.Column("target_amount", sa.Numeric(precision=19, scale=4), nullable=True),
        sa.Column("emergency_months", sa.Integer(), nullable=False),
        sa.Column("target_date", sa.Date(), nullable=True),
        sa.Column("account_ids", sa.ARRAY(sa.Integer()), nullable=False),
        sa.Column("saved_manual", sa.Numeric(precision=19, scale=4), nullable=False),
        sa.Column("note", sa.String(), nullable=True),
        sa.Column("is_archived", sa.Boolean(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind = 'EMERGENCY' OR target_amount > 0", name=op.f("ck_goal_has_target")
        ),
        sa.CheckConstraint("kind IN ('TARGET', 'EMERGENCY')", name=op.f("ck_goal_kind")),
        sa.CheckConstraint("emergency_months BETWEEN 1 AND 24", name=op.f("ck_goal_months")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_goal")),
    )
    op.create_table(
        "budget_line",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=False),
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=19, scale=4), nullable=False),
        sa.CheckConstraint("amount >= 0", name=op.f("ck_budget_line_not_negative")),
        sa.CheckConstraint(
            "extract(day from month) = 1", name=op.f("ck_budget_line_first_of_month")
        ),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["account.id"],
            name=op.f("fk_budget_line_category_id_account"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_budget_line")),
        sa.UniqueConstraint("category_id", "month", name=op.f("uq_budget_line_category_id")),
    )
    op.create_table(
        "budget_setting",
        sa.Column("category_id", sa.Integer(), nullable=False),
        sa.Column("rollover", sa.Boolean(), nullable=False),
        sa.Column("grp", sa.String(length=8), nullable=True),
        sa.CheckConstraint(
            "grp IS NULL OR grp IN ('NEEDS', 'WANTS', 'TAX')", name=op.f("ck_budget_setting_grp")
        ),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["account.id"],
            name=op.f("fk_budget_setting_category_id_account"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("category_id", name=op.f("pk_budget_setting")),
    )
    seed(op.get_bind())


def downgrade() -> None:
    op.drop_table("budget_setting")
    op.drop_table("budget_line")
    op.drop_table("goal")
