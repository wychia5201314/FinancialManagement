"""Loans: terms, amortisation schedule, instalments, payoff and what-if."""

from datetime import date
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.db import get_db
from app.models import Loan, LoanRateChange, Schedule, User
from app.schemas.ledger import MoneyIn
from app.services import ledger, loans
from app.services.ledger import LedgerError

router = APIRouter(prefix="/api/loans", tags=["loans"])

Pct = Decimal


def _today() -> date:
    return date.today()


class LoanIn(BaseModel):
    account_id: int
    method: Literal["REDUCING", "FLAT"] = "REDUCING"
    interest_basis: Literal["MONTHLY", "DAILY"] = "MONTHLY"
    principal: MoneyIn = Field(gt=0)
    annual_rate: Pct = Field(ge=0, lt=100, max_digits=9, decimal_places=4)
    term_months: int = Field(ge=1, le=600)
    first_payment: date
    instalment: MoneyIn | None = Field(default=None, gt=0)
    payment_account_id: int | None = None
    interest_category_id: int
    lender: str | None = Field(default=None, max_length=100)
    note: str | None = Field(default=None, max_length=1000)


class RateIn(BaseModel):
    effective: date
    annual_rate: Pct = Field(ge=0, lt=100, max_digits=9, decimal_places=4)
    instalment: MoneyIn | None = Field(default=None, gt=0)


class PaymentIn(BaseModel):
    date: date
    amount: MoneyIn | None = Field(default=None, gt=0)
    from_account_id: int | None = None


class ScheduleIn(BaseModel):
    auto_post: bool = False
    remind_days: int = Field(default=5, ge=0, le=60)


def _names(db: Session) -> dict[int, str]:
    return ledger.full_names(ledger.all_accounts(db))


def _with_schedule(db: Session, out: dict, loan: Loan) -> dict:
    out["schedule_id"] = db.scalar(select(Schedule.id).where(Schedule.loan_id == loan.id))
    return out


@router.get("")
def list_loans(db: Session = Depends(get_db), _user: User = Depends(current_user)):
    names = _names(db)
    today = _today()
    return [
        _with_schedule(db, loans.summary(db, ln, today, names), ln)
        for ln in db.scalars(select(Loan).order_by(Loan.id))
    ]


@router.post("", status_code=201)
def create_loan(body: LoanIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    loan = loans.save_loan(db, None, body.model_dump(), user.id)
    db.commit()
    return loans.loan_out(loan, _names(db))


@router.get("/{loan_id}")
def get_loan(loan_id: int, db: Session = Depends(get_db), _user: User = Depends(current_user)):
    loan = loans.get_loan(db, loan_id)
    today = _today()
    out = _with_schedule(db, loans.summary(db, loan, today, _names(db)), loan)
    try:
        original = [r.out() for r in loans.original_schedule(loan)]
    except LedgerError:
        original = []
    balance = loans.owed(db, loan, today)
    k, nd = loans.next_unpaid(db, loan)
    try:
        ahead = [r.out() for r in loans.project(loan, balance, nd, k)] if balance > 0 else []
    except LedgerError:
        ahead = []
    out.update(original=original, ahead=ahead, history=loans.history(db, loan))
    return out


@router.put("/{loan_id}")
def update_loan(
    loan_id: int, body: LoanIn, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    loan = loans.save_loan(db, loans.get_loan(db, loan_id), body.model_dump(), user.id)
    db.commit()
    return loans.loan_out(loan, _names(db))


@router.delete("/{loan_id}", status_code=204)
def delete_loan(loan_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    loans.delete_loan(db, loan_id, user.id)
    db.commit()
    return Response(status_code=204)


@router.post("/{loan_id}/rates", status_code=201)
def add_rate(
    loan_id: int, body: RateIn, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    loan = loans.get_loan(db, loan_id)
    loans.add_rate_change(db, loan, body.effective, body.annual_rate, body.instalment, user.id)
    db.commit()
    return loans.loan_out(loan)


@router.delete("/{loan_id}/rates/{rate_id}", status_code=204)
def delete_rate(
    loan_id: int, rate_id: int, db: Session = Depends(get_db), _user: User = Depends(current_user)
):
    row = db.get(LoanRateChange, rate_id)
    if row is None or row.loan_id != loan_id:
        raise LedgerError("Rate change not found.", 404)
    db.delete(row)
    db.commit()
    return Response(status_code=204)


@router.get("/{loan_id}/split")
def preview_split(
    loan_id: int,
    on: date = Query(alias="date"),
    amount: Decimal | None = Query(default=None, gt=0),
    db: Session = Depends(get_db),
    _user: User = Depends(current_user),
):
    return loans.split(db, loans.get_loan(db, loan_id), on, amount)


@router.post("/{loan_id}/payments", status_code=201)
def record_payment(
    loan_id: int, body: PaymentIn, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    loan = loans.get_loan(db, loan_id)
    parts = loans.split(db, loan, body.date, body.amount)
    txn = loans.record_payment(db, loan, body.date, user.id, body.amount, body.from_account_id)
    db.commit()
    return {"txn_id": txn.id, **parts}


@router.get("/{loan_id}/what-if")
def what_if(
    loan_id: int,
    extra_monthly: Decimal = Query(default=Decimal(0), ge=0),
    lump_sum: Decimal = Query(default=Decimal(0), ge=0),
    db: Session = Depends(get_db),
    _user: User = Depends(current_user),
):
    return loans.what_if(db, loans.get_loan(db, loan_id), _today(), extra_monthly, lump_sum)


@router.post("/{loan_id}/schedule", status_code=201)
def make_schedule(
    loan_id: int,
    body: ScheduleIn,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    loan = loans.get_loan(db, loan_id)
    s = loans.make_schedule(db, loan, body.auto_post, body.remind_days, user.id, _today())
    db.commit()
    return {"schedule_id": s.id, "next_date": s.next_date.isoformat()}
