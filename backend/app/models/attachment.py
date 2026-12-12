"""Receipts and documents attached to transactions.

Files are kept in the database, so the nightly (encrypted, off-site) backup includes
them with no extra step. Photos are shrunk in the browser before upload.
"""

from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, LargeBinary, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, deferred, mapped_column

from app.models.base import Base

ATTACHMENT_TYPES = ("image/jpeg", "image/png", "image/webp", "application/pdf")


class Attachment(Base):
    __tablename__ = "attachment"
    __table_args__ = (
        CheckConstraint(f"content_type IN {ATTACHMENT_TYPES}", name="content_type"),
        CheckConstraint("size > 0", name="size"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    # Empty while the receipt waits in the inbox for its transaction.
    txn_id: Mapped[int | None] = mapped_column(ForeignKey("txn.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(200))
    content_type: Mapped[str] = mapped_column(String(40))
    size: Mapped[int]
    sha256: Mapped[str] = mapped_column(String(64), index=True)
    data: Mapped[bytes] = deferred(mapped_column(LargeBinary))
    # Text read from the receipt, and what was found in it (merchant, date, total).
    ocr_text: Mapped[str | None]
    ocr_fields: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
