"""Subscriptions and spending insights, found in your own history.

Recurring charges: the same payee and category at a steady interval (weekly, monthly,
quarterly, yearly) at least three times. For each: the typical amount, what it costs a
year, when the next one is due, whether the price went up, and whether it seems to
have stopped (or been cancelled). Bills that vary (electricity, water) are kept,
marked as varying.

Spending changes: a month against the average of the three before it, by category and
by payee; new payees; and single transactions far above what that payee usually costs.
"""

import statistics
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, aliased

from app.models import Account, Payee, Posting, Schedule, Txn
from app.services.budget import add_months
from app.services.ledger import full_names

ZERO = Decimal(0)
FREQUENCIES = [  # name, typical days, tolerance, times a year
    ("WEEKLY", 7, 2, 52),
    ("MONTHLY", 30.4, 5, 12),
    ("QUARTERLY", 91, 10, 4),
    ("HALF_YEARLY", 182, 15, 2),
    ("YEARLY", 365, 20, 1),
]


def _q(x: Decimal) -> str:
    return str(x.quantize(Decimal("0.01")))


LOAN_SUBTYPES = ("LOAN", "MORTGAGE", "HIRE_PURCHASE", "STUDY_LOAN")


def _spending(db: Session, first: date, last: date, bills_only: bool = False) -> list[tuple]:
    """Each expense line: date, payee id, payee name, category id, amount (positive),
    txn id. Refunds (negative) are left out of the patterns. For bills, deductions
    inside a salary (PCB, SOCSO) and loan instalments (on the Loans page) are left out."""
    q = (
        select(Txn.txn_date, Txn.payee_id, Payee.name, Posting.account_id, Posting.amount, Txn.id)
        .join(Posting, Posting.txn_id == Txn.id)
        .join(Account, Account.id == Posting.account_id)
        .outerjoin(Payee, Payee.id == Txn.payee_id)
        .where(
            Txn.status == "POSTED",
            Txn.txn_date.between(first, last),
            Account.type == "EXPENSE",
            Posting.amount > 0,
        )
        .order_by(Txn.txn_date)
    )
    if bills_only:
        p2, a2 = aliased(Posting), aliased(Account)
        excluded = (
            select(p2.txn_id)
            .join(a2, a2.id == p2.account_id)
            .where(
                (a2.type == "INCOME") | ((a2.type == "LIABILITY") & a2.subtype.in_(LOAN_SUBTYPES))
            )
            .scalar_subquery()
        )
        q = q.where(Txn.id.not_in(excluded))
    return db.execute(q).all()


def subscriptions(db: Session, today: date) -> dict[str, Any]:
    rows = _spending(db, today - timedelta(days=1200), today, bills_only=True)  # 3 yearly
    names = full_names(list(db.scalars(select(Account))))
    groups: dict[tuple, list[tuple[date, Decimal]]] = defaultdict(list)
    payee_names: dict[int, str] = {}
    for d, pid, pname, cat, amount, _ in rows:
        if pid is None:
            continue
        payee_names[pid] = pname
        groups[(pid, cat)].append((d, amount))
    scheduled = {
        (s.template or {}).get("payee", "").lower()
        for s in db.scalars(select(Schedule).where(Schedule.is_active))
    }
    found = []
    for (pid, cat), items in groups.items():
        # one charge a day per payee and category (a split or a correction)
        by_day: dict[date, Decimal] = defaultdict(lambda: ZERO)
        for d, a in items:
            by_day[d] += a
        days = sorted(by_day)
        if len(days) < 3:
            continue
        gaps = [(b - a).days for a, b in zip(days, days[1:], strict=False)]
        gap = statistics.median(gaps)
        freq = next((f for f in FREQUENCIES if abs(gap - f[1]) <= f[2]), None)
        if freq is None:
            continue
        name, typical, tol, per_year = freq
        steady = sum(1 for g in gaps if abs(g - typical) <= tol * 1.5) / len(gaps)
        if steady < 0.7:
            continue
        amounts = [by_day[d] for d in days]
        last_d, last_a = days[-1], amounts[-1]
        # A price rise: the latest amount (however many times charged since) is a step
        # up from a steady amount before it.
        run = len(amounts)
        while run > 0 and abs(amounts[run - 1] - last_a) <= last_a * Decimal("0.01"):
            run -= 1
        before = amounts[max(0, run - 4) : run]
        rise = None
        if before:
            b_med = Decimal(statistics.median(before))
            b_spread = (max(before) - min(before)) / b_med if b_med else ZERO
            if b_spread <= Decimal("0.05") and last_a > b_med * Decimal("1.02"):
                rise = {
                    "from": _q(b_med),
                    "to": _q(last_a),
                    "pct": round(float((last_a - b_med) / b_med * 100), 1),
                }
        recent = amounts[-min(len(amounts), 6) :]
        median = last_a if rise else Decimal(statistics.median(recent))
        spread = (max(recent) - min(recent)) / median if median else ZERO
        varies = spread > Decimal("0.15") and rise is None
        next_d = last_d + timedelta(days=round(typical))
        overdue_days = (today - next_d).days
        stopped = overdue_days > max(tol * 2, typical * 0.5)
        found.append(
            {
                "payee": payee_names[pid],
                "payee_id": pid,
                "category": names.get(cat),
                "category_id": cat,
                "frequency": name,
                "times": len(days),
                "first_date": days[0].isoformat(),
                "last_date": last_d.isoformat(),
                "next_date": next_d.isoformat(),
                "typical": _q(median),
                "last_amount": _q(last_a),
                "varies": varies,
                "yearly_cost": _q(median * per_year),
                "monthly_cost": _q(median * per_year / 12),
                "price_rise": rise,
                "status": "stopped" if stopped else "active",
                "overdue": not stopped and overdue_days > 0,
                "new": (today - days[0]).days < 120,
                "scheduled": payee_names[pid].lower() in scheduled,
            }
        )
    found.sort(key=lambda x: (x["status"] != "active", -Decimal(x["yearly_cost"])))
    active = [f for f in found if f["status"] == "active"]
    return {
        "items": found,
        "monthly_total": _q(sum((Decimal(f["monthly_cost"]) for f in active), ZERO)),
        "yearly_total": _q(sum((Decimal(f["yearly_cost"]) for f in active), ZERO)),
        "price_rises": sum(1 for f in active if f["price_rise"]),
        "due_soon": [
            f for f in active if 0 <= (date.fromisoformat(f["next_date"]) - today).days <= 7
        ],
    }


def spending_changes(db: Session, month: date, today: date) -> dict[str, Any]:
    """One month (the first day of it) against the average of the three before."""
    first = month.replace(day=1)
    last = min(add_months(first, 1) - timedelta(days=1), today)
    base_first = add_months(first, -3)
    rows = _spending(db, base_first, last)
    names = full_names(list(db.scalars(select(Account))))
    by_cat_now: dict[int, Decimal] = defaultdict(lambda: ZERO)
    by_cat_base: dict[int, Decimal] = defaultdict(lambda: ZERO)
    by_payee_now: dict[str, Decimal] = defaultdict(lambda: ZERO)
    by_payee_base: dict[str, Decimal] = defaultdict(lambda: ZERO)
    seen_before: set[str] = set()
    payee_amounts: dict[str, list[Decimal]] = defaultdict(list)
    for d, _pid, pname, cat, amount, _ in rows:
        key = pname or "(no payee)"
        if d >= first:
            by_cat_now[cat] += amount
            by_payee_now[key] += amount
        else:
            by_cat_base[cat] += amount
            by_payee_base[key] += amount
            seen_before.add(key)
    # what each payee usually costs, over a longer history, for spotting unusual ones
    for _d, _pid, pname, _cat, amount, _ in _spending(db, add_months(first, -12), first):
        payee_amounts[pname or "(no payee)"].append(amount)
    ever_before = set(payee_amounts)

    def changes(now: dict, base: dict, label) -> list[dict[str, Any]]:
        out = []
        for k in set(now) | set(base):
            n, b = now.get(k, ZERO), base.get(k, ZERO) / 3
            diff = n - b
            if abs(diff) < 20:
                continue
            out.append(
                {
                    "name": label(k),
                    "this_month": _q(n),
                    "usual": _q(b),
                    "change": _q(diff),
                    "pct": round(float(diff / b * 100), 1) if b else None,
                }
            )
        out.sort(key=lambda x: -abs(Decimal(x["change"])))
        return out

    cats = changes(by_cat_now, by_cat_base, lambda k: names.get(k, "?"))
    payees = changes(by_payee_now, by_payee_base, lambda k: k)
    unusual = []
    for d, _pid, pname, cat, amount, tid in rows:
        if d < first:
            continue
        key = pname or "(no payee)"
        hist = payee_amounts.get(key, [])
        if len(hist) >= 3:
            usual = Decimal(statistics.median(hist))
            if usual and amount >= usual * 3 and amount - usual >= 100:
                unusual.append(
                    {
                        "txn_id": tid,
                        "date": d.isoformat(),
                        "payee": key,
                        "category": names.get(cat),
                        "amount": _q(amount),
                        "usual": _q(usual),
                    }
                )
    new_payees = sorted(
        (
            {"name": k, "amount": _q(v)}
            for k, v in by_payee_now.items()
            if k not in ever_before and k not in seen_before
        ),
        key=lambda x: -Decimal(x["amount"]),
    )
    total_now = sum(by_cat_now.values(), ZERO)
    total_base = sum(by_cat_base.values(), ZERO) / 3
    return {
        "month": first.isoformat()[:7],
        "partial": last < add_months(first, 1) - timedelta(days=1),
        "total": _q(total_now),
        "usual_total": _q(total_base),
        "categories": cats[:12],
        "payees": payees[:12],
        "new_payees": new_payees[:10],
        "unusual": sorted(unusual, key=lambda x: -Decimal(x["amount"]))[:10],
    }


def biggest_payee_months(db: Session, payee_id: int, months: int = 12) -> list[dict]:
    """A payee's spending per month (for a small history beside a subscription)."""
    rows = db.execute(
        select(func.date_trunc("month", Txn.txn_date), func.sum(Posting.amount))
        .join(Posting)
        .join(Account, Account.id == Posting.account_id)
        .where(Txn.payee_id == payee_id, Txn.status == "POSTED", Account.type == "EXPENSE")
        .group_by(func.date_trunc("month", Txn.txn_date))
        .order_by(func.date_trunc("month", Txn.txn_date).desc())
        .limit(months)
    ).all()
    return [{"month": m.date().isoformat()[:7], "amount": _q(a)} for m, a in reversed(rows)]
