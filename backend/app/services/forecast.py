"""Retirement and goal forecast.

Projects, year by year, what you own (EPF, investments, cash, property) and owe, from
today's balances and the pace of the last 12 months, to the end of retirement:

- Until retirement, EPF contributions and savings are added (rising with salary), and
  everything grows at its expected return. Loans follow their own schedules, and when
  one is paid off, the principal you were repaying becomes savings.
- From retirement, spending (today's amount, rising with inflation) is drawn from
  cash, then investments, then EPF.

It answers: how long the money lasts, how much is needed at retirement, the extra
monthly saving that would make it last, and how EPF compares with KWSP's benchmarks.
Every assumption is editable; the defaults are plain, published-style figures.
"""

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Account, Goal, Loan, Posting, Txn
from app.models.control import AppSetting
from app.services import budget, loans
from app.services.invest import market_values
from app.services.ledger import account_balances

KEY = "forecast"
ZERO = Decimal(0)

BUCKET = {
    "EPF": "epf",
    "INVESTMENT": "invest",
    "ASB": "invest",
    "TABUNG_HAJI": "invest",
    "PRS": "invest",
    "SSPN": "invest",
    "CHECKING": "cash",
    "SAVINGS": "cash",
    "CASH": "cash",
    "EWALLET": "cash",
    "FIXED_DEPOSIT": "cash",
    "PROPERTY": "property",
    "VEHICLE": "vehicle",
    "RECEIVABLE": "other",
    "OTHER_ASSET": "other",
}
LOAN_SUBTYPES = ("LOAN", "MORTGAGE", "HIRE_PURCHASE", "STUDY_LOAN")

DEFAULTS: dict[str, Any] = {
    "birth_year": None,
    "retire_age": 60,  # Malaysia's minimum retirement age
    "plan_to_age": 90,  # plan beyond average life expectancy, to be safe
    "inflation": 3.0,
    "salary_growth": 3.0,
    "returns": {
        "epf": 5.5,
        "invest": 6.0,
        "cash": 2.5,
        "property": 3.0,
        "vehicle": -10.0,
        "other": 0.0,
    },
    "invest_share": 50,  # % of new savings that is invested (the rest stays as cash)
    # Empty: worked out from the last 12 months.
    "epf_monthly": None,
    "savings_monthly": None,
    "retirement_spending_monthly": None,
    # KWSP retirement savings benchmarks at age 55 (editable: check kwsp.gov.my).
    "epf_benchmarks": {"Basic": 390000, "Adequate": 650000, "Enhanced": 1300000},
}


def _d(x: Any) -> Decimal:
    return Decimal(str(x))


def assumptions(db: Session) -> dict[str, Any]:
    row = db.get(AppSetting, KEY)
    saved = row.value if row else {}
    out = {**DEFAULTS, **saved}
    out["returns"] = {**DEFAULTS["returns"], **(saved.get("returns") or {})}
    out["epf_benchmarks"] = {**DEFAULTS["epf_benchmarks"], **(saved.get("epf_benchmarks") or {})}
    return out


def save_assumptions(db: Session, data: dict[str, Any]) -> dict[str, Any]:
    row = db.get(AppSetting, KEY)
    if row is None:
        db.add(AppSetting(key=KEY, value=data))
    else:
        row.value = data
    db.flush()
    return assumptions(db)


# --------------------------------------------------------------------------- the pace


def _monthly_inflow(db: Session, account_ids: list[int], first: date, last: date) -> Decimal:
    """Average monthly money moved into these accounts from other accounts (not
    dividends or other income): EPF contributions, or loan principal repaid."""
    if not account_ids:
        return ZERO
    money = select(Account.id).where(Account.type.in_(("ASSET", "LIABILITY")))
    from_money = (
        select(Posting.txn_id)
        .where(Posting.account_id.in_(money), Posting.account_id.not_in(account_ids))
        .scalar_subquery()
    )
    # Transactions with income in them (a salary split) are counted separately.
    with_income = (
        select(Posting.txn_id)
        .join(Account, Account.id == Posting.account_id)
        .where(Account.type == "INCOME")
        .scalar_subquery()
    )
    total = db.scalar(
        select(func.coalesce(func.sum(Posting.amount), 0))
        .join(Txn)
        .where(
            Posting.account_id.in_(account_ids),
            Posting.amount > 0,
            Txn.status == "POSTED",
            Txn.txn_date.between(first, last),
            Posting.txn_id.in_(from_money),
            Posting.txn_id.not_in(with_income),
        )
    )
    return (Decimal(total) / 12).quantize(Decimal("0.01"))


def _epf_salary_share(db: Session, epf_ids: list[int], first: date, last: date) -> Decimal:
    """EPF from a salary split (the contribution posted inside the salary transaction)."""
    if not epf_ids:
        return ZERO
    income = select(Account.id).where(Account.type == "INCOME")
    with_income = select(Posting.txn_id).where(Posting.account_id.in_(income)).scalar_subquery()
    dividends = (
        select(Posting.txn_id)
        .join(Account, Account.id == Posting.account_id)
        .where(Account.type == "INCOME", func.lower(Account.name).like("%divid%"))
        .scalar_subquery()
    )
    total = db.scalar(
        select(func.coalesce(func.sum(Posting.amount), 0))
        .join(Txn)
        .where(
            Posting.account_id.in_(epf_ids),
            Posting.amount > 0,
            Txn.status == "POSTED",
            Txn.txn_date.between(first, last),
            Posting.txn_id.in_(with_income),
            Posting.txn_id.not_in(dividends),
        )
    )
    return (Decimal(total) / 12).quantize(Decimal("0.01"))


def pace(db: Session, today: date) -> dict[str, Any]:
    """What the last 12 complete months show: income, spending, EPF, loan principal."""
    this_month = today.replace(day=1)
    first = budget.add_months(this_month, -12)
    last = date.fromordinal(this_month.toordinal() - 1)
    accounts = list(db.scalars(select(Account)))
    epf_ids = [a.id for a in accounts if a.subtype == "EPF"]
    loan_ids = [a.id for a in accounts if a.type == "LIABILITY" and a.subtype in LOAN_SUBTYPES]
    q = (
        select(Account.type, func.coalesce(func.sum(Posting.amount), 0))
        .join(Posting, Posting.account_id == Account.id)
        .join(Txn, Txn.id == Posting.txn_id)
        .where(Txn.status == "POSTED", Txn.txn_date.between(first, last))
        .where(Account.type.in_(("INCOME", "EXPENSE")))
        .group_by(Account.type)
    )
    totals = dict(db.execute(q).all())
    income = -Decimal(totals.get("INCOME", 0)) / 12
    expenses = Decimal(totals.get("EXPENSE", 0)) / 12
    epf = _monthly_inflow(db, epf_ids, first, last) + _epf_salary_share(db, epf_ids, first, last)
    principal = _monthly_inflow(db, loan_ids, first, last)
    saved = income - expenses
    return {
        "from": first.isoformat(),
        "to": last.isoformat(),
        "income": str(income.quantize(Decimal("0.01"))),
        "spending": str(expenses.quantize(Decimal("0.01"))),
        "epf": str(epf),
        "loan_principal": str(principal),
        "other_savings": str(max(saved - epf - principal, ZERO).quantize(Decimal("0.01"))),
    }


# --------------------------------------------------------------------------- the projection


def _start(db: Session, today: date) -> tuple[dict[str, Decimal], Decimal, list[dict]]:
    """Today's balances per bucket, other debts, and each loan's yearly balances."""
    accounts = {a.id: a for a in db.scalars(select(Account).where(~Account.is_closed))}
    balances = account_balances(db, today)
    market = market_values(db, today)
    buckets: dict[str, Decimal] = defaultdict(lambda: ZERO)
    other_debt = ZERO
    loan_accounts = {ln.account_id: ln for ln in db.scalars(select(Loan))}
    loan_paths = []
    for aid, a in accounts.items():
        value = market.get(aid, balances[aid].balance if aid in balances else ZERO)
        if a.type == "ASSET":
            buckets[BUCKET.get(a.subtype, "other")] += value
        elif a.type == "LIABILITY":
            if aid in loan_accounts:
                ln = loan_accounts[aid]
                owed = loans.owed(db, ln, today)
                path: dict[int, Decimal] = {}
                try:
                    k, nd = loans.next_unpaid(db, ln)
                    for r in loans.project(ln, owed, nd, k) if owed > 0 else []:
                        path[r.date.year] = r.balance
                except Exception:  # a loan whose instalment can't pay it off: keep it flat
                    path = {}
                loan_paths.append({"name": a.name, "owed": owed, "path": path})
            else:
                other_debt += -value
    return buckets, other_debt, loan_paths


def project(db: Session, today: date, a: dict[str, Any], extra_monthly: Decimal = ZERO) -> dict:
    if not a.get("birth_year"):
        raise ValueError("Enter your year of birth to see the forecast.")
    p = pace(db, today)
    epf_m = _d(a["epf_monthly"] if a.get("epf_monthly") is not None else p["epf"])
    save_m = _d(
        a["savings_monthly"] if a.get("savings_monthly") is not None else p["other_savings"]
    )
    save_m += extra_monthly
    spend_m = _d(
        a["retirement_spending_monthly"]
        if a.get("retirement_spending_monthly") is not None
        else p["spending"]
    )
    infl = _d(a["inflation"]) / 100
    growth = _d(a["salary_growth"]) / 100
    ret = {k: _d(v) / 100 for k, v in a["returns"].items()}
    share = _d(a["invest_share"]) / 100
    buckets, other_debt, loan_paths = _start(db, today)
    b = {k: buckets.get(k, ZERO) for k in ("epf", "invest", "cash", "property", "vehicle", "other")}
    age = today.year - int(a["birth_year"])
    retire, end = int(a["retire_age"]), int(a["plan_to_age"])
    years = []
    runs_out = None
    shortfall_total = ZERO
    freed = ZERO  # principal no longer needed once a loan is paid off
    paid_off: set[str] = set()
    for n, year in enumerate(range(today.year, today.year + max(end - age, 0) + 1)):
        y_age = age + n
        rate_up = (1 + growth) ** n
        spend = ZERO
        short = ZERO
        if y_age < retire:
            b["epf"] += epf_m * 12 * rate_up
            new = (save_m + freed) * 12 * rate_up
            b["invest"] += new * share
            b["cash"] += new * (1 - share)
        else:
            spend = spend_m * 12 * (1 + infl) ** n
            need = spend
            for k in ("cash", "invest", "epf"):
                take = min(b[k], need)
                b[k] -= take
                need -= take
            if need > 0:
                short = need
                shortfall_total += need
                if runs_out is None:
                    runs_out = y_age
        for k in b:
            b[k] = b[k] * (1 + ret.get(k, ZERO)) if b[k] > 0 else b[k]
        debt = other_debt
        for lp in loan_paths:
            if lp["path"]:
                bal = lp["path"].get(year)
                if bal is None:
                    bal = ZERO if year > max(lp["path"]) else lp["owed"]
            else:
                bal = lp["owed"]
            if bal == 0 and lp["name"] not in paid_off and lp["owed"] > 0:
                paid_off.add(lp["name"])
                freed += lp["owed"] / max(len(lp["path"]) * 12, 1)
            debt += bal
        liquid = b["epf"] + b["invest"] + b["cash"]
        years.append(
            {
                "year": year,
                "age": y_age,
                **{k: str(v.quantize(Decimal("1"))) for k, v in b.items()},
                "debts": str(debt.quantize(Decimal("1"))),
                "liquid": str(liquid.quantize(Decimal("1"))),
                "net_worth": str(
                    (liquid + b["property"] + b["vehicle"] + b["other"] - debt).quantize(
                        Decimal("1")
                    )
                ),
                "spending": str(spend.quantize(Decimal("1"))),
                "shortfall": str(short.quantize(Decimal("1"))),
                "deflator": str(((1 + infl) ** n).quantize(Decimal("0.0001"))),
            }
        )
    at_retire = next((y for y in years if y["age"] == retire), years[-1] if years else None)
    at_55 = next((y for y in years if y["age"] == 55), None)
    return {
        "pace": p,
        "used": {
            "epf_monthly": str(epf_m),
            "savings_monthly": str(save_m),
            "retirement_spending_monthly": str(spend_m),
        },
        "age": age,
        "years": years,
        "at_retirement": at_retire,
        "epf_at_55": at_55["epf"] if at_55 else None,
        "runs_out_at": runs_out,
        "shortfall": str(shortfall_total.quantize(Decimal("1"))),
        "left_at_end": years[-1]["liquid"] if years else "0",
    }


def forecast(db: Session, today: date, a: dict[str, Any] | None = None) -> dict[str, Any]:
    a = a or assumptions(db)
    out = project(db, today, a)
    out["assumptions"] = a
    # The extra monthly saving (today's ringgit) that makes the money last.
    extra = None
    if out["runs_out_at"] is not None and out["age"] < int(a["retire_age"]):
        lo, hi = ZERO, Decimal(100000)
        if project(db, today, a, hi)["runs_out_at"] is None:
            for _ in range(30):
                mid = (lo + hi) / 2
                if project(db, today, a, mid)["runs_out_at"] is None:
                    hi = mid
                else:
                    lo = mid
            extra = str(hi.quantize(Decimal("1")))
    out["extra_monthly_needed"] = extra
    bench = a["epf_benchmarks"]
    epf55 = Decimal(out["epf_at_55"]) if out["epf_at_55"] is not None else None
    if epf55 is not None:
        # Benchmarks are in today's money terms as KWSP publishes them; compare in kind.
        n55 = 55 - out["age"]
        real = epf55 / ((1 + _d(a["inflation"]) / 100) ** max(n55, 0))
        out["epf_benchmark"] = {
            "projected_today_money": str(real.quantize(Decimal("1"))),
            "levels": [
                {"name": k, "amount": str(v), "reached": real >= Decimal(str(v))}
                for k, v in bench.items()
            ],
        }
    else:
        out["epf_benchmark"] = None
    return out


# --------------------------------------------------------------------------- goals


def goals_outlook(db: Session, today: date) -> list[dict[str, Any]]:
    """Each savings goal: how fast it has grown lately, and whether that reaches it."""
    out = []
    balances = account_balances(db)
    before = account_balances(db, budget.add_months(today, -6))
    market = market_values(db, today)
    for g in db.scalars(select(Goal).where(~Goal.is_archived).order_by(Goal.id)):
        s = budget.goal_status(db, g, today, balances, market=market)
        pace_m = None
        if g.account_ids:
            then = sum((before[a].balance for a in g.account_ids if a in before), ZERO)
            now = Decimal(s["current"])
            pace_m = ((now - then) / 6).quantize(Decimal("0.01"))
        remaining = Decimal(s["remaining"])
        projected = None
        on_track = None
        if remaining <= 0:
            on_track = True
        elif pace_m is not None and pace_m > 0:
            months = int((remaining / pace_m).to_integral_value(rounding="ROUND_CEILING"))
            projected = budget.add_months(today.replace(day=1), months).isoformat()
            if g.target_date:
                on_track = projected[:7] <= g.target_date.isoformat()[:7]
        elif g.target_date:
            on_track = False
        out.append(
            {
                **s,
                "pace_monthly": str(pace_m) if pace_m is not None else None,
                "projected_date": projected,
                "on_track": on_track,
            }
        )
    return out
