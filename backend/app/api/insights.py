"""Subscriptions and spending insights."""

from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.db import get_db
from app.models import User
from app.services import insights

router = APIRouter(prefix="/api/insights", tags=["insights"])


def _today() -> date:
    return date.today()


@router.get("/subscriptions")
def subscriptions(db: Session = Depends(get_db), _user: User = Depends(current_user)):
    return insights.subscriptions(db, _today())


@router.get("/spending")
def spending(
    month: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
    db: Session = Depends(get_db),
    _user: User = Depends(current_user),
):
    today = _today()
    first = date.fromisoformat(f"{month}-01") if month else today.replace(day=1)
    return insights.spending_changes(db, first, today)


@router.get("/payees/{payee_id}/months")
def payee_months(payee_id: int, db: Session = Depends(get_db), _user: User = Depends(current_user)):
    return insights.biggest_payee_months(db, payee_id)
