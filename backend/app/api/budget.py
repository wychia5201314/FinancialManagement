"""Budget (month and year views, editing), savings goals and the dashboard."""

from datetime import date
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.db import get_db
from app.models import Goal, User
from app.schemas.ledger import MoneyIn
from app.services import audit, budget
from app.services.ledger import LedgerError, account_balances

router = APIRouter(prefix="/api", tags=["budget"])

MONTH = r"^\d{4}-(0[1-9]|1[0-2])$"


def _today() -> date:
    return date.today()


class AmountIn(BaseModel):
    category_id: int
    month: str = Field(pattern=MONTH)
    amount: MoneyIn


class AmountsIn(BaseModel):
    items: list[AmountIn] = Field(min_length=1, max_length=2000)


class FillIn(BaseModel):
    category_id: int
    year: int = Field(ge=1990, le=2100)
    mode: Literal["same", "spread", "last_year", "average"]
    amount: MoneyIn | None = None


class CopyIn(BaseModel):
    source: str = Field(pattern=MONTH)
    target: str = Field(pattern=MONTH)
    overwrite: bool = False


class SettingIn(BaseModel):
    rollover: bool | None = None
    group: Literal["NEEDS", "WANTS", "TAX"] | None = None


class GoalIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    kind: Literal["TARGET", "EMERGENCY"] = "TARGET"
    target_amount: MoneyIn | None = None
    emergency_months: int = Field(default=6, ge=1, le=24)
    target_date: date | None = None
    account_ids: list[int] = Field(default_factory=list, max_length=20)
    saved_manual: MoneyIn = Decimal(0)
    note: str | None = Field(default=None, max_length=1000)
    is_archived: bool = False

    @field_validator("name", "note")
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = " ".join(v.split())
        return v or None


@router.get("/budget/month")
def month_view(
    month: str = Query(pattern=MONTH),
    db: Session = Depends(get_db),
    _user: User = Depends(current_user),
):
    return budget.month_view(db, budget.month_start(month))


@router.get("/budget/year")
def year_view(
    year: int = Query(ge=1990, le=2100),
    db: Session = Depends(get_db),
    _user: User = Depends(current_user),
):
    return budget.year_view(db, year)


@router.put("/budget/amounts")
def set_amounts(body: AmountsIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    n = budget.set_amounts(
        db,
        [(i.category_id, budget.month_start(i.month), i.amount) for i in body.items],
        user.id,
    )
    db.commit()
    return {"updated": n}


@router.post("/budget/fill")
def fill(body: FillIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    budget.fill_year(db, body.category_id, body.year, body.mode, body.amount, user.id)
    db.commit()
    return budget.year_view(db, body.year)


@router.post("/budget/copy-month")
def copy_month(body: CopyIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    n = budget.copy_month(
        db,
        budget.month_start(body.source),
        budget.month_start(body.target),
        body.overwrite,
        user.id,
    )
    db.commit()
    return {"copied": n}


@router.put("/budget/settings/{category_id}")
def set_setting(
    category_id: int,
    body: SettingIn,
    db: Session = Depends(get_db),
    _user: User = Depends(current_user),
):
    s = budget.set_setting(db, category_id, body.model_fields_set, body.rollover, body.group)
    db.commit()
    return {"category_id": s.category_id, "rollover": s.rollover, "group": s.grp}


# ----------------------------------------------------------------------- goals


@router.get("/goals")
def list_goals(db: Session = Depends(get_db), _user: User = Depends(current_user)):
    today = _today()
    balances = account_balances(db)
    avg = budget.average_monthly_spending(db, today)
    goals = db.scalars(select(Goal).order_by(Goal.is_archived, Goal.id))
    market = budget._market_values(db, today)
    return [budget.goal_status(db, g, today, balances, avg, market) for g in goals]


@router.post("/goals", status_code=201)
def create_goal(body: GoalIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    g = budget.save_goal(db, None, body.model_dump(), user.id)
    db.commit()
    return budget.goal_status(db, g, _today())


@router.put("/goals/{goal_id}")
def update_goal(
    goal_id: int, body: GoalIn, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    g = db.get(Goal, goal_id)
    if g is None:
        raise LedgerError("Goal not found.", 404)
    budget.save_goal(db, g, body.model_dump(), user.id)
    db.commit()
    return budget.goal_status(db, g, _today())


@router.delete("/goals/{goal_id}", status_code=204)
def delete_goal(goal_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    g = db.get(Goal, goal_id)
    if g is None:
        raise LedgerError("Goal not found.", 404)
    audit.record(
        db, "goal.deleted", user_id=user.id, entity="goal", entity_id=g.id, before={"name": g.name}
    )
    db.delete(g)
    db.commit()
    return Response(status_code=204)


# ----------------------------------------------------------------------- dashboard


@router.get("/dashboard")
def dashboard(
    month: str | None = Query(default=None, pattern=MONTH),
    db: Session = Depends(get_db),
    _user: User = Depends(current_user),
):
    today = _today()
    m = budget.month_start(month) if month else today.replace(day=1)
    return budget.dashboard(db, m, today)
