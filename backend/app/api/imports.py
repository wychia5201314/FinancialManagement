"""Imports: Quicken QIF migration and bank statement CSV and PDF files."""

from typing import Any

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.db import get_db
from app.models import ImportBatch, User
from app.services import csv_import, qif_import
from app.services.ledger import LedgerError

router = APIRouter(prefix="/api/imports", tags=["imports"])

MAX_UPLOAD = 20 * 1024 * 1024  # 10 years of Quicken history is a few MB


class BatchOut(BaseModel):
    id: int
    kind: str
    filename: str
    status: str
    account_id: int | None
    options: dict[str, Any]
    staged: dict[str, Any]
    result: dict[str, Any] | None
    created_at: str
    committed_at: str | None
    undone_at: str | None


class BatchListItem(BaseModel):
    id: int
    kind: str
    filename: str
    status: str
    created_at: str
    committed_at: str | None
    undone_at: str | None
    result: dict[str, Any] | None


class QifOptionsIn(BaseModel):
    date_order: str | None = None
    accounts: dict[str, dict[str, Any]] | None = None
    categories: dict[str, dict[str, Any]] | None = None
    skip_duplicates: bool | None = None


class VerificationIn(BaseModel):
    # Quicken account name -> {"YYYY-12-31": "1234.56" or null}
    quicken: dict[str, dict[str, str | None]]


def _iso(dt) -> str | None:
    return dt.isoformat() if dt else None


def batch_out(b: ImportBatch) -> BatchOut:
    return BatchOut(
        id=b.id,
        kind=b.kind,
        filename=b.filename,
        status=b.status,
        account_id=b.account_id,
        options=b.options or {},
        staged=b.staged or {},
        result=b.result,
        created_at=b.created_at.isoformat(),
        committed_at=_iso(b.committed_at),
        undone_at=_iso(b.undone_at),
    )


async def read_upload(file: UploadFile) -> bytes:
    data = await file.read(MAX_UPLOAD + 1)
    if len(data) > MAX_UPLOAD:
        raise LedgerError("The file is larger than 20 MB.", 413)
    if not data.strip():
        raise LedgerError("The file is empty.")
    return data


@router.get("", response_model=list[BatchListItem])
def list_batches(db: Session = Depends(get_db), _user: User = Depends(current_user)):
    rows = db.scalars(select(ImportBatch).order_by(ImportBatch.id.desc()).limit(200))
    return [
        BatchListItem(
            id=b.id,
            kind=b.kind,
            filename=b.filename,
            status=b.status,
            created_at=b.created_at.isoformat(),
            committed_at=_iso(b.committed_at),
            undone_at=_iso(b.undone_at),
            result=b.result,
        )
        for b in rows
    ]


@router.post("/qif", response_model=BatchOut, status_code=201)
async def upload_qif(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    data = await read_upload(file)
    batch = qif_import.stage(db, file.filename or "quicken.qif", data, user.id)
    db.commit()
    return batch_out(batch)


@router.post("/csv", response_model=BatchOut, status_code=201)
async def upload_csv(
    file: UploadFile = File(...),
    account_id: int = Form(...),
    profile_id: int | None = Form(default=None),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    data = await read_upload(file)
    batch = csv_import.stage(
        db, file.filename or "statement.csv", data, account_id, profile_id, user.id
    )
    db.commit()
    return batch_out(batch)


@router.post("/pdf", response_model=BatchOut, status_code=201)
async def upload_pdf(
    file: UploadFile = File(...),
    account_id: int = Form(...),
    password: str = Form(default="", max_length=100),
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    data = await read_upload(file)
    batch = csv_import.stage_pdf(
        db, file.filename or "statement.pdf", data, account_id, password, user.id
    )
    db.commit()
    return batch_out(batch)


@router.get("/{batch_id}", response_model=BatchOut)
def get_batch(batch_id: int, db: Session = Depends(get_db), _user: User = Depends(current_user)):
    return batch_out(qif_import.get_batch(db, batch_id))


@router.put("/{batch_id}/qif-options", response_model=BatchOut)
def set_qif_options(
    batch_id: int,
    body: QifOptionsIn,
    db: Session = Depends(get_db),
    _user: User = Depends(current_user),
):
    batch = qif_import.set_options(db, batch_id, body.model_dump(exclude_none=True))
    db.commit()
    return batch_out(batch)


@router.put("/{batch_id}/csv-options", response_model=BatchOut)
def set_csv_options(
    batch_id: int,
    body: csv_import.CsvOptionsIn,
    db: Session = Depends(get_db),
    _user: User = Depends(current_user),
):
    batch = csv_import.set_options(db, batch_id, body)
    db.commit()
    return batch_out(batch)


@router.post("/{batch_id}/commit", response_model=BatchOut)
def commit_batch(
    batch_id: int,
    body: csv_import.CsvCommitIn | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    batch = qif_import.get_batch(db, batch_id)
    if batch.kind == "QIF":
        batch = qif_import.commit(db, batch_id, user.id)
    else:
        batch = csv_import.commit(db, batch_id, body or csv_import.CsvCommitIn(), user.id)
    db.commit()
    return batch_out(batch)


@router.post("/{batch_id}/undo", response_model=BatchOut)
def undo_batch(batch_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    batch = qif_import.undo(db, batch_id, user.id)
    db.commit()
    return batch_out(batch)


@router.delete("/{batch_id}", status_code=204)
def discard_batch(batch_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    qif_import.discard(db, batch_id, user.id)
    db.commit()
    return Response(status_code=204)


@router.get("/{batch_id}/verification")
def get_verification(
    batch_id: int, db: Session = Depends(get_db), _user: User = Depends(current_user)
):
    return qif_import.verification(db, batch_id)


@router.put("/{batch_id}/verification")
def put_verification(
    batch_id: int,
    body: VerificationIn,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    out = qif_import.set_verification(db, batch_id, body.quicken, user.id)
    db.commit()
    return out
