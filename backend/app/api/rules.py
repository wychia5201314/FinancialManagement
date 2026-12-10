"""Auto-categorisation rules and saved CSV column layouts."""

from typing import Literal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.db import get_db
from app.models import CsvProfile, ImportRule, User
from app.services import audit
from app.services.ledger import LedgerError, get_account

router = APIRouter(prefix="/api", tags=["rules"])


class RuleIn(BaseModel):
    priority: int = Field(default=100, ge=0, le=10000)
    match_op: Literal["contains", "starts_with", "equals"] = "contains"
    match_value: str = Field(min_length=1, max_length=200)
    set_payee: str | None = Field(default=None, max_length=200)
    set_account_id: int | None = None

    @field_validator("match_value", "set_payee")
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = " ".join(v.split())
        return v or None

    @model_validator(mode="after")
    def _does_something(self):
        if not self.match_value:
            raise ValueError("Give the text to match.")
        if not self.set_payee and self.set_account_id is None:
            raise ValueError("A rule sets a payee, a category, or both.")
        return self


class RuleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    priority: int
    match_op: str
    match_value: str
    set_payee: str | None
    set_account_id: int | None


class ProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    options: dict


def _check_target(db: Session, account_id: int | None) -> None:
    if account_id is None:
        return
    acc = get_account(db, account_id)
    if acc.type == "EQUITY" or acc.is_closed:
        raise LedgerError("A rule sets a category, or an open account for transfers.")


def _snapshot(r: ImportRule) -> dict:
    return RuleOut.model_validate(r).model_dump()


@router.get("/rules", response_model=list[RuleOut])
def list_rules(db: Session = Depends(get_db), _user: User = Depends(current_user)):
    return list(db.scalars(select(ImportRule).order_by(ImportRule.priority, ImportRule.id)))


@router.post("/rules", response_model=RuleOut, status_code=201)
def create_rule(body: RuleIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    _check_target(db, body.set_account_id)
    rule = ImportRule(**body.model_dump())
    db.add(rule)
    db.flush()
    audit.record(
        db,
        "rule.created",
        user_id=user.id,
        entity="import_rule",
        entity_id=rule.id,
        after=_snapshot(rule),
    )
    db.commit()
    return rule


@router.put("/rules/{rule_id}", response_model=RuleOut)
def update_rule(
    rule_id: int, body: RuleIn, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    rule = db.get(ImportRule, rule_id)
    if rule is None:
        raise LedgerError("Rule not found.", 404)
    _check_target(db, body.set_account_id)
    before = _snapshot(rule)
    for k, v in body.model_dump().items():
        setattr(rule, k, v)
    db.flush()
    audit.record(
        db,
        "rule.updated",
        user_id=user.id,
        entity="import_rule",
        entity_id=rule.id,
        before=before,
        after=_snapshot(rule),
    )
    db.commit()
    return rule


@router.delete("/rules/{rule_id}", status_code=204)
def delete_rule(rule_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    rule = db.get(ImportRule, rule_id)
    if rule is None:
        raise LedgerError("Rule not found.", 404)
    audit.record(
        db,
        "rule.deleted",
        user_id=user.id,
        entity="import_rule",
        entity_id=rule.id,
        before=_snapshot(rule),
    )
    db.delete(rule)
    db.commit()
    return Response(status_code=204)


@router.get("/csv-profiles", response_model=list[ProfileOut])
def list_profiles(db: Session = Depends(get_db), _user: User = Depends(current_user)):
    return list(db.scalars(select(CsvProfile).order_by(CsvProfile.name)))


@router.delete("/csv-profiles/{profile_id}", status_code=204)
def delete_profile(
    profile_id: int, db: Session = Depends(get_db), _user: User = Depends(current_user)
):
    profile = db.get(CsvProfile, profile_id)
    if profile is None:
        raise LedgerError("CSV profile not found.", 404)
    db.delete(profile)
    db.commit()
    return Response(status_code=204)
