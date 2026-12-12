"""Accounts, categories, transactions, register, payees and dashboard summary."""

import calendar
from datetime import date
from decimal import Decimal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.db import get_db
from app.models import Account, Tag, Txn, User
from app.schemas.ledger import (
    AccountIn,
    AccountOut,
    AccountPatch,
    ClearedIn,
    PayeeOut,
    PayeePatch,
    PostingOut,
    RegisterOut,
    RegisterRow,
    SummaryAccount,
    SummaryOut,
    TxnIn,
    TxnOut,
)
from app.services import ledger, receipts
from app.services.invest import market_values
from app.services.ledger import Balances

router = APIRouter(prefix="/api", tags=["ledger"], dependencies=[Depends(current_user)])


def _account_out(
    a: Account, names: dict[int, str], bal: Balances, market: dict[int, Decimal] | None = None
) -> AccountOut:
    return AccountOut(
        id=a.id,
        name=a.name,
        full_name=names.get(a.id, a.name),
        type=a.type,
        subtype=a.subtype,
        currency=a.currency,
        parent_id=a.parent_id,
        note=a.note,
        is_closed=a.is_closed,
        is_system=a.system_code is not None,
        sort_order=a.sort_order,
        balance=bal.balance,
        cleared_balance=bal.cleared,
        posting_count=bal.count,
        balance_native=bal.native if a.currency != "MYR" else bal.balance,
        cleared_native=bal.cleared_native if a.currency != "MYR" else bal.cleared,
        market_value=(market or {}).get(a.id, bal.balance),
        cost_method=a.cost_method,
    )


def _one_account_out(db: Session, acc: Account) -> AccountOut:
    names = ledger.full_names(ledger.all_accounts(db))
    market = market_values(db, date.today())
    return _account_out(acc, names, ledger.account_balances(db).get(acc.id, Balances()), market)


def txn_out(t: Txn) -> TxnOut:
    return TxnOut(
        id=t.id,
        date=t.txn_date,
        payee=t.payee.name if t.payee else None,
        memo=t.memo,
        reference=t.reference,
        status=t.status,
        tags=[tag.name for tag in t.tags],
        postings=[PostingOut.model_validate(p) for p in t.postings],
    )


# ----------------------------------------------------------------------- accounts


@router.get("/accounts", response_model=list[AccountOut])
def list_accounts(db: Session = Depends(get_db)):
    """Every account and category, with balances. The UI filters by type."""
    accounts = ledger.all_accounts(db)
    names = ledger.full_names(accounts)
    balances = ledger.account_balances(db)
    market = market_values(db, date.today())
    return [_account_out(a, names, balances.get(a.id, Balances()), market) for a in accounts]


@router.post("/accounts", response_model=AccountOut, status_code=201)
def create_account(
    body: AccountIn, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    acc = ledger.create_account(db, body, user.id)
    db.commit()
    return _one_account_out(db, acc)


@router.patch("/accounts/{account_id}", response_model=AccountOut)
def update_account(
    account_id: int,
    body: AccountPatch,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    acc = ledger.update_account(db, account_id, body, user.id)
    db.commit()
    return _one_account_out(db, acc)


@router.delete("/accounts/{account_id}", status_code=204)
def delete_account(
    account_id: int,
    reassign_to: int | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    ledger.delete_account(db, account_id, reassign_to, user.id)
    db.commit()
    return Response(status_code=204)


@router.get("/accounts/{account_id}/register", response_model=RegisterOut)
def account_register(
    account_id: int,
    search: str | None = Query(default=None, max_length=100),
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = Query(default=200, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    acc = ledger.get_account(db, account_id)
    accounts = ledger.all_accounts(db)
    names = ledger.full_names(accounts)
    types = {a.id: a.type for a in accounts}
    lines, total = ledger.register(
        db,
        account_id,
        search=search,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
    )
    attached = receipts.counts(db, [line.txn.id for line in lines])
    return RegisterOut(
        account=_account_out(
            acc,
            names,
            ledger.account_balances(db).get(acc.id, Balances()),
            market_values(db, date.today()),
        ),
        rows=[
            RegisterRow(
                posting_id=line.posting_id,
                txn=txn_out(line.txn).model_copy(
                    update={"attachments": attached.get(line.txn.id, 0)}
                ),
                amount=line.amount,
                cleared=line.cleared,
                balance=line.balance,
                counterpart=ledger.counterpart_label(line, account_id, names, types),
            )
            for line in lines
        ],
        total_rows=total,
    )


# ----------------------------------------------------------------------- transactions


@router.post("/transactions", response_model=TxnOut, status_code=201)
def create_txn(body: TxnIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    txn = ledger.create_txn(db, body, user.id)
    db.commit()
    return txn_out(ledger.get_txn(db, txn.id))


@router.get("/transactions/{txn_id}", response_model=TxnOut)
def get_txn(txn_id: int, db: Session = Depends(get_db)):
    return txn_out(ledger.get_txn(db, txn_id))


@router.put("/transactions/{txn_id}", response_model=TxnOut)
def update_txn(
    txn_id: int, body: TxnIn, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    ledger.update_txn(db, txn_id, body, user.id)
    db.commit()
    return txn_out(ledger.get_txn(db, txn_id))


@router.post("/transactions/{txn_id}/void", response_model=TxnOut)
def void_txn(txn_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    ledger.void_txn(db, txn_id, user.id)
    db.commit()
    return txn_out(ledger.get_txn(db, txn_id))


@router.delete("/transactions/{txn_id}", status_code=204)
def delete_txn(txn_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    ledger.delete_txn(db, txn_id, user.id)
    db.commit()
    return Response(status_code=204)


@router.put("/postings/{posting_id}/cleared", status_code=204)
def set_cleared(
    posting_id: int,
    body: ClearedIn,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    ledger.set_cleared(db, posting_id, body.cleared, user.id)
    db.commit()
    return Response(status_code=204)


# ----------------------------------------------------------------------- payees and tags


@router.get("/payees", response_model=list[PayeeOut])
def list_payees(db: Session = Depends(get_db)):
    return [
        PayeeOut(id=p.id, name=p.name, default_account_id=p.default_account_id, txn_count=n)
        for p, n in ledger.payees_with_counts(db)
    ]


@router.patch("/payees/{payee_id}", response_model=PayeeOut)
def update_payee(
    payee_id: int,
    body: PayeePatch,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    p = ledger.update_payee(
        db, payee_id, body.name, body.default_account_id, body.model_fields_set, user.id
    )
    db.commit()
    count = next(n for payee, n in ledger.payees_with_counts(db) if payee.id == p.id)
    return PayeeOut(id=p.id, name=p.name, default_account_id=p.default_account_id, txn_count=count)


class PayeeMergeIn(BaseModel):
    source_ids: list[int] = Field(min_length=1, max_length=500)
    target_id: int


@router.post("/payees/merge", response_model=PayeeOut)
def merge_payees(
    body: PayeeMergeIn, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    p = ledger.merge_payees(db, body.source_ids, body.target_id, user.id)
    db.commit()
    count = next(n for payee, n in ledger.payees_with_counts(db) if payee.id == p.id)
    return PayeeOut(id=p.id, name=p.name, default_account_id=p.default_account_id, txn_count=count)


@router.post("/payees/delete-unused")
def delete_unused_payees(db: Session = Depends(get_db), user: User = Depends(current_user)):
    removed = ledger.delete_unused_payees(db, user.id)
    db.commit()
    return {"removed": removed}


@router.get("/tags/detail")
def list_tags_detail(db: Session = Depends(get_db)):
    """Tags with their ids, for linking a tag to a tax relief."""
    return [{"id": t.id, "name": t.name} for t in db.scalars(select(Tag).order_by(Tag.name))]


@router.get("/tags", response_model=list[str])
def list_tags(db: Session = Depends(get_db)):
    return list(db.scalars(select(Tag.name).order_by(Tag.name)))


# ----------------------------------------------------------------------- summary


@router.get("/summary", response_model=SummaryOut)
def summary(
    month: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}$"), db: Session = Depends(get_db)
):
    """Dashboard figures for a month (default: the current month)."""
    today = date.today()
    year, mon = (int(x) for x in month.split("-")) if month else (today.year, today.month)
    if not 1 <= mon <= 12:
        raise ledger.LedgerError("Month must be between 01 and 12.")
    first = date(year, mon, 1)
    last = date(year, mon, calendar.monthrange(year, mon)[1])
    s = ledger.month_summary(db, first, last)
    balances = ledger.account_balances(db, as_of=last)
    market = market_values(db, last)
    accounts = [
        SummaryAccount(
            id=a.id,
            name=a.name,
            type=a.type,
            subtype=a.subtype,
            balance=market.get(a.id, balances.get(a.id, Balances()).balance),
        )
        for a in ledger.all_accounts(db)
        if a.type in ("ASSET", "LIABILITY") and not a.is_closed
    ]
    return SummaryOut(
        month=f"{year:04d}-{mon:02d}",
        net_worth=s.assets + s.liabilities,
        assets=s.assets,
        liabilities=s.liabilities,
        income=s.income,
        expenses=s.expenses,
        savings_rate=(float((s.income - s.expenses) / s.income) if s.income > 0 else None),
        accounts=accounts,
    )
