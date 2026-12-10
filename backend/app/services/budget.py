"""Budgets, budget vs actual, rollover, 50/30/20, savings goals and dashboard figures.

Budget amounts are always positive: the money you plan to spend in an expense category,
or to receive in an income category. "Actual" is shown the same way round (spending as a
positive number, income as a positive number), from posted (not void) transactions.

Rollover: for a category with rollover on, what is left at the end of a month (budget
plus anything carried in, less what was spent) carries into the next month. Overspending
carries too, as a negative amount, so a costly month is made up later. The chain starts
at the category's first budgeted month.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_CEILING, Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Account, BudgetLine, BudgetSetting, Goal, Posting, Txn
from app.models.budget import BUDGET_GROUPS
from app.models.ledger import CATEGORY_TYPES
from app.services import audit
from app.services.ledger import LedgerError, account_balances, full_names, get_account


def _market_values(db: Session, on: date) -> dict[int, Decimal]:
    from app.services.invest import market_values  # invest builds on budget's neighbours

    return market_values(db, on)


ZERO = Decimal(0)
CENT = Decimal("0.01")
LIQUID_SUBTYPES = ("CHECKING", "SAVINGS", "CASH", "EWALLET", "FIXED_DEPOSIT")


# --------------------------------------------------------------------------- months


def month_start(text: str) -> date:
    try:
        y, m = (int(x) for x in text.split("-"))
        return date(y, m, 1)
    except (ValueError, TypeError) as e:
        raise LedgerError(f"{text!r} is not a month (YYYY-MM).") from e


def add_months(d: date, n: int) -> date:
    i = d.year * 12 + d.month - 1 + n
    return date(i // 12, i % 12 + 1, 1)


def months_between(first: date, last: date) -> list[date]:
    out, d = [], first
    while d <= last:
        out.append(d)
        d = add_months(d, 1)
    return out


def spread(total: Decimal, parts: int = 12) -> list[Decimal]:
    """Split an amount into equal monthly parts that add up exactly, to the sen."""
    cents = int((total / CENT).to_integral_value())
    base, extra = divmod(cents, parts)
    return [Decimal(base + (1 if i < extra else 0)) * CENT for i in range(parts)]


# --------------------------------------------------------------------------- queries


def _categories(db: Session) -> list[Account]:
    return list(
        db.scalars(select(Account).where(Account.type.in_(CATEGORY_TYPES)).order_by(Account.name))
    )


def actuals_by_month(
    db: Session, first: date, last_month: date, category_ids: list[int] | None = None
) -> dict[tuple[int, date], Decimal]:
    """Raw posting sums (debit positive) per category per month, first..last_month."""
    month = func.date_trunc("month", Txn.txn_date)
    q = (
        select(Posting.account_id, month, func.sum(Posting.amount))
        .join(Txn, Txn.id == Posting.txn_id)
        .join(Account, Account.id == Posting.account_id)
        .where(
            Txn.status == "POSTED",
            Txn.txn_date >= first,
            Txn.txn_date < add_months(last_month, 1),
            Account.type.in_(CATEGORY_TYPES),
        )
        .group_by(Posting.account_id, month)
    )
    if category_ids is not None:
        q = q.where(Posting.account_id.in_(category_ids))
    out: dict[tuple[int, date], Decimal] = {}
    for aid, m, total in db.execute(q):
        d = m.date() if hasattr(m, "date") else m
        out[(aid, d)] = total
    return out


def budgets_by_month(
    db: Session, first: date, last: date, category_ids: list[int] | None = None
) -> dict[tuple[int, date], Decimal]:
    q = select(BudgetLine).where(BudgetLine.month >= first, BudgetLine.month <= last)
    if category_ids is not None:
        q = q.where(BudgetLine.category_id.in_(category_ids))
    return {(b.category_id, b.month): b.amount for b in db.scalars(q)}


def _settings(db: Session) -> dict[int, BudgetSetting]:
    return {s.category_id: s for s in db.scalars(select(BudgetSetting))}


def effective_groups(cats: list[Account], settings: dict[int, BudgetSetting]) -> dict[int, str]:
    by_id = {c.id: c for c in cats}
    out: dict[int, str] = {}

    def group(c: Account) -> str | None:
        s = settings.get(c.id)
        if s and s.grp:
            return s.grp
        parent = by_id.get(c.parent_id) if c.parent_id else None
        return group(parent) if parent else None

    for c in cats:
        if c.type == "EXPENSE":
            g = group(c)
            if g:
                out[c.id] = g
    return out


def _sign(c: Account) -> int:
    """Spending in an expense category is a debit; income is a credit."""
    return 1 if c.type == "EXPENSE" else -1


def carry_in(
    db: Session, cats: list[Account], settings: dict[int, BudgetSetting], month: date
) -> dict[int, Decimal]:
    """What each rollover category brings into ``month`` from earlier months."""
    roll = [
        c for c in cats if c.type == "EXPENSE" and settings.get(c.id) and settings[c.id].rollover
    ]
    if not roll:
        return {}
    ids = [c.id for c in roll]
    starts = dict(
        db.execute(
            select(BudgetLine.category_id, func.min(BudgetLine.month))
            .where(BudgetLine.category_id.in_(ids), BudgetLine.month < month)
            .group_by(BudgetLine.category_id)
        ).all()
    )
    if not starts:
        return {}
    first = min(starts.values())
    prev = add_months(month, -1)
    budgets = budgets_by_month(db, first, prev, ids)
    spent = actuals_by_month(db, first, prev, ids)
    out: dict[int, Decimal] = {}
    for cid, start in starts.items():
        carry = ZERO
        for m in months_between(start, prev):
            carry = carry + budgets.get((cid, m), ZERO) - spent.get((cid, m), ZERO)
        out[cid] = carry
    return out


# --------------------------------------------------------------------------- tree helpers


@dataclass
class Node:
    cat: Account
    depth: int
    children: list["Node"] = field(default_factory=list)


def tree(cats: list[Account]) -> list[Node]:
    """Income first, then expenses; each parent followed by its children, by name."""
    nodes = {c.id: Node(c, 0) for c in cats}
    roots: list[Node] = []
    for c in cats:
        parent = nodes.get(c.parent_id) if c.parent_id else None
        if parent:
            parent.children.append(nodes[c.id])
        else:
            roots.append(nodes[c.id])

    def key(n: Node) -> tuple:
        return (n.cat.type != "INCOME", n.cat.system_code is not None, n.cat.name.lower())

    out: list[Node] = []

    def walk(n: Node, depth: int) -> None:
        n.depth = depth
        out.append(n)
        for ch in sorted(n.children, key=key):
            walk(ch, depth + 1)

    for r in sorted(roots, key=key):
        walk(r, 0)
    return out


def _descendants(n: Node) -> list[Node]:
    out = [n]
    for ch in n.children:
        out.extend(_descendants(ch))
    return out


def _s(d: Decimal) -> str:
    return str(d.quantize(CENT))


# --------------------------------------------------------------------------- month view


def month_view(db: Session, month: date) -> dict[str, Any]:
    cats = _categories(db)
    names = full_names(cats)
    settings = _settings(db)
    groups = effective_groups(cats, settings)
    budgets = budgets_by_month(db, month, month)
    raw = actuals_by_month(db, month, month)
    carries = carry_in(db, cats, settings, month)

    own: dict[int, dict[str, Decimal]] = {}
    for c in cats:
        b = budgets.get((c.id, month), ZERO)
        carry = carries.get(c.id, ZERO)
        actual = raw.get((c.id, month), ZERO) * _sign(c)
        own[c.id] = {"budget": b, "carry": carry, "actual": actual}

    rows = []
    nodes = tree(cats)
    for n in nodes:
        c = n.cat
        members = _descendants(n)
        budget = sum((own[m.cat.id]["budget"] for m in members), ZERO)
        carry = sum((own[m.cat.id]["carry"] for m in members), ZERO)
        actual = sum((own[m.cat.id]["actual"] for m in members), ZERO)
        available = budget + carry
        if c.type == "EXPENSE":
            remaining = available - actual
            pct = float(actual / available * 100) if available > 0 else None
            if available <= 0:
                status = "none" if actual == 0 else "unbudgeted"
            elif remaining < 0:
                status = "over"
            elif pct is not None and pct >= 90:
                status = "near"
            else:
                status = "ok"
        else:
            remaining = actual - budget
            pct = float(actual / budget * 100) if budget > 0 else None
            status = "none" if budget == 0 else ("ok" if actual >= budget else "short")
        s = settings.get(c.id)
        rows.append(
            {
                "category_id": c.id,
                "name": c.name,
                "full_name": names[c.id],
                "type": c.type,
                "parent_id": c.parent_id,
                "depth": n.depth,
                "has_children": bool(n.children),
                "is_system": c.system_code is not None,
                "rollover": bool(s and s.rollover),
                "group": s.grp if s else None,
                "effective_group": groups.get(c.id),
                "own_budget": _s(own[c.id]["budget"]),
                "budget": _s(budget),
                "carry_in": _s(carry),
                "available": _s(available),
                "actual": _s(actual),
                "remaining": _s(remaining),
                "pct": round(pct, 1) if pct is not None else None,
                "status": status,
            }
        )

    tops = [n for n in nodes if n.depth == 0]
    income_budget = sum((own[c.id]["budget"] for c in cats if c.type == "INCOME"), ZERO)
    income_actual = sum((own[c.id]["actual"] for c in cats if c.type == "INCOME"), ZERO)
    expense_budget = sum((own[c.id]["budget"] for c in cats if c.type == "EXPENSE"), ZERO)
    expense_carry = sum((own[c.id]["carry"] for c in cats if c.type == "EXPENSE"), ZERO)
    expense_actual = sum((own[c.id]["actual"] for c in cats if c.type == "EXPENSE"), ZERO)
    unbudgeted = ZERO
    for n in tops:
        if n.cat.type != "EXPENSE":
            continue
        members = _descendants(n)
        avail = sum((own[m.cat.id]["budget"] + own[m.cat.id]["carry"] for m in members), ZERO)
        if avail <= 0:
            unbudgeted += sum((own[m.cat.id]["actual"] for m in members), ZERO)

    return {
        "month": f"{month:%Y-%m}",
        "rows": rows,
        "totals": {
            "income_budget": _s(income_budget),
            "income_actual": _s(income_actual),
            "expense_budget": _s(expense_budget),
            "expense_available": _s(expense_budget + expense_carry),
            "expense_actual": _s(expense_actual),
            "expense_remaining": _s(expense_budget + expense_carry - expense_actual),
            "unbudgeted_actual": _s(unbudgeted),
            # Zero-based budgeting: every ringgit of planned income given a job.
            "left_to_budget": _s(income_budget - expense_budget),
        },
        "fifty_thirty_twenty": {
            "planned": _split_503020(cats, groups, own, "budget"),
            "actual": _split_503020(cats, groups, own, "actual"),
        },
    }


def _split_503020(
    cats: list[Account], groups: dict[int, str], own: dict[int, dict[str, Decimal]], key: str
) -> dict[str, Any]:
    income = sum((own[c.id][key] for c in cats if c.type == "INCOME"), ZERO)
    by_group: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for c in cats:
        if c.type == "EXPENSE":
            by_group[groups.get(c.id, "OTHER")] += own[c.id][key]
    after_tax = income - by_group["TAX"]
    savings = after_tax - by_group["NEEDS"] - by_group["WANTS"] - by_group["OTHER"]

    def pct(x: Decimal) -> float | None:
        return round(float(x / after_tax * 100), 1) if after_tax > 0 else None

    return {
        "after_tax_income": _s(after_tax),
        "needs": _s(by_group["NEEDS"]),
        "wants": _s(by_group["WANTS"]),
        "other": _s(by_group["OTHER"]),
        "savings": _s(savings),
        "needs_pct": pct(by_group["NEEDS"]),
        "wants_pct": pct(by_group["WANTS"] + by_group["OTHER"]),
        "savings_pct": pct(savings),
    }


# --------------------------------------------------------------------------- year view


def year_view(db: Session, year: int) -> dict[str, Any]:
    first, last = date(year, 1, 1), date(year, 12, 1)
    months = months_between(first, last)
    cats = _categories(db)
    names = full_names(cats)
    settings = _settings(db)
    budgets = budgets_by_month(db, first, last)
    raw = actuals_by_month(db, first, last)
    prev_raw = actuals_by_month(db, date(year - 1, 1, 1), date(year - 1, 12, 1))

    own_b = {c.id: [budgets.get((c.id, m), ZERO) for m in months] for c in cats}
    own_a = {c.id: [raw.get((c.id, m), ZERO) * _sign(c) for m in months] for c in cats}
    last_year = {
        c.id: sum((prev_raw.get((c.id, date(year - 1, i, 1)), ZERO) for i in range(1, 13)), ZERO)
        * _sign(c)
        for c in cats
    }
    rows = []
    for n in tree(cats):
        c = n.cat
        members = [m.cat.id for m in _descendants(n)]
        tb = [sum((own_b[i][k] for i in members), ZERO) for k in range(12)]
        ta = [sum((own_a[i][k] for i in members), ZERO) for k in range(12)]
        s = settings.get(c.id)
        rows.append(
            {
                "category_id": c.id,
                "name": c.name,
                "full_name": names[c.id],
                "type": c.type,
                "parent_id": c.parent_id,
                "depth": n.depth,
                "has_children": bool(n.children),
                "is_system": c.system_code is not None,
                "rollover": bool(s and s.rollover),
                "own_budget": [_s(x) for x in own_b[c.id]],
                "budget": [_s(x) for x in tb],
                "actual": [_s(x) for x in ta],
                "total_budget": _s(sum(tb, ZERO)),
                "total_actual": _s(sum(ta, ZERO)),
                "last_year_actual": _s(sum((last_year[i] for i in members), ZERO)),
            }
        )

    def col(type_: str, data: dict[int, list[Decimal]]) -> list[str]:
        return [_s(sum((data[c.id][k] for c in cats if c.type == type_), ZERO)) for k in range(12)]

    return {
        "year": year,
        "rows": rows,
        "totals": {
            "income_budget": col("INCOME", own_b),
            "income_actual": col("INCOME", own_a),
            "expense_budget": col("EXPENSE", own_b),
            "expense_actual": col("EXPENSE", own_a),
        },
    }


# --------------------------------------------------------------------------- editing


def _check_category(db: Session, category_id: int) -> Account:
    acc = get_account(db, category_id)
    if acc.type not in CATEGORY_TYPES:
        raise LedgerError("Budgets are set on income and expense categories.")
    return acc


def _upsert(db: Session, category_id: int, month: date, amount: Decimal) -> None:
    line = db.scalar(
        select(BudgetLine).where(BudgetLine.category_id == category_id, BudgetLine.month == month)
    )
    if amount == ZERO:
        if line is not None:
            db.delete(line)
    elif line is None:
        db.add(BudgetLine(category_id=category_id, month=month, amount=amount))
    else:
        line.amount = amount


def set_amounts(db: Session, items: list[tuple[int, date, Decimal]], user_id: int) -> int:
    checked: set[int] = set()
    for cid, month, amount in items:
        if cid not in checked:
            _check_category(db, cid)
            checked.add(cid)
        if amount < 0:
            raise LedgerError("A budget amount cannot be negative.")
        _upsert(db, cid, month, amount)
    db.flush()
    audit.record(
        db,
        "budget.updated",
        user_id=user_id,
        entity="budget",
        after={
            "changes": [
                {"category_id": c, "month": f"{m:%Y-%m}", "amount": str(a)} for c, m, a in items
            ][:200]
        },
    )
    return len(items)


def fill_year(
    db: Session, category_id: int, year: int, mode: str, amount: Decimal | None, user_id: int
) -> None:
    """Fill a category's 12 months: the same amount each month, a yearly total spread
    evenly, or from last year's actual spending (month by month, or the average)."""
    cat = _check_category(db, category_id)
    months = months_between(date(year, 1, 1), date(year, 12, 1))
    if mode in ("same", "spread"):
        if amount is None or amount < 0:
            raise LedgerError("Give the amount.")
        values = [amount] * 12 if mode == "same" else spread(amount)
    elif mode in ("last_year", "average"):
        prev = actuals_by_month(db, date(year - 1, 1, 1), date(year - 1, 12, 1), [category_id])
        by_month = [
            max(prev.get((category_id, date(year - 1, i, 1)), ZERO) * _sign(cat), ZERO)
            for i in range(1, 13)
        ]
        values = by_month if mode == "last_year" else spread(sum(by_month, ZERO))
        values = [v.quantize(CENT, rounding=ROUND_CEILING) for v in values]
    else:
        raise LedgerError("Unknown fill mode.")
    set_amounts(db, [(category_id, m, v) for m, v in zip(months, values, strict=True)], user_id)


def copy_month(db: Session, src: date, dst: date, overwrite: bool, user_id: int) -> int:
    lines = list(db.scalars(select(BudgetLine).where(BudgetLine.month == src)))
    existing = {
        b.category_id for b in db.scalars(select(BudgetLine).where(BudgetLine.month == dst))
    }
    items = [
        (b.category_id, dst, b.amount) for b in lines if overwrite or b.category_id not in existing
    ]
    if items:
        set_amounts(db, items, user_id)
    return len(items)


def set_setting(
    db: Session, category_id: int, fields: set[str], rollover: bool | None, grp: str | None
) -> BudgetSetting:
    cat = _check_category(db, category_id)
    s = db.get(BudgetSetting, category_id)
    if s is None:
        s = BudgetSetting(category_id=category_id, rollover=False)
        db.add(s)
    if "rollover" in fields and rollover is not None:
        if rollover and cat.type != "EXPENSE":
            raise LedgerError("Rollover is for expense categories.")
        s.rollover = rollover
    if "group" in fields:
        if grp is not None and grp not in BUDGET_GROUPS:
            raise LedgerError("The group is NEEDS, WANTS or TAX.")
        if grp is not None and cat.type != "EXPENSE":
            raise LedgerError("Only expense categories have a 50/30/20 group.")
        s.grp = grp
    db.flush()
    return s


def merge_budget_into(db: Session, from_id: int, to_id: int) -> None:
    """When a category is deleted and its transactions move, its budget moves too."""
    for line in list(db.scalars(select(BudgetLine).where(BudgetLine.category_id == from_id))):
        target = db.scalar(
            select(BudgetLine).where(
                BudgetLine.category_id == to_id, BudgetLine.month == line.month
            )
        )
        if target is None:
            line.category_id = to_id
        else:
            target.amount += line.amount
            db.delete(line)
    db.flush()


# --------------------------------------------------------------------------- goals


def average_monthly_spending(db: Session, today: date, months: int = 6) -> Decimal:
    """Average spending over the last ``months`` complete months, leaving out tax
    (PCB is taken before the salary reaches you, so it needs no emergency cover)."""
    cats = _categories(db)
    groups = effective_groups(cats, _settings(db))
    this_month = today.replace(day=1)
    first = add_months(this_month, -months)
    raw = actuals_by_month(db, first, add_months(this_month, -1))
    expense = {c.id for c in cats if c.type == "EXPENSE" and groups.get(c.id) != "TAX"}
    total = sum((v for (cid, _), v in raw.items() if cid in expense), ZERO)
    return (total / months).quantize(CENT)


def goal_status(
    db: Session, g: Goal, today: date, balances=None, avg=None, market=None
) -> dict[str, Any]:
    balances = balances if balances is not None else account_balances(db)
    market = market if market is not None else _market_values(db, today)
    if g.account_ids:
        current = sum(
            (market.get(a, balances[a].balance) for a in g.account_ids if a in balances), ZERO
        )
    else:
        current = g.saved_manual
    if g.kind == "EMERGENCY":
        avg = avg if avg is not None else average_monthly_spending(db, today)
        target = (avg * g.emergency_months).quantize(CENT)
    else:
        target = g.target_amount or ZERO
    remaining = max(target - current, ZERO)
    months_left = None
    monthly = None
    if g.target_date and remaining > 0:
        months_left = max(
            (g.target_date.year - today.year) * 12 + g.target_date.month - today.month, 1
        )
        monthly = (remaining / months_left).quantize(CENT, rounding=ROUND_CEILING)
    return {
        "id": g.id,
        "name": g.name,
        "kind": g.kind,
        "target_amount": _s(target),
        "emergency_months": g.emergency_months,
        "target_date": g.target_date.isoformat() if g.target_date else None,
        "account_ids": list(g.account_ids or []),
        "saved_manual": _s(g.saved_manual),
        "note": g.note,
        "is_archived": g.is_archived,
        "current": _s(current),
        "remaining": _s(remaining),
        "pct": round(float(min(current / target, Decimal(1)) * 100), 1) if target > 0 else None,
        "months_left": months_left,
        "monthly_needed": _s(monthly) if monthly is not None else None,
        "average_monthly_spending": _s(avg) if g.kind == "EMERGENCY" and avg is not None else None,
    }


def _check_goal_accounts(db: Session, ids: list[int]) -> None:
    for aid in ids:
        acc = get_account(db, aid)
        if acc.type != "ASSET":
            raise LedgerError("Link a goal to asset accounts (savings, FD, ASB…).")


def save_goal(db: Session, goal: Goal | None, data: dict[str, Any], user_id: int) -> Goal:
    _check_goal_accounts(db, data.get("account_ids") or [])
    if data.get("kind") == "TARGET" and not data.get("target_amount"):
        raise LedgerError("Give the target amount.")
    creating = goal is None
    if goal is None:
        goal = Goal()
        db.add(goal)
    for k, v in data.items():
        setattr(goal, k, v)
    if goal.kind == "EMERGENCY":
        goal.target_amount = None
    db.flush()
    audit.record(
        db,
        "goal.created" if creating else "goal.updated",
        user_id=user_id,
        entity="goal",
        entity_id=goal.id,
        after={"name": goal.name, "kind": goal.kind},
    )
    return goal


# --------------------------------------------------------------------------- dashboard


def net_worth_by_month(db: Session, months: list[date]) -> list[Decimal]:
    """Net worth (assets + liabilities) at the end of each month."""
    m = func.date_trunc("month", Txn.txn_date)
    rows = db.execute(
        select(m, func.sum(Posting.amount))
        .join(Txn, Txn.id == Posting.txn_id)
        .join(Account, Account.id == Posting.account_id)
        .where(
            Txn.status == "POSTED",
            Account.type.in_(("ASSET", "LIABILITY")),
            Txn.txn_date < add_months(months[-1], 1),
        )
        .group_by(m)
        .order_by(m)
    ).all()
    from app.services.invest import revaluation

    out, running, i = [], ZERO, 0
    deltas = [((d.date() if hasattr(d, "date") else d), v) for d, v in rows]
    for month in months:
        while i < len(deltas) and deltas[i][0] <= month:
            running += deltas[i][1]
            i += 1
        # Investments at market and foreign accounts at the rate, at the month end.
        end = add_months(month, 1) - timedelta(days=1)
        out.append(running + sum(revaluation(db, end).values(), ZERO))
    return out


def dashboard(db: Session, month: date, today: date) -> dict[str, Any]:
    view = month_view(db, month)
    expense_tops = [r for r in view["rows"] if r["type"] == "EXPENSE" and r["depth"] == 0]
    watch = sorted(
        (r for r in expense_tops if r["status"] in ("over", "near")),
        key=lambda r: -(r["pct"] or 0),
    )[:5]
    spending = sorted(
        (r for r in expense_tops if Decimal(r["actual"]) > 0),
        key=lambda r: -Decimal(r["actual"]),
    )

    months = months_between(add_months(month, -11), month)
    cats = _categories(db)
    raw = actuals_by_month(db, months[0], months[-1])
    kinds = {c.id: c.type for c in cats}
    income = [ZERO] * 12
    expenses = [ZERO] * 12
    for (cid, m), v in raw.items():
        k = months.index(m)
        if kinds.get(cid) == "INCOME":
            income[k] -= v
        elif kinds.get(cid) == "EXPENSE":
            expenses[k] += v
    worth = net_worth_by_month(db, months)

    balances = account_balances(db)
    market = _market_values(db, today)
    liquid = sum(
        (
            market.get(a.id, balances[a.id].balance)
            for a in db.scalars(
                select(Account).where(
                    Account.type == "ASSET",
                    Account.subtype.in_(LIQUID_SUBTYPES),
                    ~Account.is_closed,
                )
            )
            if a.id in balances
        ),
        ZERO,
    )
    avg = average_monthly_spending(db, today)
    goals = [
        goal_status(db, g, today, balances, avg, market)
        for g in db.scalars(select(Goal).where(~Goal.is_archived).order_by(Goal.id))
    ]
    return {
        "month": view["month"],
        "budget": {**view["totals"], "watch": watch},
        "spending_by_category": [
            {
                "category_id": r["category_id"],
                "name": r["name"],
                "actual": r["actual"],
                "budget": r["available"],
            }
            for r in spending
        ],
        "trend": [
            {
                "month": f"{m:%Y-%m}",
                "income": _s(income[k]),
                "expenses": _s(expenses[k]),
                "net_worth": _s(worth[k]),
            }
            for k, m in enumerate(months)
        ],
        "emergency": {
            "liquid_assets": _s(liquid),
            "average_monthly_spending": _s(avg),
            "months_covered": round(float(liquid / avg), 1) if avg > 0 else None,
        },
        "goals": goals,
        "fifty_thirty_twenty": view["fifty_thirty_twenty"]["actual"],
    }
