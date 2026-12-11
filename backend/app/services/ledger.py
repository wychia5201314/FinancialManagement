"""Ledger rules: accounts and categories, transactions, register and summary figures."""

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import Select, and_, case, func, or_, select, update
from sqlalchemy.orm import Session, selectinload

from app.models import Account, Payee, Posting, Tag, Txn
from app.models.ledger import BALANCE_SHEET_TYPES, CATEGORY_TYPES, SUBTYPES
from app.schemas.ledger import AccountIn, AccountPatch, TxnIn
from app.services import audit

ZERO = Decimal(0)


class LedgerError(Exception):
    """A rule was broken. The message is safe to show the user."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def to_myr(amount: Decimal, rate: Decimal) -> Decimal:
    """A foreign amount in ringgit at a rate, to the sen (half up, as banks round)."""
    return (amount * rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


LOCK_KEY = "period_lock"


def period_lock(db: Session) -> date | None:
    """Books are closed up to and including this date (None: nothing locked)."""
    from app.models import AppSetting

    row = db.get(AppSetting, LOCK_KEY)
    return date.fromisoformat(row.value) if row and row.value else None


def check_open(db: Session, *dates: date) -> None:
    """Refuse a change that touches a locked period."""
    lock = period_lock(db)
    if lock is not None and any(d is not None and d <= lock for d in dates):
        raise LedgerError(
            f"The books are locked up to {lock:%d/%m/%Y}. Unlock that period in Settings "
            "to change anything dated on or before it.",
            409,
        )


def not_found(what: str) -> LedgerError:
    return LedgerError(f"{what} not found.", 404)


# --------------------------------------------------------------------------- accounts


@dataclass
class Balances:
    balance: Decimal = ZERO  # ringgit (book)
    cleared: Decimal = ZERO
    count: int = 0
    native: Decimal = ZERO  # in the account's own currency
    cleared_native: Decimal = ZERO


def account_balances(db: Session, as_of: date | None = None) -> dict[int, Balances]:
    posted = Txn.status == "POSTED"
    native = func.coalesce(Posting.fx_amount, Posting.amount)
    is_cleared = and_(posted, Posting.cleared != "U")
    q = (
        select(
            Posting.account_id,
            func.coalesce(func.sum(case((posted, Posting.amount), else_=0)), 0),
            func.coalesce(func.sum(case((is_cleared, Posting.amount), else_=0)), 0),
            func.count(Posting.id),
            func.coalesce(func.sum(case((posted, native), else_=0)), 0),
            func.coalesce(func.sum(case((is_cleared, native), else_=0)), 0),
        )
        .join(Txn, Txn.id == Posting.txn_id)
        .group_by(Posting.account_id)
    )
    if as_of is not None:
        q = q.where(Txn.txn_date <= as_of)
    return {aid: Balances(bal, clr, n, nat, cnat) for aid, bal, clr, n, nat, cnat in db.execute(q)}


def full_names(accounts: list[Account]) -> dict[int, str]:
    by_id = {a.id: a for a in accounts}
    names: dict[int, str] = {}

    def name(a: Account) -> str:
        if a.id not in names:
            parent = by_id.get(a.parent_id) if a.parent_id else None
            names[a.id] = f"{name(parent)} : {a.name}" if parent else a.name
        return names[a.id]

    for a in accounts:
        name(a)
    return names


def all_accounts(db: Session) -> list[Account]:
    return list(
        db.scalars(select(Account).order_by(Account.type, Account.sort_order, Account.name))
    )


def get_account(db: Session, account_id: int) -> Account:
    acc = db.get(Account, account_id)
    if acc is None:
        raise not_found("Account")
    return acc


def _check_subtype(type_: str, subtype: str) -> None:
    if subtype not in SUBTYPES[type_]:
        raise LedgerError(f"Subtype {subtype} is not valid for a {type_.lower()} account.")


def _check_parent(db: Session, acc_type: str, parent_id: int | None, self_id: int | None) -> None:
    if parent_id is None:
        return
    if acc_type not in CATEGORY_TYPES:
        raise LedgerError("Only categories can have a parent.")
    parent = get_account(db, parent_id)
    if parent.type != acc_type:
        raise LedgerError("A subcategory must be the same kind (income or expense) as its parent.")
    # Walk up the tree to refuse cycles.
    node: Account | None = parent
    while node is not None:
        if node.id == self_id:
            raise LedgerError("A category cannot be moved under itself.")
        node = db.get(Account, node.parent_id) if node.parent_id else None


def _check_unique_name(db: Session, name: str, parent_id: int | None, self_id: int | None) -> None:
    q = select(Account.id).where(
        func.lower(Account.name) == name.lower(),
        Account.parent_id.is_(None) if parent_id is None else Account.parent_id == parent_id,
    )
    if self_id is not None:
        q = q.where(Account.id != self_id)
    if db.scalar(q) is not None:
        raise LedgerError(f"There is already an account or category called {name!r} here.", 409)


def system_account(db: Session, code: str) -> Account:
    acc = db.scalar(select(Account).where(Account.system_code == code))
    if acc is None:  # pragma: no cover - seeded by migration 0002
        raise LedgerError(f"System account {code} is missing.", 500)
    return acc


def create_account(db: Session, data: AccountIn, user_id: int) -> Account:
    subtype = "CATEGORY" if data.type in CATEGORY_TYPES else data.subtype
    _check_subtype(data.type, subtype)
    if data.currency != "MYR" and data.type not in ("ASSET", "LIABILITY"):
        raise LedgerError("Only accounts can be in a foreign currency; categories are in ringgit.")
    _check_parent(db, data.type, data.parent_id, None)
    _check_unique_name(db, data.name, data.parent_id, None)
    acc = Account(
        name=data.name,
        type=data.type,
        subtype=subtype,
        parent_id=data.parent_id,
        note=data.note,
        currency=data.currency,
        cost_method=data.cost_method,
    )
    db.add(acc)
    db.flush()
    audit.record(
        db,
        "account.created",
        user_id=user_id,
        entity="account",
        entity_id=acc.id,
        after=_account_snapshot(acc),
    )

    if data.opening_balance != ZERO:
        if data.type not in ("ASSET", "LIABILITY"):
            raise LedgerError("Only asset and liability accounts have an opening balance.")
        if data.opening_date is None:
            raise LedgerError("Give the date of the opening balance.")
        equity = system_account(db, "OPENING_BALANCE")
        if acc.currency == "MYR":
            mine = {"account_id": acc.id, "amount": data.opening_balance, "cleared": "C"}
        else:
            from app.services.invest import fx_rate  # builds on this module

            rate = data.opening_rate or fx_rate(db, acc.currency, data.opening_date)
            if rate is None:
                raise LedgerError(
                    f"Enter the {acc.currency} exchange rate on the opening date, or add it "
                    "to the exchange-rate table first."
                )
            myr = to_myr(data.opening_balance, rate)
            mine = {
                "account_id": acc.id,
                "amount": myr,
                "fx_amount": data.opening_balance,
                "cleared": "C",
            }
        create_txn(
            db,
            TxnIn(
                date=data.opening_date,
                payee="Opening Balance",
                postings=[mine, {"account_id": equity.id, "amount": -mine["amount"]}],
            ),
            user_id,
        )
    return acc


def update_account(db: Session, account_id: int, data: AccountPatch, user_id: int) -> Account:
    acc = get_account(db, account_id)
    before = _account_snapshot(acc)
    fields = data.model_fields_set
    if "parent_id" in fields and data.parent_id != acc.parent_id:
        _check_parent(db, acc.type, data.parent_id, acc.id)
        acc.parent_id = data.parent_id
    if "name" in fields and data.name and data.name != acc.name:
        _check_unique_name(db, data.name, acc.parent_id, acc.id)
        acc.name = data.name
    elif "parent_id" in fields:
        _check_unique_name(db, acc.name, acc.parent_id, acc.id)
    if "subtype" in fields and data.subtype:
        _check_subtype(acc.type, data.subtype)
        acc.subtype = data.subtype
    if "note" in fields:
        acc.note = data.note
    if "sort_order" in fields and data.sort_order is not None:
        acc.sort_order = data.sort_order
    recost = "cost_method" in fields and data.cost_method and data.cost_method != acc.cost_method
    if recost:
        from app.models import InvTxn

        first = db.scalar(select(func.min(InvTxn.trade_date)).where(InvTxn.account_id == acc.id))
        if first is not None:
            check_open(db, first)
        acc.cost_method = data.cost_method
    if "is_closed" in fields and data.is_closed is not None and data.is_closed != acc.is_closed:
        if data.is_closed and acc.system_code:
            raise LedgerError("System accounts cannot be closed.")
        if data.is_closed and acc.type in ("ASSET", "LIABILITY"):
            bal = account_balances(db).get(acc.id, Balances()).native
            if bal != ZERO:
                raise LedgerError(
                    f"The balance must be zero before closing (it is {bal:,.2f}). "
                    "Record a transfer or adjustment first."
                )
        acc.is_closed = data.is_closed
    db.flush()
    if recost:
        from app.services.invest import recompute_account

        recompute_account(db, acc.id)
    audit.record(
        db,
        "account.updated",
        user_id=user_id,
        entity="account",
        entity_id=acc.id,
        before=before,
        after=_account_snapshot(acc),
    )
    return acc


def delete_account(db: Session, account_id: int, reassign_to: int | None, user_id: int) -> None:
    acc = get_account(db, account_id)
    if acc.system_code:
        raise LedgerError("System accounts cannot be deleted.")
    if db.scalar(select(func.count()).where(Account.parent_id == acc.id)):
        raise LedgerError("Move or delete its subcategories first.")
    used = db.scalar(select(func.count()).where(Posting.account_id == acc.id)) or 0
    moved = 0
    if used:
        if not acc.is_category:
            raise LedgerError(
                "This account has transactions, so it cannot be deleted. Close it instead.", 409
            )
        if reassign_to is None:
            raise LedgerError(
                f"This category is used by {used} transaction(s). "
                "Choose another category to move them to.",
                409,
            )
        target = get_account(db, reassign_to)
        if not target.is_category or target.id == acc.id or target.is_closed:
            raise LedgerError("Move the transactions to a different, open category.")
        moved = db.execute(
            update(Posting).where(Posting.account_id == acc.id).values(account_id=target.id)
        ).rowcount
    if acc.is_category and reassign_to is not None:
        from app.services.budget import merge_budget_into  # budget builds on this module

        merge_budget_into(db, acc.id, reassign_to)
    db.execute(
        update(Payee)
        .where(Payee.default_account_id == acc.id)
        .values(default_account_id=reassign_to)
    )
    audit.record(
        db,
        "account.deleted",
        user_id=user_id,
        entity="account",
        entity_id=acc.id,
        before=_account_snapshot(acc),
        after={"reassigned_to": reassign_to, "postings_moved": moved},
    )
    db.delete(acc)


def _account_snapshot(a: Account) -> dict[str, Any]:
    return {
        "name": a.name,
        "type": a.type,
        "subtype": a.subtype,
        "parent_id": a.parent_id,
        "is_closed": a.is_closed,
        "note": a.note,
        "currency": a.currency,
        "cost_method": a.cost_method,
    }


# --------------------------------------------------------------------------- transactions


def get_txn(db: Session, txn_id: int) -> Txn:
    txn = db.scalar(
        select(Txn)
        .where(Txn.id == txn_id)
        .options(selectinload(Txn.postings), selectinload(Txn.tags), selectinload(Txn.payee))
    )
    if txn is None:
        raise not_found("Transaction")
    return txn


def _find_or_create_payee(db: Session, name: str | None) -> Payee | None:
    if not name:
        return None
    payee = db.scalar(select(Payee).where(func.lower(Payee.name) == name.lower()))
    if payee is None:
        payee = Payee(name=name)
        db.add(payee)
        db.flush()
    return payee


def _tags(db: Session, names: list[str]) -> list[Tag]:
    out: dict[str, Tag] = {}
    for raw in names:
        name = " ".join(raw.split())[:64]
        if not name or name.lower() in out:
            continue
        tag = db.scalar(select(Tag).where(func.lower(Tag.name) == name.lower()))
        if tag is None:
            tag = Tag(name=name)
            db.add(tag)
            db.flush()
        out[name.lower()] = tag
    return list(out.values())


def _validate(db: Session, data: TxnIn, existing: Txn | None) -> dict[int, Account]:
    total = sum((p.amount for p in data.postings), ZERO)
    if total != ZERO:
        raise LedgerError(
            f"The transaction does not balance: the amounts add up to {total:,.2f}, not 0.00."
        )
    if any(p.amount == ZERO for p in data.postings):
        raise LedgerError("Amounts cannot be zero.")
    ids = {p.account_id for p in data.postings}
    accounts = {a.id: a for a in db.scalars(select(Account).where(Account.id.in_(ids)))}
    missing = ids - accounts.keys()
    if missing:
        raise LedgerError(f"Unknown account id(s): {sorted(missing)}.")
    already = {p.account_id for p in existing.postings} if existing else set()
    for a in accounts.values():
        if a.is_closed and a.id not in already:
            raise LedgerError(f"{a.name!r} is closed. Reopen it to record new transactions.")
    for p in data.postings:
        a = accounts[p.account_id]
        if a.currency == "MYR":
            if p.fx_amount is not None:
                raise LedgerError(f"{a.name!r} is in ringgit; give only the ringgit amount.")
        elif p.fx_amount is None or p.fx_amount == ZERO:
            raise LedgerError(f"Give the amount in {a.currency} for {a.name!r}.")
        elif (p.fx_amount > 0) != (p.amount > 0):
            raise LedgerError(
                f"For {a.name!r} the {a.currency} and ringgit amounts must have the same sign."
            )
    if not any(a.type in BALANCE_SHEET_TYPES for a in accounts.values()):
        raise LedgerError("A transaction must involve at least one account, not only categories.")
    return accounts


def _check_editable(txn: Txn) -> None:
    if any(p.cleared == "R" for p in txn.postings):
        raise LedgerError("This transaction is reconciled and locked. Unreconcile it first.", 409)


def _reconciled_lines(txn: Txn, data: TxnIn) -> list[int]:
    """A reconciled transaction may still change category, payee, memo or tags, but not
    its date or any reconciled account's amount. Returns the new postings that stay R."""
    locked = [p for p in txn.postings if p.cleared == "R"]
    if not locked:
        return []
    message = (
        "This transaction is reconciled: its date and the reconciled amounts cannot change. "
        "Unreconcile it first."
    )
    if data.date != txn.txn_date:
        raise LedgerError(message, 409)
    keep: list[int] = []
    for p in locked:
        i = next(
            (
                i
                for i, q in enumerate(data.postings)
                if i not in keep and q.account_id == p.account_id and q.amount == p.amount
            ),
            None,
        )
        if i is None:
            raise LedgerError(message, 409)
        keep.append(i)
    return keep


def _check_no_new_reconciled(data: TxnIn, keep: list[int]) -> None:
    if any(q.cleared == "R" and i not in keep for i, q in enumerate(data.postings)):
        raise LedgerError("Only reconciliation can mark a line as reconciled (R).")


def _apply(db: Session, txn: Txn, data: TxnIn, accounts: dict[int, Account]) -> None:
    txn.txn_date = data.date
    txn.payee = _find_or_create_payee(db, data.payee)
    txn.memo = data.memo
    txn.reference = data.reference
    txn.tags = _tags(db, data.tags)
    txn.postings = [
        Posting(
            account_id=p.account_id,
            amount=p.amount,
            fx_amount=p.fx_amount,
            memo=p.memo,
            cleared=p.cleared,
        )
        for p in data.postings
    ]
    # Learn the payee's usual category from a simple (one-category) transaction.
    categories = [p for p in data.postings if accounts[p.account_id].is_category]
    if txn.payee is not None and txn.payee.default_account_id is None and len(categories) == 1:
        txn.payee.default_account_id = categories[0].account_id


def txn_snapshot(txn: Txn) -> dict[str, Any]:
    return {
        "date": txn.txn_date.isoformat(),
        "payee": txn.payee.name if txn.payee else None,
        "memo": txn.memo,
        "reference": txn.reference,
        "status": txn.status,
        "tags": [t.name for t in txn.tags],
        "postings": [
            {
                "account_id": p.account_id,
                "amount": str(p.amount),
                "fx_amount": str(p.fx_amount) if p.fx_amount is not None else None,
                "memo": p.memo,
                "cleared": p.cleared,
            }
            for p in txn.postings
        ],
    }


def create_txn(db: Session, data: TxnIn, user_id: int) -> Txn:
    check_open(db, data.date)
    _check_no_new_reconciled(data, [])
    accounts = _validate(db, data, None)
    txn = Txn(status="POSTED")
    _apply(db, txn, data, accounts)
    db.add(txn)
    db.flush()
    audit.record(
        db, "txn.created", user_id=user_id, entity="txn", entity_id=txn.id, after=txn_snapshot(txn)
    )
    return txn


def update_txn(db: Session, txn_id: int, data: TxnIn, user_id: int) -> Txn:
    txn = get_txn(db, txn_id)
    check_open(db, txn.txn_date, data.date)
    if txn.status == "VOID":
        raise LedgerError("A voided transaction cannot be edited.", 409)
    keep = _reconciled_lines(txn, data)
    _check_no_new_reconciled(data, keep)
    accounts = _validate(db, data, txn)
    before = txn_snapshot(txn)
    _apply(db, txn, data, accounts)
    for i in keep:
        txn.postings[i].cleared = "R"
    db.flush()
    audit.record(
        db,
        "txn.updated",
        user_id=user_id,
        entity="txn",
        entity_id=txn.id,
        before=before,
        after=txn_snapshot(txn),
    )
    return txn


def void_txn(db: Session, txn_id: int, user_id: int) -> Txn:
    """Keep the transaction on record but take it out of every balance."""
    txn = get_txn(db, txn_id)
    check_open(db, txn.txn_date)
    _check_editable(txn)
    if txn.status == "VOID":
        return txn
    before = txn_snapshot(txn)
    txn.status = "VOID"
    db.flush()
    audit.record(
        db,
        "txn.voided",
        user_id=user_id,
        entity="txn",
        entity_id=txn.id,
        before=before,
        after=txn_snapshot(txn),
    )
    return txn


def delete_txn(db: Session, txn_id: int, user_id: int) -> None:
    txn = get_txn(db, txn_id)
    check_open(db, txn.txn_date)
    _check_editable(txn)
    audit.record(
        db, "txn.deleted", user_id=user_id, entity="txn", entity_id=txn.id, before=txn_snapshot(txn)
    )
    db.delete(txn)


def set_cleared(db: Session, posting_id: int, state: str, user_id: int) -> Posting:
    posting = db.get(Posting, posting_id)
    if posting is None:
        raise not_found("Posting")
    if posting.cleared == "R":
        raise LedgerError("This transaction is reconciled and locked.", 409)
    before = posting.cleared
    posting.cleared = state
    audit.record(
        db,
        "posting.cleared",
        user_id=user_id,
        entity="posting",
        entity_id=posting.id,
        before={"cleared": before},
        after={"cleared": state},
    )
    return posting


# --------------------------------------------------------------------------- register


@dataclass
class RegisterLine:
    posting_id: int
    txn: Txn
    amount: Decimal
    cleared: str
    balance: Decimal


def _register_query(account_id: int) -> Select:
    native = func.coalesce(Posting.fx_amount, Posting.amount)  # the account's own currency
    posted_amount = case((Txn.status == "POSTED", native), else_=0)
    running = func.sum(posted_amount).over(order_by=(Txn.txn_date, Txn.id, Posting.id))
    return (
        select(
            Posting.id.label("posting_id"),
            Posting.txn_id,
            native.label("amount"),
            Posting.cleared,
            Posting.memo.label("posting_memo"),
            Txn.txn_date,
            Txn.memo.label("txn_memo"),
            Txn.reference,
            Txn.payee_id,
            running.label("balance"),
        )
        .join(Txn, Txn.id == Posting.txn_id)
        .where(Posting.account_id == account_id)
    )


def register(
    db: Session,
    account_id: int,
    *,
    search: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    limit: int = 200,
    offset: int = 0,
) -> tuple[list[RegisterLine], int]:
    """Rows of one account, newest first, each with its running balance.

    The running balance is computed over the whole account before filtering, so it
    is always the true balance after that transaction.
    """
    base = _register_query(account_id).subquery()
    q = select(base)
    if date_from:
        q = q.where(base.c.txn_date >= date_from)
    if date_to:
        q = q.where(base.c.txn_date <= date_to)
    if search:
        like = f"%{search.strip()}%"
        payee_ids = select(Payee.id).where(Payee.name.ilike(like))
        conds = [
            base.c.txn_memo.ilike(like),
            base.c.posting_memo.ilike(like),
            base.c.reference.ilike(like),
            base.c.payee_id.in_(payee_ids),
        ]
        try:
            amt = Decimal(search.strip().replace(",", "").replace("RM", "").strip())
            conds.append(func.abs(base.c.amount) == abs(amt))
        except ArithmeticError:
            pass
        q = q.where(or_(*conds))
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = db.execute(
        q.order_by(base.c.txn_date.desc(), base.c.txn_id.desc(), base.c.posting_id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    txns = {
        t.id: t
        for t in db.scalars(
            select(Txn)
            .where(Txn.id.in_({r.txn_id for r in rows}))
            .options(selectinload(Txn.postings), selectinload(Txn.tags), selectinload(Txn.payee))
        )
    }
    return [
        RegisterLine(r.posting_id, txns[r.txn_id], r.amount, r.cleared, r.balance) for r in rows
    ], total


def counterpart_label(
    line: RegisterLine, account_id: int, names: dict[int, str], types: dict[int, str]
) -> str:
    others = [p for p in line.txn.postings if p.id != line.posting_id]
    if len(others) != 1:
        return "Split"
    other = others[0]
    if types[other.account_id] in CATEGORY_TYPES:
        return names[other.account_id]
    if types[other.account_id] == "EQUITY":
        return names[other.account_id]
    return f"Transfer: {names[other.account_id]}"


# --------------------------------------------------------------------------- summary


@dataclass
class MonthSummary:
    assets: Decimal
    liabilities: Decimal
    income: Decimal
    expenses: Decimal


def month_summary(db: Session, first: date, last: date) -> MonthSummary:
    from app.services.invest import revaluation  # builds on this module

    balances = account_balances(db, as_of=last)
    types = {aid: t for aid, t in db.execute(select(Account.id, Account.type))}
    reval = revaluation(db, last)  # investments at market, foreign accounts at today's rate
    assets = sum((b.balance for a, b in balances.items() if types[a] == "ASSET"), ZERO)
    liabilities = sum((b.balance for a, b in balances.items() if types[a] == "LIABILITY"), ZERO)
    assets += sum((v for a, v in reval.items() if types[a] == "ASSET"), ZERO)
    liabilities += sum((v for a, v in reval.items() if types[a] == "LIABILITY"), ZERO)
    q = (
        select(Account.type, func.coalesce(func.sum(Posting.amount), 0))
        .join(Posting, Posting.account_id == Account.id)
        .join(Txn, Txn.id == Posting.txn_id)
        .where(
            Txn.status == "POSTED",
            Txn.txn_date.between(first, last),
            Account.type.in_(CATEGORY_TYPES),
        )
        .group_by(Account.type)
    )
    totals = {t: amt for t, amt in db.execute(q)}
    return MonthSummary(
        assets=assets,
        liabilities=liabilities,
        income=-totals.get("INCOME", ZERO),
        expenses=totals.get("EXPENSE", ZERO),
    )


def payees_with_counts(db: Session) -> list[tuple[Payee, int]]:
    q = (
        select(Payee, func.count(Txn.id))
        .outerjoin(Txn, Txn.payee_id == Payee.id)
        .group_by(Payee.id)
        .order_by(func.lower(Payee.name))
    )
    return [(p, n) for p, n in db.execute(q)]


def update_payee(
    db: Session,
    payee_id: int,
    name: str | None,
    default_account_id: int | None,
    fields: set[str],
    user_id: int,
) -> Payee:
    payee = db.get(Payee, payee_id)
    if payee is None:
        raise not_found("Payee")
    before = {"name": payee.name, "default_account_id": payee.default_account_id}
    if "name" in fields and name and name != payee.name:
        clash = db.scalar(
            select(Payee.id).where(func.lower(Payee.name) == name.lower(), Payee.id != payee.id)
        )
        if clash:
            raise LedgerError(f"There is already a payee called {name!r}.", 409)
        payee.name = name
    if "default_account_id" in fields:
        if default_account_id is not None and not get_account(db, default_account_id).is_category:
            raise LedgerError("The default must be a category.")
        payee.default_account_id = default_account_id
    audit.record(
        db,
        "payee.updated",
        user_id=user_id,
        entity="payee",
        entity_id=payee.id,
        before=before,
        after={"name": payee.name, "default_account_id": payee.default_account_id},
    )
    return payee


def merge_payees(db: Session, source_ids: list[int], target_id: int, user_id: int) -> Payee:
    """Fold several spellings of one payee into one; their transactions move with them."""
    target = db.get(Payee, target_id)
    if target is None:
        raise not_found("Payee")
    wanted = set(source_ids) - {target.id}
    if not wanted:
        raise LedgerError("Choose at least one other payee to merge.")
    sources = list(db.scalars(select(Payee).where(Payee.id.in_(wanted))))
    if len(sources) != len(wanted):
        raise not_found("Payee")
    ids = [p.id for p in sources]
    moved = db.execute(update(Txn).where(Txn.payee_id.in_(ids)).values(payee_id=target.id)).rowcount
    if target.default_account_id is None:
        target.default_account_id = next(
            (p.default_account_id for p in sources if p.default_account_id), None
        )
    audit.record(
        db,
        "payee.merged",
        user_id=user_id,
        entity="payee",
        entity_id=target.id,
        before={"merged": [p.name for p in sources]},
        after={"name": target.name, "transactions_moved": moved},
    )
    for p in sources:
        db.delete(p)
    return target


def delete_unused_payees(db: Session, user_id: int) -> int:
    unused = list(
        db.scalars(select(Payee).where(~select(Txn.id).where(Txn.payee_id == Payee.id).exists()))
    )
    for p in unused:
        db.delete(p)
    if unused:
        audit.record(
            db,
            "payee.deleted_unused",
            user_id=user_id,
            entity="payee",
            before={"names": [p.name for p in unused][:500]},
        )
    return len(unused)
