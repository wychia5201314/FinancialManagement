"""Commute: SimplyGo card trips from screenshots, and the commute report."""

from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, File, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.db import get_db
from app.models import User
from app.services import commute, receipts
from app.services.ledger import LedgerError

router = APIRouter(prefix="/api/commute", tags=["commute"])


def _today() -> date:
    return date.today()


class SettingsIn(BaseModel):
    card_account_id: int
    fare_category_id: int
    topup_account_id: int | None = None
    group: Literal["day", "trip"] = "day"


class TripIn(BaseModel):
    kind: Literal["FARE", "TOPUP"]
    date: date
    time: str | None = Field(default=None, pattern=r"^\d{2}:\d{2}$")
    mode: str | None = Field(default=None, max_length=40)
    route: str | None = Field(default=None, max_length=200)
    amount: str = Field(pattern=r"^\d{1,6}(\.\d{1,2})?$")


class RecordIn(BaseModel):
    trips: list[TripIn] = Field(min_length=1, max_length=2000)


@router.get("")
def get_report(db: Session = Depends(get_db), _user: User = Depends(current_user)):
    return commute.report(db, _today())


@router.put("/settings")
def put_settings(
    body: SettingsIn, db: Session = Depends(get_db), _user: User = Depends(current_user)
):
    s = commute.save_settings(db, body.model_dump())
    db.commit()
    return s


@router.post("/read")
async def read(
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
    _user: User = Depends(current_user),
):
    if len(files) > 20:
        raise LedgerError("Up to 20 screenshots at a time.")
    images = []
    for f in files:
        data = await f.read(receipts.MAX_BYTES + 1)
        if len(data) > receipts.MAX_BYTES:
            raise LedgerError(f"{f.filename}: files can be up to 10 MB.", 413)
        images.append((f.filename or "screenshot", data))
    return commute.read_screens(db, images, _today())


@router.post("/record")
def record(body: RecordIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    trips = [
        {**t.model_dump(), "date": t.date.isoformat(), "amount": f"{float(t.amount):.2f}"}
        for t in body.trips
    ]
    r = commute.record(db, trips, user.id)
    db.commit()
    return r
