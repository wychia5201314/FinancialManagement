"""tax reliefs: LHDN relief caps per year of assessment, what counts towards them, manual claims

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-10 16:09:53.783439
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

CHECK = "Default from published YA 2025 guides: check against LHDN before filing."

# (code, name, cap, parent_code, kind). Order follows the e-Filing form.
RELIEFS_2025 = [
    ("INDIVIDUAL", "Individual and dependent relatives", "9000", None, "AUTO"),
    (
        "PARENTS_MEDICAL",
        "Medical, special needs and carer expenses for parents",
        "8000",
        None,
        "CLAIM",
    ),
    (
        "DISABLED_EQUIPMENT",
        "Basic supporting equipment for a disabled person",
        "6000",
        None,
        "CLAIM",
    ),
    ("DISABLED_SELF", "Disabled individual", "7000", None, "CLAIM"),
    ("EDUCATION_SELF", "Education fees (self), incl. upskilling courses", "7000", None, "CLAIM"),
    ("MEDICAL", "Medical expenses: serious diseases, fertility and others", "10000", None, "CLAIM"),
    ("MEDICAL_VACCINATION", "Vaccination", "1000", "MEDICAL", "CLAIM"),
    ("MEDICAL_DENTAL", "Dental examination and treatment", "1000", "MEDICAL", "CLAIM"),
    ("MEDICAL_EXAM", "Full medical check-up, screening, mental health", "1000", "MEDICAL", "CLAIM"),
    (
        "CHILD_LEARNING",
        "Child learning disability assessment and intervention",
        "6000",
        "MEDICAL",
        "CLAIM",
    ),
    ("LIFESTYLE", "Lifestyle: books, computer, phone, internet, courses", "2500", None, "CLAIM"),
    ("LIFESTYLE_SPORTS", "Lifestyle: sports equipment, gym, facilities", "1000", None, "CLAIM"),
    ("BREASTFEEDING", "Breastfeeding equipment", "1000", None, "CLAIM"),
    ("CHILDCARE", "Childcare centre and kindergarten fees", "3000", None, "CLAIM"),
    ("SSPN", "SSPN net deposit", "8000", None, "CLAIM"),
    ("SPOUSE", "Husband / wife / alimony", "4000", None, "CLAIM"),
    ("CHILD", "Children (enter each child's relief)", None, None, "CLAIM"),
    ("EPF", "EPF contributions (employee share)", "4000", None, "CLAIM"),
    ("LIFE_INSURANCE", "Life insurance / family takaful", "3000", None, "CLAIM"),
    ("PRS", "Private Retirement Scheme and deferred annuity", "3000", None, "CLAIM"),
    ("EDU_MED_INSURANCE", "Education and medical insurance", "4000", None, "CLAIM"),
    ("SOCSO", "SOCSO and EIS contributions", "350", None, "CLAIM"),
    ("EV_CHARGING", "EV charging equipment, composting machine", "2500", None, "CLAIM"),
    (
        "HOUSING_LOAN_INTEREST",
        "Housing loan interest, first home (SPA 2025-2027)",
        "7000",
        None,
        "CLAIM",
    ),
]

# Default categories (migration 0002) that count towards a relief.
DEFAULT_MAPS = {
    "Insurance : Life Insurance": "LIFE_INSURANCE",
    "Insurance : Takaful": "LIFE_INSURANCE",
    "Health : Medical Insurance": "EDU_MED_INSURANCE",
    "Health : Dental": "MEDICAL_DENTAL",
    "Taxes : SOCSO & EIS": "SOCSO",
    "Family : Childcare": "CHILDCARE",
    "Education : Course Fees": "EDUCATION_SELF",
    "Education : Books": "LIFESTYLE",
    "Personal : Electronics": "LIFESTYLE",
    "Utilities : Internet": "LIFESTYLE",
    "Personal : Sports & Fitness": "LIFESTYLE_SPORTS",
}


def seed(conn) -> None:
    """YA 2025 reliefs and the default category links. Also used by the tests."""
    for i, (code, name, cap, parent, kind) in enumerate(RELIEFS_2025):
        conn.execute(
            sa.text(
                "INSERT INTO tax_relief (ya, code, name, cap, parent_code, kind, note, sort_order)"
                " VALUES (2025, :c, :n, :cap, :p, :k, :note, :o) ON CONFLICT DO NOTHING"
            ),
            {"c": code, "n": name, "cap": cap, "p": parent, "k": kind, "note": CHECK, "o": i},
        )
    for full, code in DEFAULT_MAPS.items():
        parent, child = full.split(" : ")
        row = conn.execute(
            sa.text(
                "SELECT c.id FROM account c JOIN account p ON p.id = c.parent_id"
                " WHERE p.parent_id IS NULL AND p.name = :p AND c.name = :c"
            ),
            {"p": parent, "c": child},
        ).first()
        if row:
            conn.execute(
                sa.text(
                    "INSERT INTO tax_relief_map (relief_code, category_id) VALUES (:r, :id)"
                    " ON CONFLICT DO NOTHING"
                ),
                {"r": code, "id": row[0]},
            )


revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "tax_claim",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("ya", sa.Integer(), nullable=False),
        sa.Column("relief_code", sa.String(length=32), nullable=False),
        sa.Column("amount", sa.Numeric(precision=19, scale=4), nullable=False),
        sa.Column("note", sa.String(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tax_claim")),
    )
    op.create_table(
        "tax_relief",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("ya", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("cap", sa.Numeric(precision=19, scale=4), nullable=True),
        sa.Column("parent_code", sa.String(length=32), nullable=True),
        sa.Column("kind", sa.String(length=8), nullable=False),
        sa.Column("note", sa.String(), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.CheckConstraint("kind IN ('CLAIM', 'AUTO')", name=op.f("ck_tax_relief_kind")),
        sa.CheckConstraint("cap IS NULL OR cap >= 0", name=op.f("ck_tax_relief_cap")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tax_relief")),
        sa.UniqueConstraint("ya", "code", name=op.f("uq_tax_relief_ya")),
    )
    op.create_table(
        "tax_relief_map",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("relief_code", sa.String(length=32), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=True),
        sa.Column("tag_id", sa.BigInteger(), nullable=True),
        sa.Column("account_id", sa.Integer(), nullable=True),
        sa.CheckConstraint(
            "(category_id IS NOT NULL)::int + (tag_id IS NOT NULL)::int + (account_id IS NOT NULL)::int = 1",
            name=op.f("ck_tax_relief_map_one_source"),
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["account.id"],
            name=op.f("fk_tax_relief_map_account_id_account"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["account.id"],
            name=op.f("fk_tax_relief_map_category_id_account"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tag_id"], ["tag.id"], name=op.f("fk_tax_relief_map_tag_id_tag"), ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tax_relief_map")),
        sa.UniqueConstraint("account_id", name=op.f("uq_tax_relief_map_account_id")),
        sa.UniqueConstraint("category_id", name=op.f("uq_tax_relief_map_category_id")),
        sa.UniqueConstraint("tag_id", name=op.f("uq_tax_relief_map_tag_id")),
    )
    seed(op.get_bind())


def downgrade() -> None:
    op.drop_table("tax_relief_map")
    op.drop_table("tax_relief")
    op.drop_table("tax_claim")
