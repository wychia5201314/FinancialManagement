"""investments and currencies: securities, prices, investment actions, FX rates, foreign amounts

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-10 22:15:51.087486
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op


def seed(conn) -> None:
    """Income category for gains and losses on sales, and withholding tax on foreign
    dividends (under Taxes, so the 50/30/20 view treats it as tax). Used by the tests."""
    conn.execute(
        sa.text(
            "INSERT INTO account (name, type, subtype, currency, system_code, is_closed,"
            " sort_order, cost_method) VALUES ('Realised Gains', 'INCOME', 'CATEGORY', 'MYR',"
            " 'REALISED_GAINS', false, 0, 'AVERAGE') ON CONFLICT DO NOTHING"
        )
    )
    taxes = conn.execute(
        sa.text("SELECT id FROM account WHERE parent_id IS NULL AND name = 'Taxes'")
    ).first()
    if taxes:
        conn.execute(
            sa.text(
                "INSERT INTO account (name, type, subtype, currency, parent_id, is_closed,"
                " sort_order, cost_method) SELECT 'Withholding Tax', 'EXPENSE', 'CATEGORY',"
                " 'MYR', :p, false, 0, 'AVERAGE' WHERE NOT EXISTS (SELECT 1 FROM account"
                " WHERE parent_id = :p AND lower(name) = 'withholding tax')"
            ),
            {"p": taxes[0]},
        )


revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "fx_rate",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("rate_date", sa.Date(), nullable=False),
        sa.Column("rate", sa.Numeric(precision=19, scale=8), nullable=False),
        sa.CheckConstraint("rate > 0", name=op.f("ck_fx_rate_positive")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fx_rate")),
        sa.UniqueConstraint("currency", "rate_date", name=op.f("uq_fx_rate_currency")),
    )
    op.create_table(
        "security",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("symbol", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("exchange", sa.String(length=32), nullable=True),
        sa.Column("lot_size", sa.Integer(), nullable=False),
        sa.Column("note", sa.String(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "kind IN ('SHARE', 'UNIT_TRUST', 'ETF', 'REIT', 'BOND', 'OTHER')",
            name=op.f("ck_security_kind"),
        ),
        sa.CheckConstraint("lot_size >= 1", name=op.f("ck_security_lot_size")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_security")),
        sa.UniqueConstraint("symbol", name=op.f("uq_security_symbol")),
    )
    op.create_table(
        "security_price",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("security_id", sa.Integer(), nullable=False),
        sa.Column("price_date", sa.Date(), nullable=False),
        sa.Column("price", sa.Numeric(precision=19, scale=6), nullable=False),
        sa.CheckConstraint("price >= 0", name=op.f("ck_security_price_not_negative")),
        sa.ForeignKeyConstraint(
            ["security_id"],
            ["security.id"],
            name=op.f("fk_security_price_security_id_security"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_security_price")),
        sa.UniqueConstraint(
            "security_id", "price_date", name=op.f("uq_security_price_security_id")
        ),
    )
    op.create_table(
        "inv_txn",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("security_id", sa.Integer(), nullable=True),
        sa.Column("action", sa.String(length=12), nullable=False),
        sa.Column("trade_date", sa.Date(), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=24, scale=6), nullable=True),
        sa.Column("price", sa.Numeric(precision=19, scale=6), nullable=True),
        sa.Column("fees", sa.Numeric(precision=19, scale=4), nullable=False),
        sa.Column("amount", sa.Numeric(precision=19, scale=4), nullable=True),
        sa.Column("ratio", sa.Numeric(precision=24, scale=6), nullable=True),
        sa.Column("category_id", sa.Integer(), nullable=True),
        sa.Column("memo", sa.String(), nullable=True),
        sa.Column("txn_id", sa.BigInteger(), nullable=True),
        sa.Column("import_batch_id", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "action IN ('BUY', 'SELL', 'DIV', 'REINVEST', 'BONUS', 'SPLIT', 'SHARES_IN', 'SHARES_OUT', 'INTEREST', 'FEE')",
            name=op.f("ck_inv_txn_action"),
        ),
        sa.CheckConstraint("fees >= 0", name=op.f("ck_inv_txn_fees")),
        sa.CheckConstraint("quantity IS NULL OR quantity >= 0", name=op.f("ck_inv_txn_quantity")),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["account.id"],
            name=op.f("fk_inv_txn_account_id_account"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["account.id"],
            name=op.f("fk_inv_txn_category_id_account"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["import_batch_id"],
            ["import_batch.id"],
            name=op.f("fk_inv_txn_import_batch_id_import_batch"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["security_id"],
            ["security.id"],
            name=op.f("fk_inv_txn_security_id_security"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["txn_id"], ["txn.id"], name=op.f("fk_inv_txn_txn_id_txn"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inv_txn")),
    )
    op.create_index(op.f("ix_inv_txn_account_id"), "inv_txn", ["account_id"], unique=False)
    op.create_index(
        op.f("ix_inv_txn_import_batch_id"), "inv_txn", ["import_batch_id"], unique=False
    )
    op.add_column(
        "account",
        sa.Column("cost_method", sa.String(length=8), server_default="AVERAGE", nullable=False),
    )
    op.add_column(
        "posting", sa.Column("fx_amount", sa.Numeric(precision=19, scale=4), nullable=True)
    )
    op.create_check_constraint(
        op.f("ck_posting_fx_sign"),
        "posting",
        "fx_amount IS NULL OR (fx_amount <> 0 AND sign(fx_amount) = sign(amount))",
    )
    seed(op.get_bind())


def downgrade() -> None:
    conn = op.get_bind()
    conn.execute(sa.text("DELETE FROM account WHERE system_code = 'REALISED_GAINS'"))
    op.drop_constraint(op.f("ck_posting_fx_sign"), "posting", type_="check")
    op.drop_column("posting", "fx_amount")
    op.drop_column("account", "cost_method")
    op.drop_index(op.f("ix_inv_txn_import_batch_id"), table_name="inv_txn")
    op.drop_index(op.f("ix_inv_txn_account_id"), table_name="inv_txn")
    op.drop_table("inv_txn")
    op.drop_table("security_price")
    op.drop_table("security")
    op.drop_table("fx_rate")
