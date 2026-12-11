"""Controls: period lock, reconciliation, data check, scheduled transactions."""

from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.db import get_db
from app.models import Account, Schedule, User
from app.schemas.ledger import MoneyIn
from app.services import control
from app.services.ledger import LedgerError, full_names, period_lock

router = APIRouter(prefix="/api", tags=["controls"])


def _today() -> date:
    return date.today()


class LockIn(BaseModel):
    lock_date: date | None


class ReconcileIn(BaseModel):
    account_id: int
    statement_date: date
    statement_balance: MoneyIn  # in the account's currency; a card's balance owed is negative


class FinishIn(BaseModel):
    adjust: bool = False


class ScheduleIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    frequency: Literal["WEEKLY", "FORTNIGHTLY", "MONTHLY", "QUARTERLY", "HALF_YEARLY", "YEARLY"]
    next_date: date
    end_date: date | None = None
    auto_post: bool = False
    remind_days: int = Field(default=7, ge=0, le=60)
    is_active: bool = True
    template: dict[str, Any] | None = None
    from_txn_id: int | None = None  # copy the template from an existing transaction

    @field_validator("name")
    @classmethod
    def _strip(cls, v: str) -> str:
        return " ".join(v.split())


# ----------------------------------------------------------------------- lock


@router.get("/settings/lock")
def get_lock(db: Session = Depends(get_db), _user: User = Depends(current_user)):
    lock = period_lock(db)
    return {"lock_date": lock.isoformat() if lock else None}


@router.put("/settings/lock")
def put_lock(body: LockIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    control.set_lock(db, body.lock_date, user.id)
    db.commit()
    return {"lock_date": body.lock_date.isoformat() if body.lock_date else None}


# ----------------------------------------------------------------------- reconciliation


@router.post("/reconciliations", status_code=201)
def start(body: ReconcileIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    rec = control.start_reconciliation(
        db, body.account_id, body.statement_date, body.statement_balance, user.id
    )
    db.commit()
    return control.reconciliation_view(db, rec)


@router.get("/reconciliations/{rec_id}")
def view(rec_id: int, db: Session = Depends(get_db), _user: User = Depends(current_user)):
    return control.reconciliation_view(db, control.get_reconciliation(db, rec_id))


@router.post("/reconciliations/{rec_id}/finish")
def finish(
    rec_id: int, body: FinishIn, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    rec = control.finish_reconciliation(db, rec_id, body.adjust, user.id)
    db.commit()
    return control.reconciliation_view(db, rec)


@router.delete("/reconciliations/{rec_id}", status_code=204)
def cancel(rec_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    control.cancel_reconciliation(db, rec_id, user.id)
    db.commit()
    return Response(status_code=204)


@router.get("/accounts/{account_id}/reconciliations")
def account_history(
    account_id: int, db: Session = Depends(get_db), _user: User = Depends(current_user)
):
    from app.models import Reconciliation

    current = db.scalar(
        select(Reconciliation.id).where(
            Reconciliation.account_id == account_id, Reconciliation.status == "IN_PROGRESS"
        )
    )
    return {"in_progress_id": current, "history": control.history(db, account_id)}


@router.post("/accounts/{account_id}/reconciliations/undo-last")
def undo_last(account_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    rec = control.undo_last(db, account_id, user.id)
    db.commit()
    return {"undone": rec.id}


# ----------------------------------------------------------------------- system status


@router.get("/system/status")
def system_status(db: Session = Depends(get_db), _user: User = Depends(current_user)):
    from app.services.system import system_status as status

    return status(db)


# ----------------------------------------------------------------------- data check


@router.get("/data-check")
def data_check(db: Session = Depends(get_db), _user: User = Depends(current_user)):
    return control.data_check(db, _today())


# ----------------------------------------------------------------------- schedules


@router.get("/schedules")
def list_schedules(db: Session = Depends(get_db), _user: User = Depends(current_user)):
    names = full_names(list(db.scalars(select(Account))))
    rows = db.scalars(select(Schedule).order_by(Schedule.is_active.desc(), Schedule.next_date))
    return [control.schedule_out(db, s, names) for s in rows]


def _data(db: Session, body: ScheduleIn) -> dict[str, Any]:
    data = body.model_dump()
    if body.from_txn_id:
        data["template"] = control.template_from_txn(db, body.from_txn_id)
    if not data.get("template"):
        raise LedgerError("Give the transaction to repeat.")
    return data


@router.post("/schedules", status_code=201)
def create_schedule(
    body: ScheduleIn, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    s = control.save_schedule(db, None, _data(db, body), user.id)
    db.commit()
    return control.schedule_out(db, s, full_names(list(db.scalars(select(Account)))))


@router.put("/schedules/{sid}")
def update_schedule(
    sid: int, body: ScheduleIn, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    s = control.save_schedule(db, control.get_schedule(db, sid), _data(db, body), user.id)
    db.commit()
    return control.schedule_out(db, s, full_names(list(db.scalars(select(Account)))))


@router.delete("/schedules/{sid}", status_code=204)
def delete_schedule(sid: int, db: Session = Depends(get_db), _user: User = Depends(current_user)):
    db.delete(control.get_schedule(db, sid))
    db.commit()
    return Response(status_code=204)


@router.post("/schedules/{sid}/post")
def post_schedule(sid: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    txn = control.post_schedule(db, sid, user.id)
    db.commit()
    return {"txn_id": txn.id, "date": txn.txn_date.isoformat()}


@router.post("/schedules/{sid}/skip")
def skip_schedule(sid: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    s = control.skip_schedule(db, sid, user.id)
    db.commit()
    return {"next_date": s.next_date.isoformat(), "is_active": s.is_active}


@router.post("/schedules/run-due")
def run_due(db: Session = Depends(get_db), user: User = Depends(current_user)):
    out = control.run_due(db, _today(), user.id)
    db.commit()
    return out


@router.get("/schedules/upcoming")
def upcoming(
    days: int = Query(default=30, ge=1, le=366),
    db: Session = Depends(get_db),
    _user: User = Depends(current_user),
):
    return control.upcoming(db, _today(), days)
