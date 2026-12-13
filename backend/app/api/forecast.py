"""Retirement and goal forecast."""

from datetime import date

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.db import get_db
from app.models import User
from app.services import forecast
from app.services.ledger import LedgerError

router = APIRouter(prefix="/api/forecast", tags=["forecast"])


def _today() -> date:
    return date.today()


class Returns(BaseModel):
    epf: float = Field(ge=-20, le=30)
    invest: float = Field(ge=-20, le=30)
    cash: float = Field(ge=-20, le=30)
    property: float = Field(ge=-20, le=30)
    vehicle: float = Field(ge=-50, le=30)
    other: float = Field(ge=-20, le=30)


class AssumptionsIn(BaseModel):
    birth_year: int | None = Field(default=None, ge=1920, le=2020)
    retire_age: int = Field(default=60, ge=40, le=80)
    plan_to_age: int = Field(default=90, ge=60, le=110)
    inflation: float = Field(default=3.0, ge=0, le=20)
    salary_growth: float = Field(default=3.0, ge=-10, le=20)
    returns: Returns
    invest_share: int = Field(default=50, ge=0, le=100)
    epf_monthly: float | None = Field(default=None, ge=0, le=1_000_000)
    savings_monthly: float | None = Field(default=None, ge=0, le=1_000_000)
    retirement_spending_monthly: float | None = Field(default=None, ge=0, le=1_000_000)
    epf_benchmarks: dict[str, float] = Field(default_factory=dict, max_length=6)

    @model_validator(mode="after")
    def _ages(self):
        if self.plan_to_age <= self.retire_age:
            raise ValueError("Plan to an age after retirement.")
        return self


def _run(db: Session, a: dict) -> dict:
    try:
        return forecast.forecast(db, _today(), a)
    except ValueError as e:
        raise LedgerError(str(e)) from None


@router.get("")
def get_forecast(db: Session = Depends(get_db), _user: User = Depends(current_user)):
    a = forecast.assumptions(db)
    if not a.get("birth_year"):
        return {"assumptions": a, "pace": forecast.pace(db, _today()), "needs_birth_year": True}
    return _run(db, a)


@router.post("/run")
def run(body: AssumptionsIn, db: Session = Depends(get_db), _user: User = Depends(current_user)):
    """Try other assumptions without saving them."""
    return _run(db, body.model_dump())


@router.put("/assumptions")
def save(body: AssumptionsIn, db: Session = Depends(get_db), _user: User = Depends(current_user)):
    a = forecast.save_assumptions(db, body.model_dump())
    db.commit()
    return a


@router.get("/goals")
def goals(db: Session = Depends(get_db), _user: User = Depends(current_user)):
    return forecast.goals_outlook(db, _today())
