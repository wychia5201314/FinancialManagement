"""Reports: net worth (balance sheet), income and expense (P&L), cash flow, budget vs
actual, spending by payee or tag, and personal finance ratios. Every report is plain data;
``to_csv`` turns its table into a file Excel opens.

Only posted (not void) transactions count. Income is shown as a positive number and
spending as a positive number, as people read them.
"""

import csv
import io
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.models import Account, Payee, Posting, Tag, Txn, txn_tag
from app.models.ledger import CATEGORY_TYPES
from app.services.budget import (
    LIQUID_SUBTYPES,
    _categories,
    _descendants,
    _s,
    add_months,
    budgets_by_month,
    effective_groups,
    months_between,
    tree,
)
from app.services.budget import _settings as budget_settings
from app.services.ledger import LedgerError, full_names

ZERO = Decimal(0)
INTERVALS = ("month", "quarter", "year", "total")
LOAN_SUBTYPES = ("LOAN", "MORTGAGE", "HIRE_PURCHASE", "STUDY_LOAN", "OTHER_LIABILITY")


# --------------------------------------------------------------------------- periods


def periods(first: date, last: date, interval: str) -> list[tuple[str, date, date]]:
    """Split [first, last] into labelled periods: (label, start, end)."""
    if first > last:
        raise LedgerError("The start date is after the end date.")
    if interval not in INTERVALS:
        raise LedgerError("Interval is month, quarter, year or total.")
    if interval == "total":
        return [("Total", first, last)]
    out = []
    start = first
    while start <= last:
        if interval == "month":
            nxt = add_months(start.replace(day=1), 1)
            label = f"{start:%b %Y}"
        elif interval == "quarter":
            q = (start.month - 1) // 3
            nxt = date(start.year, q * 3 + 1, 1)
            nxt = add_months(nxt, 3)
            label = f"Q{q + 1} {start.year}"
        else:
            nxt = date(start.year + 1, 1, 1)
            label = str(start.year)
        end = min(nxt - timedelta(days=1), last)
        out.append((label, start, end))
        start = nxt
    if len(out) > 120:
        raise LedgerError("That is more than 120 columns. Choose a longer interval.")
    return out


def _column_of(cols: list[tuple[str, date, date]], d: date) -> int | None:
    for i, (_, a, b) in enumerate(cols):
        if a <= d <= b:
            return i
    return None


# --------------------------------------------------------------------------- net worth


def _balances_by_day(db: Session, last: date) -> dict[int, list[tuple[date, Decimal]]]:
    """Per balance-sheet account, (date, change) for every day with postings, up to last."""
    rows = db.execute(
        select(Posting.account_id, Txn.txn_date, func.sum(Posting.amount))
        .join(Txn, Txn.id == Posting.txn_id)
        .join(Account, Account.id == Posting.account_id)
        .where(
            Txn.status == "POSTED",
            Txn.txn_date <= last,
            Account.type.in_(("ASSET", "LIABILITY")),
        )
        .group_by(Posting.account_id, Txn.txn_date)
        .order_by(Txn.txn_date)
    )
    out: dict[int, list[tuple[date, Decimal]]] = defaultdict(list)
    for aid, d, amount in rows:
        out[aid].append((d, amount))
    return out


def balance_at(moves: list[tuple[date, Decimal]], when: date) -> Decimal:
    return sum((a for d, a in moves if d <= when), ZERO)


def net_worth(db: Session, first: date, last: date, interval: str) -> dict[str, Any]:
    cols = periods(first, last, interval if interval != "total" else "year")
    ends = [c[2] for c in cols]
    moves = _balances_by_day(db, last)
    accounts = [
        a
        for a in db.scalars(
            select(Account)
            .where(Account.type.in_(("ASSET", "LIABILITY")))
            .order_by(Account.type, Account.subtype, Account.name)
        )
    ]
    from app.services.invest import revaluation

    revals = [revaluation(db, e) for e in ends]  # investments and foreign accounts at market
    rows = []
    for a in accounts:
        values = [
            balance_at(moves.get(a.id, []), e) + revals[i].get(a.id, ZERO)
            for i, e in enumerate(ends)
        ]
        if a.is_closed and all(v == ZERO for v in values):
            continue
        if not moves.get(a.id):
            continue
        rows.append(
            {
                "account_id": a.id,
                "name": a.name,
                "type": a.type,
                "subtype": a.subtype,
                "values": [_s(v) for v in values],
            }
        )

    def total(type_: str) -> list[Decimal]:
        return [
            sum((Decimal(r["values"][i]) for r in rows if r["type"] == type_), ZERO)
            for i in range(len(ends))
        ]

    assets, liabilities = total("ASSET"), total("LIABILITY")
    return {
        "columns": [{"label": c[0], "date": c[2].isoformat()} for c in cols],
        "rows": rows,
        "assets": [_s(x) for x in assets],
        "liabilities": [_s(x) for x in liabilities],
        "net_worth": [_s(a + b) for a, b in zip(assets, liabilities, strict=True)],
    }


# --------------------------------------------------------------------------- income & expense


def _category_sums(
    db: Session, first: date, last: date, tag_id: int | None = None
) -> list[tuple[int, date, Decimal]]:
    q = (
        select(Posting.account_id, Txn.txn_date, func.sum(Posting.amount))
        .join(Txn, Txn.id == Posting.txn_id)
        .join(Account, Account.id == Posting.account_id)
        .where(
            Txn.status == "POSTED",
            Txn.txn_date.between(first, last),
            Account.type.in_(CATEGORY_TYPES),
        )
        .group_by(Posting.account_id, Txn.txn_date)
    )
    if tag_id is not None:
        q = q.join(txn_tag, txn_tag.c.txn_id == Txn.id).where(txn_tag.c.tag_id == tag_id)
    return list(db.execute(q))


def income_expense(
    db: Session, first: date, last: date, interval: str, tag_id: int | None = None
) -> dict[str, Any]:
    cols = periods(first, last, interval)
    cats = _categories(db)
    names = full_names(cats)
    kind = {c.id: c.type for c in cats}
    own: dict[int, list[Decimal]] = {c.id: [ZERO] * len(cols) for c in cats}
    for aid, d, amount in _category_sums(db, first, last, tag_id):
        i = _column_of(cols, d)
        if i is not None:
            own[aid][i] += amount if kind[aid] == "EXPENSE" else -amount
    rows = []
    for n in tree(cats):
        members = [m.cat.id for m in _descendants(n)]
        values = [sum((own[m][i] for m in members), ZERO) for i in range(len(cols))]
        if all(v == ZERO for v in values):
            continue
        rows.append(
            {
                "category_id": n.cat.id,
                "name": n.cat.name,
                "full_name": names[n.cat.id],
                "type": n.cat.type,
                "depth": n.depth,
                "has_children": bool(n.children),
                "values": [_s(v) for v in values],
                "total": _s(sum(values, ZERO)),
            }
        )
    income = [
        sum((own[c.id][i] for c in cats if c.type == "INCOME"), ZERO) for i in range(len(cols))
    ]
    expense = [
        sum((own[c.id][i] for c in cats if c.type == "EXPENSE"), ZERO) for i in range(len(cols))
    ]
    net = [a - b for a, b in zip(income, expense, strict=True)]
    return {
        "columns": [
            {"label": c[0], "from": c[1].isoformat(), "to": c[2].isoformat()} for c in cols
        ],
        "rows": rows,
        "income": [_s(x) for x in income] + [_s(sum(income, ZERO))],
        "expense": [_s(x) for x in expense] + [_s(sum(expense, ZERO))],
        "net": [_s(x) for x in net] + [_s(sum(net, ZERO))],
    }


# --------------------------------------------------------------------------- cash flow


def cash_flow(db: Session, first: date, last: date) -> dict[str, Any]:
    """For each account: opening balance, money in from income, money out to spending,
    transfers in and out (between your own accounts), closing balance."""
    accounts = list(
        db.scalars(
            select(Account)
            .where(Account.type.in_(("ASSET", "LIABILITY")))
            .order_by(Account.type, Account.subtype, Account.name)
        )
    )
    ids = [a.id for a in accounts]
    opening = dict(
        db.execute(
            select(Posting.account_id, func.sum(Posting.amount))
            .join(Txn, Txn.id == Posting.txn_id)
            .where(Txn.status == "POSTED", Txn.txn_date < first, Posting.account_id.in_(ids))
            .group_by(Posting.account_id)
        ).all()
    )
    # A transaction "has a category" if any of its postings is to income or expense
    # (or Opening Balance Equity); otherwise it only moves money between your accounts.
    has_cat = (
        select(func.count())
        .select_from(Posting)
        .join(Account, Account.id == Posting.account_id)
        .where(Posting.txn_id == Txn.id, Account.type.in_(("INCOME", "EXPENSE", "EQUITY")))
        .correlate(Txn)
        .scalar_subquery()
    )
    is_cat = has_cat > 0
    rows_q = (
        select(
            Posting.account_id,
            func.sum(case((is_cat & (Posting.amount > 0), Posting.amount), else_=0)),
            func.sum(case((is_cat & (Posting.amount < 0), -Posting.amount), else_=0)),
            func.sum(case((~is_cat & (Posting.amount > 0), Posting.amount), else_=0)),
            func.sum(case((~is_cat & (Posting.amount < 0), -Posting.amount), else_=0)),
        )
        .join(Txn, Txn.id == Posting.txn_id)
        .where(
            Txn.status == "POSTED",
            Txn.txn_date.between(first, last),
            Posting.account_id.in_(ids),
        )
        .group_by(Posting.account_id)
    )
    flows = {aid: rest for aid, *rest in db.execute(rows_q)}
    rows = []
    totals = [ZERO] * 6
    for a in accounts:
        o = opening.get(a.id, ZERO)
        inc, out, tin, tout = flows.get(a.id, (ZERO, ZERO, ZERO, ZERO))
        closing = o + inc - out + tin - tout
        if a.is_closed and o == ZERO and closing == ZERO and not (inc or out or tin or tout):
            continue
        if a.id not in flows and o == ZERO:
            continue
        values = [o, inc, out, tin, tout, closing]
        totals = [t + v for t, v in zip(totals, values, strict=True)]
        rows.append(
            {
                "account_id": a.id,
                "name": a.name,
                "type": a.type,
                "subtype": a.subtype,
                "opening": _s(o),
                "money_in": _s(inc),
                "money_out": _s(out),
                "transfers_in": _s(tin),
                "transfers_out": _s(tout),
                "closing": _s(closing),
            }
        )
    keys = ["opening", "money_in", "money_out", "transfers_in", "transfers_out", "closing"]
    return {
        "from": first.isoformat(),
        "to": last.isoformat(),
        "rows": rows,
        "totals": {k: _s(v) for k, v in zip(keys, totals, strict=True)},
    }


# --------------------------------------------------------------------------- budget vs actual


def budget_vs_actual(db: Session, first_month: date, last_month: date) -> dict[str, Any]:
    if first_month > last_month:
        raise LedgerError("The start month is after the end month.")
    if len(months_between(first_month, last_month)) > 60:
        raise LedgerError("Choose at most 5 years.")
    cats = _categories(db)
    names = full_names(cats)
    budgets = budgets_by_month(db, first_month, last_month)
    last_day = add_months(last_month, 1) - timedelta(days=1)
    own_b: dict[int, Decimal] = defaultdict(lambda: ZERO)
    own_a: dict[int, Decimal] = defaultdict(lambda: ZERO)
    for (cid, _), amount in budgets.items():
        own_b[cid] += amount
    kind = {c.id: c.type for c in cats}
    for aid, _, amount in _category_sums(db, first_month, last_day):
        own_a[aid] += amount if kind[aid] == "EXPENSE" else -amount
    rows = []
    for n in tree(cats):
        members = [m.cat.id for m in _descendants(n)]
        b = sum((own_b[m] for m in members), ZERO)
        a = sum((own_a[m] for m in members), ZERO)
        if b == ZERO and a == ZERO:
            continue
        # Favourable is positive: spent less than planned, or earned more.
        variance = (b - a) if n.cat.type == "EXPENSE" else (a - b)
        rows.append(
            {
                "category_id": n.cat.id,
                "name": n.cat.name,
                "full_name": names[n.cat.id],
                "type": n.cat.type,
                "depth": n.depth,
                "has_children": bool(n.children),
                "budget": _s(b),
                "actual": _s(a),
                "variance": _s(variance),
                "variance_pct": round(float(variance / b * 100), 1) if b else None,
            }
        )

    def total(type_: str, d: dict[int, Decimal]) -> Decimal:
        return sum((v for k, v in d.items() if kind.get(k) == type_), ZERO)

    return {
        "from": f"{first_month:%Y-%m}",
        "to": f"{last_month:%Y-%m}",
        "rows": rows,
        "totals": {
            "income_budget": _s(total("INCOME", own_b)),
            "income_actual": _s(total("INCOME", own_a)),
            "expense_budget": _s(total("EXPENSE", own_b)),
            "expense_actual": _s(total("EXPENSE", own_a)),
        },
    }


# --------------------------------------------------------------------------- payees and tags


def by_payee_or_tag(db: Session, first: date, last: date, group: str) -> dict[str, Any]:
    """Spending and income per payee (or per tag), from category postings only, so
    transfers between your own accounts don't count."""
    if group not in ("payee", "tag"):
        raise LedgerError("Group by payee or tag.")
    spent = func.sum(case((Account.type == "EXPENSE", Posting.amount), else_=0))
    earned = func.sum(case((Account.type == "INCOME", -Posting.amount), else_=0))
    month = func.date_trunc("month", Txn.txn_date)
    base = (
        select()
        .select_from(Posting)
        .join(Txn, Txn.id == Posting.txn_id)
        .join(Account, Account.id == Posting.account_id)
        .where(
            Txn.status == "POSTED",
            Txn.txn_date.between(first, last),
            Account.type.in_(CATEGORY_TYPES),
        )
    )
    if group == "payee":
        key = func.coalesce(Payee.name, "(no payee)")
        base = base.outerjoin(Payee, Payee.id == Txn.payee_id)
    else:
        key = Tag.name
        base = base.join(txn_tag, txn_tag.c.txn_id == Txn.id).join(Tag, Tag.id == txn_tag.c.tag_id)
    rows = db.execute(
        base.add_columns(key, spent, earned, func.count(func.distinct(Txn.id))).group_by(key)
    ).all()
    trend_rows = db.execute(base.add_columns(key, month, spent).group_by(key, month)).all()
    months = months_between(first.replace(day=1), last.replace(day=1))
    trend: dict[str, list[Decimal]] = defaultdict(lambda: [ZERO] * len(months))
    for name, m, s in trend_rows:
        d = m.date() if hasattr(m, "date") else m
        if d in months:
            trend[name][months.index(d)] += s
    out = [
        {
            "name": name,
            "spent": _s(s),
            "earned": _s(e),
            "count": n,
            "trend": [_s(x) for x in trend[name]] if len(months) <= 36 else [],
        }
        for name, s, e, n in rows
    ]
    out.sort(key=lambda r: (-Decimal(r["spent"]), -Decimal(r["earned"]), r["name"].lower()))
    return {
        "group": group,
        "months": [f"{m:%Y-%m}" for m in months] if len(months) <= 36 else [],
        "rows": out,
        "total_spent": _s(sum((Decimal(r["spent"]) for r in out), ZERO)),
        "total_earned": _s(sum((Decimal(r["earned"]) for r in out), ZERO)),
    }


# --------------------------------------------------------------------------- ratios


def ratios(db: Session, year: int, today: date) -> dict[str, Any]:
    """Personal finance health checks for a calendar year (to date for this year)."""
    first = date(year, 1, 1)
    last = min(date(year, 12, 31), today)
    if last < first:
        raise LedgerError("That year has not started.")
    cats = _categories(db)
    groups = effective_groups(cats, budget_settings(db))
    kind = {c.id: c.type for c in cats}
    income = expense = tax = interest = ZERO
    interest_ids = {c.id for c in cats if c.type == "EXPENSE" and "interest" in c.name.lower()}
    for aid, _, amount in _category_sums(db, first, last):
        if kind[aid] == "INCOME":
            income -= amount
        else:
            expense += amount
            if groups.get(aid) == "TAX":
                tax += amount
            if aid in interest_ids:
                interest += amount
    accounts = {a.id: a for a in db.scalars(select(Account))}
    moves = _balances_by_day(db, last)
    start_nw = sum((balance_at(m, first - timedelta(days=1)) for m in moves.values()), ZERO)
    assets = liabilities = liquid = ZERO
    from app.services.invest import revaluation

    reval = revaluation(db, last)
    for aid, m in moves.items():
        b = balance_at(m, last) + reval.get(aid, ZERO)
        a = accounts[aid]
        if a.type == "ASSET":
            assets += b
            if a.subtype in LIQUID_SUBTYPES:
                liquid += b
        else:
            liabilities += b
    # Principal repaid on loans: transfers into loan accounts during the year.
    principal = (
        db.scalar(
            select(func.coalesce(func.sum(Posting.amount), 0))
            .join(Txn, Txn.id == Posting.txn_id)
            .join(Account, Account.id == Posting.account_id)
            .where(
                Txn.status == "POSTED",
                Txn.txn_date.between(first, last),
                Account.type == "LIABILITY",
                Account.subtype.in_(LOAN_SUBTYPES),
                Posting.amount > 0,
            )
        )
        or ZERO
    )
    months = (last.year - first.year) * 12 + last.month - first.month + 1
    spending_ex_tax = expense - tax
    monthly_spend = spending_ex_tax / months if months else ZERO
    end_nw = assets + liabilities

    def pct(a: Decimal, b: Decimal) -> float | None:
        return round(float(a / b * 100), 1) if b > 0 else None

    return {
        "year": year,
        "from": first.isoformat(),
        "to": last.isoformat(),
        "income": _s(income),
        "expenses": _s(expense),
        "tax": _s(tax),
        "net_worth_start": _s(start_nw),
        "net_worth_end": _s(end_nw),
        "net_worth_change": _s(end_nw - start_nw),
        "measures": [
            {
                "key": "savings_rate",
                "label": "Savings rate",
                "value": pct(income - expense, income),
                "unit": "%",
                "guide": "20% or more is healthy.",
                "good": (pct(income - expense, income) or 0) >= 20,
                "detail": "(Income − spending) ÷ income",
            },
            {
                "key": "expense_ratio",
                "label": "Spending (excluding tax) to income",
                "value": pct(spending_ex_tax, income),
                "unit": "%",
                "guide": "Below 70% leaves room to save.",
                "good": (pct(spending_ex_tax, income) or 999) < 70,
                "detail": "Spending other than tax ÷ income",
            },
            {
                "key": "debt_service",
                "label": "Debt service ratio",
                "value": pct(principal + interest, income),
                "unit": "%",
                "guide": "Malaysian banks generally look for below 60%; below 40% is comfortable.",
                "good": (pct(principal + interest, income) or 0) < 40,
                "detail": "Loan principal repaid + interest paid ÷ income",
            },
            {
                "key": "debt_to_assets",
                "label": "Debt to assets",
                "value": pct(-liabilities, assets),
                "unit": "%",
                "guide": "Below 50%, falling over time.",
                "good": (pct(-liabilities, assets) or 0) < 50,
                "detail": "Loans and card balances ÷ assets, at the end of the period",
            },
            {
                "key": "emergency_months",
                "label": "Emergency fund cover",
                "value": round(float(liquid / monthly_spend), 1) if monthly_spend > 0 else None,
                "unit": "months",
                "guide": "3 to 6 months of spending in cash, bank, e-wallets and FDs.",
                "good": (float(liquid / monthly_spend) if monthly_spend > 0 else 99) >= 3,
                "detail": "Liquid assets ÷ average monthly spending (excluding tax)",
            },
        ],
    }


# --------------------------------------------------------------------------- CSV


def to_csv(header: list[str], rows: list[list[Any]]) -> str:
    """CSV with a byte-order mark, so Excel opens it as UTF-8 (e.g. 'Lotus's', '—')."""
    buf = io.StringIO()
    buf.write("﻿")
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(header)
    for r in rows:
        w.writerow(["" if v is None else v for v in r])
    return buf.getvalue()


def indent(name: str, depth: int) -> str:
    return ("  " * depth) + name
