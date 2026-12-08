"""ledger: accounts, categories, payees, tags, transactions and postings

Also installs the trigger that keeps every transaction balanced, and seeds the
system accounts and a default set of Malaysian income and expense categories.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-08 23:40:05.990588
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

BALANCE_TRIGGER = """
CREATE FUNCTION check_txn_balanced() RETURNS trigger AS $$
DECLARE
    t_id BIGINT;
    n INT;
    total NUMERIC;
BEGIN
    IF TG_TABLE_NAME = 'txn' THEN
        t_id := NEW.id;
    ELSIF TG_OP = 'DELETE' THEN
        t_id := OLD.txn_id;
    ELSE
        t_id := NEW.txn_id;
    END IF;
    -- A posting moved between transactions: check the one it left too.
    -- (Nested IFs: PL/pgSQL does not promise to short-circuit AND.)
    IF TG_TABLE_NAME = 'posting' AND TG_OP = 'UPDATE' THEN
        IF OLD.txn_id <> NEW.txn_id THEN
            SELECT count(*), coalesce(sum(amount), 0) INTO n, total
              FROM posting WHERE txn_id = OLD.txn_id;
            IF EXISTS (SELECT 1 FROM txn WHERE id = OLD.txn_id) AND (n < 2 OR total <> 0) THEN
                RAISE EXCEPTION 'Transaction % is unbalanced (% postings, total %)',
                    OLD.txn_id, n, total USING ERRCODE = 'check_violation';
            END IF;
        END IF;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM txn WHERE id = t_id) THEN
        RETURN NULL;  -- the transaction itself was deleted
    END IF;
    SELECT count(*), coalesce(sum(amount), 0) INTO n, total FROM posting WHERE txn_id = t_id;
    IF n < 2 OR total <> 0 THEN
        RAISE EXCEPTION 'Transaction % is unbalanced (% postings, total %)', t_id, n, total
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NULL;
END;
$$ LANGUAGE plpgsql;

-- Checked at COMMIT, so a transaction and its postings can be written in any order.
CREATE CONSTRAINT TRIGGER posting_balanced
    AFTER INSERT OR UPDATE OR DELETE ON posting
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION check_txn_balanced();

CREATE CONSTRAINT TRIGGER txn_has_postings
    AFTER INSERT ON txn
    DEFERRABLE INITIALLY DEFERRED
    FOR EACH ROW EXECUTE FUNCTION check_txn_balanced();
"""

SYSTEM_ACCOUNTS = [
    # (system_code, name, type, subtype)
    ("OPENING_BALANCE", "Opening Balance Equity", "EQUITY", "OPENING_BALANCE"),
    ("UNCATEGORISED_EXPENSE", "Uncategorised", "EXPENSE", "CATEGORY"),
    ("UNCATEGORISED_INCOME", "Uncategorised Income", "INCOME", "CATEGORY"),
]

DEFAULT_CATEGORIES = {
    "INCOME": {
        "Salary": [],
        "Bonus": [],
        "Commission": [],
        "Dividends": [],
        "Interest": [],
        "Rental Income": [],
        "Refunds & Rebates": [],
        "Gifts Received": [],
        "Other Income": [],
    },
    "EXPENSE": {
        "Housing": [
            "Rent",
            "Mortgage Interest",
            "Assessment & Quit Rent",
            "Maintenance & Sinking Fund",
            "Home Repairs",
            "Home Insurance",
        ],
        "Utilities": ["Electricity", "Water", "Internet", "Mobile Phone", "Gas"],
        "Food": ["Groceries", "Dining Out", "Food Delivery"],
        "Transport": [
            "Fuel",
            "Tolls",
            "Parking",
            "Public Transport",
            "Ride-hailing",
            "Car Service & Repairs",
            "Road Tax",
            "Car Insurance",
            "Car Loan Interest",
        ],
        "Health": ["Medical", "Dental", "Pharmacy", "Medical Insurance"],
        "Insurance": ["Life Insurance", "Takaful"],
        "Education": ["Course Fees", "Books"],
        "Family": ["Childcare", "Children", "Parents Support"],
        "Personal": ["Clothing", "Personal Care", "Sports & Fitness", "Electronics"],
        "Lifestyle": ["Entertainment", "Travel", "Hobbies", "Subscriptions"],
        "Giving": ["Zakat", "Donations", "Gifts Given"],
        "Taxes": ["Income Tax (PCB)", "SOCSO & EIS"],
        "Financial": ["Bank Fees", "Interest Paid"],
    },
}


revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "account",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("parent_id", sa.Integer(), nullable=True),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("type", sa.String(length=16), nullable=False),
        sa.Column("subtype", sa.String(length=32), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("note", sa.String(), nullable=True),
        sa.Column("system_code", sa.String(length=32), nullable=True),
        sa.Column("is_closed", sa.Boolean(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "type IN ('ASSET', 'LIABILITY', 'EQUITY', 'INCOME', 'EXPENSE')",
            name=op.f("ck_account_type"),
        ),
        sa.CheckConstraint("parent_id <> id", name=op.f("ck_account_not_own_parent")),
        sa.ForeignKeyConstraint(
            ["parent_id"],
            ["account.id"],
            name=op.f("fk_account_parent_id_account"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_account")),
        sa.UniqueConstraint("system_code", name=op.f("uq_account_system_code")),
    )
    op.create_index(
        "uq_account_parent_name",
        "account",
        [sa.text("coalesce(parent_id, 0)"), sa.text("lower(name)")],
        unique=True,
    )
    op.create_table(
        "tag",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tag")),
    )
    op.create_index("uq_tag_name", "tag", [sa.text("lower(name)")], unique=True)
    op.create_table(
        "payee",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("default_account_id", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["default_account_id"],
            ["account.id"],
            name=op.f("fk_payee_default_account_id_account"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payee")),
    )
    op.create_index("uq_payee_name", "payee", [sa.text("lower(name)")], unique=True)
    op.create_table(
        "txn",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("txn_date", sa.Date(), nullable=False),
        sa.Column("payee_id", sa.Integer(), nullable=True),
        sa.Column("memo", sa.String(), nullable=True),
        sa.Column("reference", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=8), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("status IN ('POSTED', 'VOID')", name=op.f("ck_txn_status")),
        sa.ForeignKeyConstraint(
            ["payee_id"], ["payee.id"], name=op.f("fk_txn_payee_id_payee"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_txn")),
    )
    op.create_index(op.f("ix_txn_payee_id"), "txn", ["payee_id"], unique=False)
    op.create_index(op.f("ix_txn_txn_date"), "txn", ["txn_date"], unique=False)
    op.create_table(
        "posting",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("txn_id", sa.BigInteger(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=19, scale=4), nullable=False),
        sa.Column("memo", sa.String(), nullable=True),
        sa.Column("cleared", sa.String(length=1), nullable=False),
        sa.CheckConstraint("cleared IN ('U', 'C', 'R')", name=op.f("ck_posting_cleared")),
        sa.CheckConstraint("amount <> 0", name=op.f("ck_posting_nonzero")),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["account.id"],
            name=op.f("fk_posting_account_id_account"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["txn_id"], ["txn.id"], name=op.f("fk_posting_txn_id_txn"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_posting")),
    )
    op.create_index("ix_posting_account_txn", "posting", ["account_id", "txn_id"], unique=False)
    op.create_index(op.f("ix_posting_txn_id"), "posting", ["txn_id"], unique=False)
    op.create_table(
        "txn_tag",
        sa.Column("txn_id", sa.BigInteger(), nullable=False),
        sa.Column("tag_id", sa.BigInteger(), nullable=False),
        sa.ForeignKeyConstraint(
            ["tag_id"], ["tag.id"], name=op.f("fk_txn_tag_tag_id_tag"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["txn_id"], ["txn.id"], name=op.f("fk_txn_tag_txn_id_txn"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("txn_id", "tag_id", name=op.f("pk_txn_tag")),
    )
    op.execute(BALANCE_TRIGGER)
    seed(op.get_bind())


def seed(conn) -> None:
    """Insert the system accounts and default categories (also used by the tests)."""
    insert = sa.text(
        "INSERT INTO account (parent_id, name, type, subtype, currency, system_code,"
        " is_closed, sort_order) VALUES (:parent, :name, :type, :subtype, 'MYR', :code,"
        " false, :sort) RETURNING id"
    )
    for i, (code, name, type_, subtype) in enumerate(SYSTEM_ACCOUNTS):
        conn.execute(
            insert,
            dict(parent=None, name=name, type=type_, subtype=subtype, code=code, sort=1000 + i),
        )
    for type_, groups in DEFAULT_CATEGORIES.items():
        for g, (group, children) in enumerate(groups.items()):
            parent = conn.execute(
                insert,
                dict(parent=None, name=group, type=type_, subtype="CATEGORY", code=None, sort=g),
            ).scalar()
            for c, child in enumerate(children):
                conn.execute(
                    insert,
                    dict(
                        parent=parent, name=child, type=type_, subtype="CATEGORY", code=None, sort=c
                    ),
                )


def downgrade() -> None:
    op.execute("DROP TRIGGER txn_has_postings ON txn")
    op.execute("DROP TRIGGER posting_balanced ON posting")
    op.execute("DROP FUNCTION check_txn_balanced()")
    op.drop_table("txn_tag")
    op.drop_index(op.f("ix_posting_txn_id"), table_name="posting")
    op.drop_index("ix_posting_account_txn", table_name="posting")
    op.drop_table("posting")
    op.drop_index(op.f("ix_txn_txn_date"), table_name="txn")
    op.drop_index(op.f("ix_txn_payee_id"), table_name="txn")
    op.drop_table("txn")
    op.drop_index("uq_payee_name", table_name="payee")
    op.drop_table("payee")
    op.drop_index("uq_tag_name", table_name="tag")
    op.drop_table("tag")
    op.drop_index("uq_account_parent_name", table_name="account")
    op.drop_table("account")
