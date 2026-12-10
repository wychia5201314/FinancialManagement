"""imports: QIF and CSV import batches, CSV profiles and auto-categorisation rules

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-09 14:43:23.846932
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:

    op.create_table(
        "csv_profile",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("options", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_csv_profile")),
        sa.UniqueConstraint("name", name=op.f("uq_csv_profile_name")),
    )
    op.create_table(
        "import_batch",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=True),
        sa.Column("raw_text", sa.Text(), nullable=False),
        sa.Column("options", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("staged", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("verification", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("committed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("undone_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("kind IN ('QIF', 'CSV')", name=op.f("ck_import_batch_kind")),
        sa.CheckConstraint(
            "status IN ('STAGED', 'COMMITTED', 'UNDONE')", name=op.f("ck_import_batch_status")
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["account.id"],
            name=op.f("fk_import_batch_account_id_account"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_import_batch")),
    )
    op.create_table(
        "import_rule",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("match_op", sa.String(length=16), nullable=False),
        sa.Column("match_value", sa.String(length=200), nullable=False),
        sa.Column("set_payee", sa.String(length=200), nullable=True),
        sa.Column("set_account_id", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "match_op IN ('contains', 'starts_with', 'equals')",
            name=op.f("ck_import_rule_match_op"),
        ),
        sa.ForeignKeyConstraint(
            ["set_account_id"],
            ["account.id"],
            name=op.f("fk_import_rule_set_account_id_account"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_import_rule")),
    )
    op.add_column("account", sa.Column("import_batch_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        op.f("fk_account_import_batch_id_import_batch"),
        "account",
        "import_batch",
        ["import_batch_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column("payee", sa.Column("import_batch_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        op.f("fk_payee_import_batch_id_import_batch"),
        "payee",
        "import_batch",
        ["import_batch_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column("txn", sa.Column("import_batch_id", sa.Integer(), nullable=True))
    op.add_column("txn", sa.Column("import_ref", sa.String(length=64), nullable=True))
    op.create_index(op.f("ix_txn_import_batch_id"), "txn", ["import_batch_id"], unique=False)
    op.create_index(op.f("ix_txn_import_ref"), "txn", ["import_ref"], unique=False)
    op.create_foreign_key(
        op.f("fk_txn_import_batch_id_import_batch"),
        "txn",
        "import_batch",
        ["import_batch_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:

    op.drop_constraint(op.f("fk_txn_import_batch_id_import_batch"), "txn", type_="foreignkey")
    op.drop_index(op.f("ix_txn_import_ref"), table_name="txn")
    op.drop_index(op.f("ix_txn_import_batch_id"), table_name="txn")
    op.drop_column("txn", "import_ref")
    op.drop_column("txn", "import_batch_id")
    op.drop_constraint(op.f("fk_payee_import_batch_id_import_batch"), "payee", type_="foreignkey")
    op.drop_column("payee", "import_batch_id")
    op.drop_constraint(
        op.f("fk_account_import_batch_id_import_batch"), "account", type_="foreignkey"
    )
    op.drop_column("account", "import_batch_id")
    op.drop_table("import_rule")
    op.drop_table("import_batch")
    op.drop_table("csv_profile")
