"""Receipts and documents: upload, read, view, link to transactions."""

from datetime import date
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Query, Response, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.db import get_db
from app.models import Attachment, User
from app.services import receipts

router = APIRouter(prefix="/api/attachments", tags=["attachments"])


def _today() -> date:
    return date.today()


class LinkIn(BaseModel):
    txn_id: int | None


@router.post("", status_code=201)
async def upload(
    file: UploadFile = File(...),
    txn_id: int | None = Form(default=None),
    read: bool = Form(default=True),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    data = await file.read(receipts.MAX_BYTES + 1)
    a = receipts.add(db, data, file.filename or "receipt", user.id, _today(), txn_id, read)
    db.commit()
    return receipts.attachment_out(a)


@router.get("")
def list_attachments(
    txn_id: int | None = None,
    inbox: bool = False,
    db: Session = Depends(get_db),
    _user: User = Depends(current_user),
):
    q = select(Attachment).order_by(Attachment.created_at.desc())
    if txn_id is not None:
        q = q.where(Attachment.txn_id == txn_id)
    elif inbox:
        q = q.where(Attachment.txn_id.is_(None))
    else:
        q = q.limit(200)
    return [receipts.attachment_out(a) for a in db.scalars(q)]


@router.get("/status")
def status(_user: User = Depends(current_user)):
    return {"ocr": receipts.ocr_available(), "max_bytes": receipts.MAX_BYTES}


@router.get("/{attachment_id}/file")
def download(
    attachment_id: int,
    db: Session = Depends(get_db),
    _user: User = Depends(current_user),
):
    a = receipts.get(db, attachment_id)
    headers = {
        "Content-Disposition": f"inline; filename*=UTF-8''{quote(a.filename)}",
        "Cache-Control": "private, max-age=3600",
        "X-Content-Type-Options": "nosniff",
    }
    if a.content_type.startswith("image/"):
        headers["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; sandbox"
    return Response(a.data, media_type=a.content_type, headers=headers)


@router.get("/{attachment_id}/text")
def text(attachment_id: int, db: Session = Depends(get_db), _user: User = Depends(current_user)):
    a = receipts.get(db, attachment_id)
    return {"text": a.ocr_text, "fields": a.ocr_fields}


@router.post("/{attachment_id}/read")
def reread(attachment_id: int, db: Session = Depends(get_db), _user: User = Depends(current_user)):
    a = receipts.get(db, attachment_id)
    receipts.run_ocr(db, a, _today())
    db.commit()
    return receipts.attachment_out(a)


@router.get("/{attachment_id}/matches")
def matches(attachment_id: int, db: Session = Depends(get_db), _user: User = Depends(current_user)):
    return receipts.matches(db, receipts.get(db, attachment_id))


@router.put("/{attachment_id}")
def link(
    attachment_id: int,
    body: LinkIn,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    a = receipts.link(db, receipts.get(db, attachment_id), body.txn_id, user.id)
    db.commit()
    return receipts.attachment_out(a)


@router.delete("/{attachment_id}", status_code=204)
def delete(attachment_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    receipts.remove(db, receipts.get(db, attachment_id), user.id)
    db.commit()
    return Response(status_code=204)


@router.get("/by-txn/counts")
def by_txn_counts(
    ids: str = Query(max_length=5000),
    db: Session = Depends(get_db),
    _user: User = Depends(current_user),
):
    txn_ids = [int(x) for x in ids.split(",") if x.strip().isdigit()][:1000]
    return {str(k): v for k, v in receipts.counts(db, txn_ids).items()}
