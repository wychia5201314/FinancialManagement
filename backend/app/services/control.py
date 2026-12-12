"""Controls: the period lock, statement reconciliation, the data check, schedules.

Reconciling an account: enter the statement's closing date and balance, tick each
transaction that appears on the statement (it becomes cleared, C), and finish when the
cleared balance equals the statement balance. Finishing marks the ticked transactions
reconciled (R), which locks their date and amount. If a difference remains, it can be
booked as an adjustment so the account agrees with the bank.
"""

import calendar
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models import (
    Account,
    AppSetting,
    FxRate,
    Payee,
    Posting,
    Reconciliation,
    Schedule,
    Security,
    Txn,
)
from app.models.control import FREQUENCIES
from app.schemas.ledger import TxnIn
from app.services import audit
from app.services.ledger import (
    LOCK_KEY,
    LedgerError,
    _validate,
    check_open,
    create_txn,
    full_names,
    get_account,
    get_txn,
    period_lock,
    system_account,
)

ZERO = Decimal(0)
CENT = Decimal("0.01")
STALE_DAYS = 60


def _s(x: Decimal | None) -> str | None:
    return None if x is None else str(x.quantize(CENT))


# --------------------------------------------------------------------------- period lock


def set_lock(db: Session, when: date | None, user_id: int) -> date | None:
    if when is not None and when > date.today():
        raise LedgerError("The lock date can't be in the future.")
    row = db.get(AppSetting, LOCK_KEY)
    before = row.value if row else None
    if row is None:
        row = AppSetting(key=LOCK_KEY, value=None)
        db.add(row)
    row.value = when.isoformat() if when else None
    audit.record(
        db,
        "settings.period_lock",
        user_id=user_id,
        before={"lock_date": before},
        after={"lock_date": row.value},
    )
    return when


# --------------------------------------------------------------------------- reconciliation


def _money_account(db: Session, account_id: int) -> Account:
    acc = get_account(db, account_id)
    if acc.type not in ("ASSET", "LIABILITY"):
        raise LedgerError("Only accounts (not categories) are reconciled.")
    return acc


def _native_sum(db: Session, account_id: int, states: tuple[str, ...]) -> Decimal:
    return (
        db.scalar(
            select(func.coalesce(func.sum(func.coalesce(Posting.fx_amount, Posting.amount)), 0))
            .join(Txn, Txn.id == Posting.txn_id)
            .where(
                Posting.account_id == account_id,
                Txn.status == "POSTED",
                Posting.cleared.in_(states),
            )
        )
        or ZERO
    )


def start_reconciliation(
    db: Session, account_id: int, statement_date: date, statement_balance: Decimal, user_id: int
) -> Reconciliation:
    acc = _money_account(db, account_id)
    if acc.is_closed:
        raise LedgerError(f"{acc.name!r} is closed.")
    last = last_finished(db, account_id)
    if last and statement_date < last.statement_date:
        raise LedgerError(
            f"{acc.name} is already reconciled to {last.statement_date:%d/%m/%Y}; "
            "choose a later statement."
        )
    rec = db.scalar(
        select(Reconciliation).where(
            Reconciliation.account_id == account_id, Reconciliation.status == "IN_PROGRESS"
        )
    )
    opening = _native_sum(db, account_id, ("R",))
    if rec is None:
        rec = Reconciliation(account_id=account_id, status="IN_PROGRESS", posting_ids=[])
        db.add(rec)
    rec.statement_date = statement_date
    rec.statement_balance = statement_balance
    rec.opening_balance = opening
    db.flush()
    audit.record(
        db,
        "reconciliation.started",
        user_id=user_id,
        entity="reconciliation",
        entity_id=rec.id,
        after={
            "account_id": account_id,
            "statement_date": statement_date.isoformat(),
            "statement_balance": str(statement_balance),
        },
    )
    return rec


def last_finished(db: Session, account_id: int) -> Reconciliation | None:
    return db.scalar(
        select(Reconciliation)
        .where(Reconciliation.account_id == account_id, Reconciliation.status == "FINISHED")
        .order_by(Reconciliation.statement_date.desc(), Reconciliation.id.desc())
        .limit(1)
    )


def get_reconciliation(db: Session, rec_id: int) -> Reconciliation:
    rec = db.get(Reconciliation, rec_id)
    if rec is None:
        raise LedgerError("Reconciliation not found.", 404)
    return rec


def reconciliation_view(db: Session, rec: Reconciliation) -> dict[str, Any]:
    acc = get_account(db, rec.account_id)
    names = full_names(list(db.scalars(select(Account))))
    rows = []
    q = (
        select(Posting, Txn)
        .join(Txn, Txn.id == Posting.txn_id)
        .where(Posting.account_id == acc.id, Txn.status == "POSTED", Posting.cleared != "R")
        .order_by(Txn.txn_date, Txn.id, Posting.id)
        .options(selectinload(Txn.postings), selectinload(Txn.payee))
    )
    cleared = ZERO
    for p, t in db.execute(q):
        amount = p.fx_amount if p.fx_amount is not None else p.amount
        others = [o for o in t.postings if o.id != p.id]
        if p.cleared == "C":
            cleared += amount
        rows.append(
            {
                "posting_id": p.id,
                "txn_id": t.id,
                "date": t.txn_date.isoformat(),
                "payee": t.payee.name if t.payee else None,
                "memo": p.memo or t.memo,
                "reference": t.reference,
                "counterpart": names.get(others[0].account_id) if len(others) == 1 else "Split",
                "amount": _s(amount),
                "cleared": p.cleared == "C",
                "after_statement": t.txn_date > rec.statement_date,
            }
        )
    cleared_balance = rec.opening_balance + cleared
    return {
        "id": rec.id,
        "account_id": acc.id,
        "account_name": acc.name,
        "currency": acc.currency,
        "type": acc.type,
        "status": rec.status,
        "statement_date": rec.statement_date.isoformat(),
        "statement_balance": _s(rec.statement_balance),
        "opening_balance": _s(rec.opening_balance),
        "cleared_balance": _s(cleared_balance),
        "difference": _s(rec.statement_balance - cleared_balance),
        "rows": rows,
    }


def finish_reconciliation(db: Session, rec_id: int, adjust: bool, user_id: int) -> Reconciliation:
    rec = get_reconciliation(db, rec_id)
    if rec.status != "IN_PROGRESS":
        raise LedgerError("This reconciliation is already finished.", 409)
    acc = get_account(db, rec.account_id)
    view = reconciliation_view(db, rec)
    diff = Decimal(view["difference"])
    if diff != ZERO:
        if not adjust:
            raise LedgerError(
                f"The cleared balance is {diff:,.2f} away from the statement. Tick or untick "
                "transactions, or finish with an adjustment.",
                409,
            )
        if acc.currency != "MYR":
            raise LedgerError("Record the difference as a transaction in this account first.")
        uncat = system_account(db, "UNCATEGORISED_EXPENSE" if diff < 0 else "UNCATEGORISED_INCOME")
        txn = create_txn(
            db,
            TxnIn(
                date=rec.statement_date,
                payee="Reconciliation adjustment",
                memo=f"Difference against the statement of {rec.statement_date:%d/%m/%Y}",
                postings=[
                    {"account_id": acc.id, "amount": diff, "cleared": "C"},
                    {"account_id": uncat.id, "amount": -diff},
                ],
            ),
            user_id,
        )
        rec.adjustment_txn_id = txn.id
    ids = list(
        db.scalars(
            select(Posting.id)
            .join(Txn, Txn.id == Posting.txn_id)
            .where(Posting.account_id == acc.id, Posting.cleared == "C", Txn.status == "POSTED")
        )
    )
    db.execute(Posting.__table__.update().where(Posting.id.in_(ids)).values(cleared="R"))
    rec.posting_ids = ids
    rec.status = "FINISHED"
    rec.finished_at = datetime.now(UTC)
    db.flush()
    audit.record(
        db,
        "reconciliation.finished",
        user_id=user_id,
        entity="reconciliation",
        entity_id=rec.id,
        after={"postings": len(ids), "adjustment": str(diff)},
    )
    return rec


def cancel_reconciliation(db: Session, rec_id: int, user_id: int) -> None:
    rec = get_reconciliation(db, rec_id)
    if rec.status != "IN_PROGRESS":
        raise LedgerError("Only a reconciliation in progress can be cancelled.", 409)
    db.delete(rec)


def undo_last(db: Session, account_id: int, user_id: int) -> Reconciliation:
    rec = last_finished(db, account_id)
    if rec is None:
        raise LedgerError("This account has no finished reconciliation to undo.", 404)
    check_open(db, rec.statement_date)
    db.execute(
        Posting.__table__.update()
        .where(Posting.id.in_(rec.posting_ids or []), Posting.cleared == "R")
        .values(cleared="C")
    )
    rec.status = "UNDONE"
    audit.record(
        db,
        "reconciliation.undone",
        user_id=user_id,
        entity="reconciliation",
        entity_id=rec.id,
        after={"postings": len(rec.posting_ids or [])},
    )
    return rec


def history(db: Session, account_id: int) -> list[dict[str, Any]]:
    out = []
    for r in db.scalars(
        select(Reconciliation)
        .where(Reconciliation.account_id == account_id)
        .order_by(Reconciliation.statement_date.desc(), Reconciliation.id.desc())
    ):
        out.append(
            {
                "id": r.id,
                "status": r.status,
                "statement_date": r.statement_date.isoformat(),
                "statement_balance": _s(r.statement_balance),
                "finished_at": r.finished_at.isoformat() if r.finished_at else None,
                "postings": len(r.posting_ids or []),
                "adjustment_txn_id": r.adjustment_txn_id,
            }
        )
    return out


# --------------------------------------------------------------------------- data check


def data_check(db: Session, today: date) -> dict[str, Any]:
    from app.services.invest import holdings, latest_prices

    accounts = {a.id: a for a in db.scalars(select(Account))}
    names = full_names(list(accounts.values()))

    # 1. Transactions that don't balance (the database prevents these; should be none).
    unbalanced = list(
        db.execute(
            select(Txn.id, Txn.txn_date, func.sum(Posting.amount), func.count(Posting.id))
            .outerjoin(Posting, Posting.txn_id == Txn.id)
            .group_by(Txn.id)
            .having(
                (func.coalesce(func.sum(Posting.amount), 0) != 0) | (func.count(Posting.id) < 2)
            )
        )
    )

    # 2. Uncategorised spending and income.
    uncat_ids = [
        system_account(db, c).id for c in ("UNCATEGORISED_EXPENSE", "UNCATEGORISED_INCOME")
    ]
    since = today - timedelta(days=365)
    uncat_rows = list(
        db.execute(
            select(Txn.id, Txn.txn_date, Payee.name, Posting.amount, Posting.account_id)
            .join(Posting, Posting.txn_id == Txn.id)
            .outerjoin(Payee, Payee.id == Txn.payee_id)
            .where(Posting.account_id.in_(uncat_ids), Txn.status == "POSTED")
            .order_by(Txn.txn_date.desc())
        )
    )
    money_of = _money_posting_accounts(db, [r[0] for r in uncat_rows[:50]])
    uncategorised = {
        "count": len(uncat_rows),
        "count_last_year": sum(1 for r in uncat_rows if r[1] >= since),
        "total_last_year": _s(sum((abs(r[3]) for r in uncat_rows if r[1] >= since), ZERO)),
        "recent": [
            {
                "txn_id": t,
                "date": d.isoformat(),
                "payee": p,
                "amount": _s(abs(a)),
                "kind": "spending" if a > 0 else "income",
                "account_id": money_of.get(t),
                "account": names.get(money_of.get(t)),
            }
            for t, d, p, a, _ in uncat_rows[:20]
        ],
    }

    # 3. Possible duplicates: same account, date, amount and payee, twice or more.
    native = func.coalesce(Posting.fx_amount, Posting.amount)
    dup_q = (
        select(
            Posting.account_id,
            Txn.txn_date,
            native,
            Txn.payee_id,
            Txn.memo,
            func.array_agg(Txn.id),
            func.count(Txn.id),
        )
        .join(Txn, Txn.id == Posting.txn_id)
        .join(Account, Account.id == Posting.account_id)
        .where(Txn.status == "POSTED", Account.type.in_(("ASSET", "LIABILITY")))
        .group_by(Posting.account_id, Txn.txn_date, native, Txn.payee_id, Txn.memo)
        .having(func.count(Txn.id) > 1)
        .order_by(Txn.txn_date.desc())
        .limit(30)
    )
    payees = {p.id: p.name for p in db.scalars(select(Payee))}
    duplicates = [
        {
            "account_id": aid,
            "account": names.get(aid),
            "date": d.isoformat(),
            "amount": _s(amt),
            "payee": payees.get(pid),
            "txn_ids": sorted(ids),
            "count": n,
        }
        for aid, d, amt, pid, _memo, ids, n in db.execute(dup_q)
    ]

    # 4. Accounts not reconciled in the last 60 days.
    last_rec = dict(
        db.execute(
            select(Reconciliation.account_id, func.max(Reconciliation.statement_date))
            .where(Reconciliation.status == "FINISHED")
            .group_by(Reconciliation.account_id)
        ).all()
    )
    # Entries marked reconciled before this app (e.g. in Quicken) count as reconciled too.
    for aid, d in db.execute(
        select(Posting.account_id, func.max(Txn.txn_date))
        .join(Txn, Txn.id == Posting.txn_id)
        .where(Posting.cleared == "R")
        .group_by(Posting.account_id)
    ):
        if last_rec.get(aid) is None or d > last_rec[aid]:
            last_rec[aid] = d
    open_counts = dict(
        db.execute(
            select(Posting.account_id, func.count(Posting.id))
            .join(Txn, Txn.id == Posting.txn_id)
            .where(Txn.status == "POSTED", Posting.cleared != "R")
            .group_by(Posting.account_id)
        ).all()
    )
    stale = []
    for a in accounts.values():
        if a.type not in ("ASSET", "LIABILITY") or a.is_closed or a.subtype in ("INVESTMENT",):
            continue
        n = open_counts.get(a.id, 0)
        last = last_rec.get(a.id)
        if n and (last is None or (today - last).days > STALE_DAYS):
            stale.append(
                {
                    "account_id": a.id,
                    "account": a.name,
                    "last_reconciled": last.isoformat() if last else None,
                    "unreconciled": n,
                }
            )
    stale.sort(key=lambda r: r["last_reconciled"] or "")

    # 5. Foreign currencies without a recent rate; securities held without a recent price.
    currencies = {a.currency for a in accounts.values() if a.currency != "MYR" and not a.is_closed}
    rates = []
    for cur in sorted(currencies):
        last = db.scalar(select(func.max(FxRate.rate_date)).where(FxRate.currency == cur))
        if last is None or (today - last).days > 31:
            rates.append({"currency": cur, "last_rate": last.isoformat() if last else None})
    prices = latest_prices(db, today)
    h = holdings(db, today)
    held = {x["security_id"] for a in h["accounts"] for x in a["holdings"]}
    secs = {s.id: s for s in db.scalars(select(Security).where(Security.id.in_(held)))}
    stale_prices = []
    for sid in held:
        p = prices.get(sid)
        if p is None or (today - p[1]).days > 31:
            stale_prices.append(
                {
                    "security_id": sid,
                    "symbol": secs[sid].symbol,
                    "last_price": p[1].isoformat() if p else None,
                }
            )
    negative_cash = [
        {
            "account_id": a["account_id"],
            "account": a["name"],
            "cash": a["cash"],
            "currency": a["currency"],
        }
        for a in h["accounts"]
        if Decimal(a["cash"]) < 0
    ]

    # 6. Far-future dates (usually a typing slip in the year).
    future = list(
        db.execute(
            select(Txn.id, Txn.txn_date)
            .where(Txn.txn_date > today + timedelta(days=60))
            .order_by(Txn.txn_date)
            .limit(20)
        )
    )

    # 7. Backups (on the server; absent on a development machine).
    from app.services.system import backup_status

    backup = backup_status()

    checks = [
        ("backup", 0 if backup is None or backup["ok"] else 1),
        ("unbalanced", len(unbalanced)),
        ("uncategorised", uncategorised["count_last_year"]),
        ("duplicates", len(duplicates)),
        ("reconciliation", len(stale)),
        ("rates", len(rates)),
        ("prices", len(stale_prices)),
        ("negative_cash", len(negative_cash)),
        ("future", len(future)),
    ]
    return {
        "as_of": today.isoformat(),
        "lock_date": (lock.isoformat() if (lock := period_lock(db)) else None),
        "issues": sum(n for _, n in checks),
        "summary": dict(checks),
        "backup": backup,
        "unbalanced": [
            {"txn_id": t, "date": d.isoformat(), "sum": _s(s or ZERO), "postings": n}
            for t, d, s, n in unbalanced
        ],
        "uncategorised": uncategorised,
        "duplicates": duplicates,
        "reconciliation": stale,
        "rates": rates,
        "prices": stale_prices,
        "negative_cash": negative_cash,
        "future": [{"txn_id": t, "date": d.isoformat()} for t, d in future],
    }


def _money_posting_accounts(db: Session, txn_ids: list[int]) -> dict[int, int]:
    out: dict[int, int] = {}
    if not txn_ids:
        return out
    rows = db.execute(
        select(Posting.txn_id, Posting.account_id)
        .join(Account, Account.id == Posting.account_id)
        .where(Posting.txn_id.in_(txn_ids), Account.type.in_(("ASSET", "LIABILITY")))
    )
    for t, a in rows:
        out.setdefault(t, a)
    return out


# --------------------------------------------------------------------------- schedules


def advance(d: date, frequency: str, anchor: int) -> date:
    if frequency == "WEEKLY":
        return d + timedelta(days=7)
    if frequency == "FORTNIGHTLY":
        return d + timedelta(days=14)
    months = {"MONTHLY": 1, "QUARTERLY": 3, "HALF_YEARLY": 6, "YEARLY": 12}[frequency]
    i = d.year * 12 + d.month - 1 + months
    y, m = i // 12, i % 12 + 1
    return date(y, m, min(anchor, calendar.monthrange(y, m)[1]))


def _template_txn(template: dict[str, Any], when: date) -> TxnIn:
    return TxnIn(
        date=when,
        payee=template.get("payee"),
        memo=template.get("memo"),
        reference=template.get("reference"),
        tags=template.get("tags") or [],
        postings=template["postings"],
    )


def save_schedule(db: Session, s: Schedule | None, data: dict[str, Any], user_id: int) -> Schedule:
    if data["frequency"] not in FREQUENCIES:
        raise LedgerError("Unknown frequency.")
    if data.get("end_date") and data["end_date"] < data["next_date"]:
        raise LedgerError("The end date is before the next date.")
    tx = _template_txn(data["template"], data["next_date"])
    _validate(db, tx, None)  # the postings must balance and use open accounts
    if any(p.cleared == "R" for p in tx.postings):
        raise LedgerError("A schedule can't record reconciled lines.")
    creating = s is None
    if s is None:
        s = Schedule()
        db.add(s)
    template = tx.model_dump(mode="json", exclude={"date"})
    s.name = data["name"]
    s.template = template
    s.frequency = data["frequency"]
    s.next_date = data["next_date"]
    s.anchor_day = data["next_date"].day
    s.end_date = data.get("end_date")
    s.auto_post = data.get("auto_post", False)
    s.remind_days = data.get("remind_days", 7)
    s.is_active = data.get("is_active", True)
    db.flush()
    audit.record(
        db,
        "schedule.created" if creating else "schedule.updated",
        user_id=user_id,
        entity="schedule",
        entity_id=s.id,
        after={"name": s.name},
    )
    return s


def template_from_txn(db: Session, txn_id: int) -> dict[str, Any]:
    t = get_txn(db, txn_id)
    return {
        "payee": t.payee.name if t.payee else None,
        "memo": t.memo,
        "reference": None,
        "tags": [x.name for x in t.tags],
        "postings": [
            {
                "account_id": p.account_id,
                "amount": str(p.amount),
                "fx_amount": str(p.fx_amount) if p.fx_amount is not None else None,
                "memo": p.memo,
                "cleared": "U",
            }
            for p in t.postings
        ],
    }


def get_schedule(db: Session, sid: int) -> Schedule:
    s = db.get(Schedule, sid)
    if s is None:
        raise LedgerError("Schedule not found.", 404)
    return s


def _step(s: Schedule) -> None:
    s.next_date = advance(s.next_date, s.frequency, s.anchor_day)
    if s.end_date and s.next_date > s.end_date:
        s.is_active = False


def post_schedule(db: Session, sid: int, user_id: int, when: date | None = None) -> Txn:
    s = get_schedule(db, sid)
    if not s.is_active:
        raise LedgerError("This schedule has ended.", 409)
    if s.loan_id is not None:
        from app.services import loans

        loan = loans.get_loan(db, s.loan_id)
        txn = loans.record_payment(db, loan, when or s.next_date, user_id)
    else:
        txn = create_txn(db, _template_txn(s.template, when or s.next_date), user_id)
    s.last_posted = txn.txn_date
    _step(s)
    db.flush()
    return txn


def skip_schedule(db: Session, sid: int, user_id: int) -> Schedule:
    s = get_schedule(db, sid)
    audit.record(
        db,
        "schedule.skipped",
        user_id=user_id,
        entity="schedule",
        entity_id=s.id,
        after={"date": s.next_date.isoformat()},
    )
    _step(s)
    return s


def run_due(db: Session, today: date, user_id: int) -> dict[str, Any]:
    """Record every automatic schedule that has come due (catching up missed ones)."""
    posted: list[dict[str, Any]] = []
    errors: list[str] = []
    for s in db.scalars(
        select(Schedule).where(Schedule.auto_post, Schedule.is_active, Schedule.next_date <= today)
    ):
        for _ in range(60):
            if not s.is_active or s.next_date > today:
                break
            try:
                with db.begin_nested():
                    txn = post_schedule(db, s.id, user_id)
            except LedgerError as e:
                errors.append(f"{s.name}: {e}")
                break
            posted.append({"schedule": s.name, "date": txn.txn_date.isoformat(), "txn_id": txn.id})
    return {"posted": posted, "errors": errors}


def schedule_out(db: Session, s: Schedule, names: dict[int, str]) -> dict[str, Any]:
    accounts = {
        a.id: a
        for a in db.scalars(
            select(Account).where(Account.id.in_({p["account_id"] for p in s.template["postings"]}))
        )
    }
    money = [
        p
        for p in s.template["postings"]
        if accounts.get(p["account_id"])
        and accounts[p["account_id"]].type in ("ASSET", "LIABILITY")
    ]
    main = money[0] if money else s.template["postings"][0]
    others = [p for p in s.template["postings"] if p is not main]
    return {
        "id": s.id,
        "name": s.name,
        "frequency": s.frequency,
        "next_date": s.next_date.isoformat(),
        "end_date": s.end_date.isoformat() if s.end_date else None,
        "auto_post": s.auto_post,
        "remind_days": s.remind_days,
        "is_active": s.is_active,
        "last_posted": s.last_posted.isoformat() if s.last_posted else None,
        "template": s.template,
        "account_id": main["account_id"],
        "account": names.get(main["account_id"]),
        "amount": main["amount"],
        "counterpart": names.get(others[0]["account_id"]) if len(others) == 1 else "Split",
    }


def upcoming(db: Session, today: date, days: int = 30) -> list[dict[str, Any]]:
    names = full_names(list(db.scalars(select(Account))))
    out = []
    horizon = today + timedelta(days=days)
    for s in db.scalars(select(Schedule).where(Schedule.is_active).order_by(Schedule.next_date)):
        base = schedule_out(db, s, names)
        d, n = s.next_date, 0
        while d <= horizon and n < 12 and (s.end_date is None or d <= s.end_date):
            status = (
                "overdue"
                if d < today
                else ("due" if d <= today + timedelta(days=s.remind_days) else "upcoming")
            )
            out.append({**base, "date": d.isoformat(), "status": status, "is_next": n == 0})
            d, n = advance(d, s.frequency, s.anchor_day), n + 1
    out.sort(key=lambda r: (r["date"], r["name"]))
    return out
