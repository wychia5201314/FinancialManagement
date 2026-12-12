"""price feed: a quote symbol per security for automatic daily prices

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-12 09:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("security", sa.Column("quote_symbol", sa.String(length=32), nullable=True))


def downgrade() -> None:
    op.drop_column("security", "quote_symbol")
