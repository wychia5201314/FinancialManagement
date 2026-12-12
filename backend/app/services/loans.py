"""Loans: amortisation, splitting instalments into principal and interest, payoff.

Two methods, as Malaysian lenders use them:

- **Reducing balance** (home loans, personal and business loans): each month's interest
  is charged on what is still owed, either monthly rest (rate / 12) or daily rest
  (rate x days / 365, which most home loans use today). The instalment is the annuity
  that pays the loan off over the term.
- **Flat rate** (hire purchase under the Hire-Purchase Act 1967, many study loans):
  total interest = principal x rate x years, spread over the instalments by the
  Rule of 78, which is also how the early-settlement rebate is worked out.

What is owed comes from the loan account in the ledger, so the split of each new
instalment always follows the actual balance, including extra payments.
"""

import calendar
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Account, Loan, LoanRateChange, Posting, Schedule, Txn
from app.schemas.ledger import PostingIn, TxnIn
from app.services import audit
from app.services.ledger import LedgerError, create_txn, full_names

ZERO = Decimal(0)
CENT = Decimal("0.01")
LOAN_SUBTYPES = ("LOAN", "MORTGAGE", "HIRE_PURCHASE", "STUDY_LOAN", "OTHER_LIABILITY")
MAX_MONTHS = 1200


def q(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def add_months(d: date, n: int, anchor: int | None = None) -> date:
    i = d.year * 12 + d.month - 1 + n
    y, m = i // 12, i % 12 + 1
    return date(y, m, min(anchor or d.day, calendar.monthrange(y, m)[1]))


def months_between(a: date, b: date) -> int:
    """Whole instalment periods from a to b (b on or after a's day counts)."""
    n = (b.year - a.year) * 12 + b.month - a.month
    return n - 1 if b.day < min(a.day, calendar.monthrange(b.year, b.month)[1]) else n


# --------------------------------------------------------------------------- the maths


def annuity(principal: Decimal, annual_rate: Decimal, months: int) -> Decimal:
    if months <= 0:
        return q(principal)
    r = annual_rate / 100 / 12
    if r == 0:
        return q(principal / months)
    return q(principal * r / (1 - (1 + r) ** -months))


def flat_total_interest(loan: Loan) -> Decimal:
    return q(loan.principal * loan.annual_rate / 100 * loan.term_months / 12)


def flat_instalment(loan: Loan) -> Decimal:
    return q((loan.principal + flat_total_interest(loan)) / loan.term_months)


def rule78_interest(total: Decimal, n: int, k: int) -> Decimal:
    """Interest in instalment k (1-based) of n under the Rule of 78."""
    if not 1 <= k <= n:
        return ZERO
    return q(total * (n - k + 1) * 2 / (n * (n + 1)))


def rule78_rebate(total: Decimal, n: int, paid: int) -> Decimal:
    """Interest not yet earned when settling early after `paid` instalments."""
    m = max(n - paid, 0)
    return q(total * m * (m + 1) / (n * (n + 1)))


def period_interest(loan: Loan, balance: Decimal, rate: Decimal, start: date, end: date) -> Decimal:
    if loan.interest_basis == "DAILY":
        return q(balance * rate / 100 * (end - start).days / 365)
    return q(balance * rate / 100 / 12)


def terms_on(loan: Loan, on: date) -> tuple[Decimal, Decimal | None]:
    """The rate in force on a day, and the instalment the bank set with it (if any)."""
    rate, inst = loan.annual_rate, loan.instalment
    for c in loan.rate_changes:
        if c.effective <= on:
            rate, inst = c.annual_rate, c.instalment
    return rate, inst


def payment_on(loan: Loan, balance: Decimal, on: date) -> Decimal:
    """The instalment due on a day. Extra payments shorten the term rather than lower
    the instalment, as banks do; after a rate change without a stated instalment it is
    recalculated to keep the original end date."""
    rate, inst = terms_on(loan, on)
    if inst:
        return inst
    if any(c.effective <= on for c in loan.rate_changes):
        end = add_months(loan.first_payment, loan.term_months - 1)
        return annuity(balance, rate, max(months_between(on, end) + 1, 1))
    return scheduled_instalment(loan)


def scheduled_instalment(loan: Loan) -> Decimal:
    if loan.method == "FLAT":
        return loan.instalment or flat_instalment(loan)
    return loan.instalment or annuity(loan.principal, loan.annual_rate, loan.term_months)


# --------------------------------------------------------------------------- schedules


@dataclass
class Row:
    n: int
    date: date
    payment: Decimal
    interest: Decimal
    principal: Decimal
    balance: Decimal
    rate: Decimal

    def out(self) -> dict[str, Any]:
        return {
            "n": self.n,
            "date": self.date.isoformat(),
            "payment": str(q(self.payment)),
            "interest": str(q(self.interest)),
            "principal": str(q(self.principal)),
            "balance": str(q(self.balance)),
            "rate": str(self.rate),
        }


def project(
    loan: Loan,
    balance: Decimal,
    next_date: date,
    first_n: int = 1,
    extra_monthly: Decimal = ZERO,
) -> list[Row]:
    """Instalments from next_date until what is owed reaches zero."""
    rows: list[Row] = []
    anchor = loan.first_payment.day
    end = add_months(loan.first_payment, loan.term_months - 1, anchor)
    if loan.method == "FLAT":
        total = flat_total_interest(loan)
        inst = scheduled_instalment(loan)
        k = first_n
        d = next_date
        while balance > 0 and k <= loan.term_months:
            interest = rule78_interest(total, loan.term_months, k)
            principal = min(inst - interest + extra_monthly, balance)
            if k == loan.term_months:
                principal = balance
            balance -= principal
            rows.append(
                Row(k, d, principal + interest, interest, principal, balance, loan.annual_rate)
            )
            k += 1
            d = add_months(d, 1, anchor)
        return rows

    rate, inst = terms_on(loan, next_date)
    payment = payment_on(loan, balance, next_date)
    prev = add_months(next_date, -1, anchor)
    d, n = next_date, first_n
    while balance > 0 and len(rows) < MAX_MONTHS:
        new_rate, new_inst = terms_on(loan, d)
        if (new_rate, new_inst) != (rate, inst):
            rate, inst = new_rate, new_inst
            payment = payment_on(loan, balance, d)
        interest = period_interest(loan, balance, rate, prev, d)
        principal = payment - interest + extra_monthly
        if principal <= 0:
            raise LedgerError(
                "The instalment doesn't cover the interest, so the loan would never be paid off."
            )
        # The last instalment clears what is left, including rounding differences.
        if principal >= balance or (d >= end and balance - principal < payment / 20):
            principal = balance
        balance -= principal
        rows.append(Row(n, d, principal + interest, interest, principal, balance, rate))
        prev, d, n = d, add_months(d, 1, anchor), n + 1
    return rows


def original_schedule(loan: Loan) -> list[Row]:
    return project(loan, loan.principal, loan.first_payment)


# --------------------------------------------------------------------------- the ledger


def owed(db: Session, loan: Loan, before: date | None = None, *, inclusive: bool = True) -> Decimal:
    """What is owed (positive) according to the loan account in the ledger."""
    qry = (
        select(func.coalesce(func.sum(Posting.amount), 0))
        .join(Txn)
        .where(Posting.account_id == loan.account_id, Txn.status == "POSTED")
    )
    if before is not None:
        qry = qry.where(Txn.txn_date <= before if inclusive else Txn.txn_date < before)
    return -Decimal(db.scalar(qry))


def last_payment_date(db: Session, loan: Loan, before: date) -> date | None:
    return db.scalar(
        select(func.max(Txn.txn_date))
        .join(Posting)
        .where(
            Posting.account_id == loan.account_id,
            Posting.amount > 0,
            Txn.status == "POSTED",
            Txn.txn_date < before,
        )
    )


def next_unpaid(db: Session, loan: Loan) -> tuple[int, date]:
    """The number and date of the instalment after the last one paid (it may be overdue)."""
    last = last_payment_date(db, loan, date.max)
    if last is None or last < loan.first_payment:
        return 1, loan.first_payment
    k = months_between(loan.first_payment, last) + 1
    return k + 1, add_months(loan.first_payment, k, loan.first_payment.day)


def split(db: Session, loan: Loan, when: date, amount: Decimal | None = None) -> dict[str, Any]:
    """How an instalment paid on a day divides into interest and principal."""
    balance = owed(db, loan, when, inclusive=False)
    if balance <= 0:
        raise LedgerError("Nothing is owed on this loan.")
    k = max(months_between(loan.first_payment, when) + 1, 1)
    if loan.method == "FLAT":
        interest = rule78_interest(flat_total_interest(loan), loan.term_months, k)
        default = scheduled_instalment(loan)
    else:
        rate, _ = terms_on(loan, when)
        start = last_payment_date(db, loan, when) or add_months(when, -1)
        interest = period_interest(loan, balance, rate, start, when)
        default = payment_on(loan, balance, when)
    amount = q(amount if amount is not None else default)
    principal = amount - interest
    if principal < 0:
        raise LedgerError(f"RM {amount} doesn't cover this month's interest of RM {interest}.")
    if principal > balance:  # the final instalment
        principal = balance
        amount = principal + interest
    return {
        "date": when.isoformat(),
        "instalment_no": k,
        "amount": str(amount),
        "interest": str(interest),
        "principal": str(principal),
        "owed_before": str(q(balance)),
        "owed_after": str(q(balance - principal)),
    }


def record_payment(
    db: Session,
    loan: Loan,
    when: date,
    user_id: int,
    amount: Decimal | None = None,
    from_account_id: int | None = None,
) -> Txn:
    s = split(db, loan, when, amount)
    src = from_account_id or loan.payment_account_id
    if src is None:
        raise LedgerError("Choose the account the instalment is paid from.")
    account = db.get(Account, loan.account_id)
    interest, principal, total = (Decimal(s[k]) for k in ("interest", "principal", "amount"))
    postings = [
        PostingIn(account_id=src, amount=-total),
        PostingIn(account_id=loan.account_id, amount=principal, memo="Principal"),
    ]
    if interest:
        postings.append(
            PostingIn(account_id=loan.interest_category_id, amount=interest, memo="Interest")
        )
    return create_txn(
        db,
        TxnIn(
            date=when,
            payee=loan.lender or account.name,
            memo=f"Instalment {s['instalment_no']}: principal {principal:,}, interest {interest:,}",
            postings=postings,
        ),
        user_id,
    )


def interest_paid(db: Session, loan: Loan, since: date | None = None) -> Decimal:
    """Interest booked on transactions that also pay this loan."""
    paying = select(Posting.txn_id).where(Posting.account_id == loan.account_id)
    qry = (
        select(func.coalesce(func.sum(Posting.amount), 0))
        .join(Txn)
        .where(
            Posting.account_id == loan.interest_category_id,
            Posting.txn_id.in_(paying),
            Txn.status == "POSTED",
        )
    )
    if since:
        qry = qry.where(Txn.txn_date >= since)
    return Decimal(db.scalar(qry))


def history(db: Session, loan: Loan) -> list[dict[str, Any]]:
    """What is owed after each transaction in the loan account."""
    rows = db.execute(
        select(Txn.txn_date, func.sum(Posting.amount))
        .join(Posting)
        .where(Posting.account_id == loan.account_id, Txn.status == "POSTED")
        .group_by(Txn.txn_date)
        .order_by(Txn.txn_date)
    ).all()
    out, bal = [], ZERO
    for d, amt in rows:
        bal -= Decimal(amt)
        out.append({"date": d.isoformat(), "owed": str(q(bal))})
    return out


def summary(db: Session, loan: Loan, today: date, names: dict[int, str] | None = None) -> dict:
    balance = owed(db, loan, today)
    k, nd = next_unpaid(db, loan)
    try:
        rows = project(loan, balance, nd, k) if balance > 0 else []
        problem = None
    except LedgerError as e:
        rows, problem = [], str(e)
    rate, _ = terms_on(loan, today)
    out: dict[str, Any] = {
        **loan_out(loan, names),
        "owed": str(q(balance)),
        "rate_now": str(rate),
        "instalment_now": str(rows[0].payment) if rows else None,
        "next_date": rows[0].date.isoformat() if rows else None,
        "months_left": len(rows),
        "payoff_date": rows[-1].date.isoformat() if rows else None,
        "interest_left": str(sum((r.interest for r in rows), ZERO)),
        "interest_paid": str(q(interest_paid(db, loan))),
        "interest_paid_year": str(q(interest_paid(db, loan, date(today.year, 1, 1)))),
        "paid_off_pct": round(float((loan.principal - balance) / loan.principal * 100), 1)
        if balance >= 0
        else 100.0,
        "problem": problem,
    }
    if loan.method == "FLAT" and balance > 0:
        paid = k - 1
        rebate = rule78_rebate(flat_total_interest(loan), loan.term_months, paid)
        # Settling today: the remaining instalments less the unearned interest.
        remaining = sum((r.payment for r in rows), ZERO)
        out["settlement"] = {"rebate": str(rebate), "amount": str(q(remaining - rebate))}
    return out


def what_if(
    db: Session, loan: Loan, today: date, extra_monthly: Decimal, lump_sum: Decimal
) -> dict[str, Any]:
    balance = owed(db, loan, today)
    k, nd = next_unpaid(db, loan)
    base = project(loan, balance, nd, k)
    new_balance = max(balance - lump_sum, ZERO)
    alt = project(loan, new_balance, nd, k, extra_monthly) if new_balance > 0 else []
    base_i = sum((r.interest for r in base), ZERO)
    alt_i = sum((r.interest for r in alt), ZERO)
    return {
        "months_left": len(base),
        "payoff_date": base[-1].date.isoformat() if base else None,
        "interest_left": str(base_i),
        "new_months_left": len(alt),
        "new_payoff_date": alt[-1].date.isoformat() if alt else today.isoformat(),
        "new_interest_left": str(alt_i),
        "months_saved": len(base) - len(alt),
        "interest_saved": str(base_i - alt_i),
        "note": "Flat-rate loans charge the same interest whatever you pay early; the saving "
        "comes from the Rule of 78 rebate when you settle."
        if loan.method == "FLAT"
        else None,
    }


# --------------------------------------------------------------------------- CRUD


def loan_out(loan: Loan, names: dict[int, str] | None = None) -> dict[str, Any]:
    names = names or {}
    return {
        "id": loan.id,
        "account_id": loan.account_id,
        "account": names.get(loan.account_id),
        "method": loan.method,
        "interest_basis": loan.interest_basis,
        "principal": str(q(loan.principal)),
        "annual_rate": str(loan.annual_rate),
        "term_months": loan.term_months,
        "first_payment": loan.first_payment.isoformat(),
        "instalment": str(q(loan.instalment)) if loan.instalment is not None else None,
        "scheduled_instalment": str(scheduled_instalment(loan)),
        "payment_account_id": loan.payment_account_id,
        "interest_category_id": loan.interest_category_id,
        "lender": loan.lender,
        "note": loan.note,
        "rate_changes": [
            {
                "id": c.id,
                "effective": c.effective.isoformat(),
                "annual_rate": str(c.annual_rate),
                "instalment": str(q(c.instalment)) if c.instalment is not None else None,
            }
            for c in loan.rate_changes
        ],
        "schedule_id": None,
    }


def get_loan(db: Session, loan_id: int) -> Loan:
    loan = db.get(Loan, loan_id)
    if loan is None:
        raise LedgerError("Loan not found.", 404)
    return loan


def save_loan(db: Session, loan: Loan | None, data: dict[str, Any], user_id: int) -> Loan:
    acc = db.get(Account, data["account_id"])
    if acc is None or acc.type != "LIABILITY" or acc.subtype not in LOAN_SUBTYPES:
        raise LedgerError("Choose a loan, home loan, hire-purchase or study-loan account.")
    if acc.currency != "MYR":
        raise LedgerError("Loans in a foreign currency aren't supported yet.")
    cat = db.get(Account, data["interest_category_id"])
    if cat is None or cat.type != "EXPENSE":
        raise LedgerError("Choose an expense category for the interest.")
    pay = data.get("payment_account_id")
    if pay is not None:
        p = db.get(Account, pay)
        if p is None or p.type not in ("ASSET", "LIABILITY") or p.id == acc.id:
            raise LedgerError("Choose a bank or card account to pay the instalment from.")
    clash = db.scalar(
        select(Loan.id).where(Loan.account_id == acc.id, Loan.id != (loan.id if loan else -1))
    )
    if clash:
        raise LedgerError("This account already has loan details.", 409)
    if data.get("method") == "FLAT" and data.get("interest_basis") == "DAILY":
        data["interest_basis"] = "MONTHLY"
    creating = loan is None
    if loan is None:
        loan = Loan()
        db.add(loan)
    for k, v in data.items():
        setattr(loan, k, v)
    db.flush()
    try:
        original_schedule(loan)
    except LedgerError:
        raise LedgerError(
            "With this instalment the loan would never be paid off: check the rate and amount."
        ) from None
    audit.record(
        db,
        "loan.created" if creating else "loan.updated",
        user_id=user_id,
        entity="loan",
        entity_id=loan.id,
        after={"account_id": loan.account_id, "rate": str(loan.annual_rate)},
    )
    return loan


def delete_loan(db: Session, loan_id: int, user_id: int) -> None:
    loan = get_loan(db, loan_id)
    audit.record(db, "loan.deleted", user_id=user_id, entity="loan", entity_id=loan.id)
    db.delete(loan)


def add_rate_change(
    db: Session, loan: Loan, effective: date, rate: Decimal, inst: Decimal | None, user_id: int
) -> LoanRateChange:
    if loan.method == "FLAT":
        raise LedgerError("A flat-rate loan's rate is fixed for the whole term.")
    if effective <= loan.first_payment:
        raise LedgerError("To change the starting rate, edit the loan instead.")
    row = db.scalar(
        select(LoanRateChange).where(
            LoanRateChange.loan_id == loan.id, LoanRateChange.effective == effective
        )
    )
    if row is None:
        row = LoanRateChange(loan_id=loan.id, effective=effective)
        db.add(row)
    row.annual_rate, row.instalment = rate, inst
    db.flush()
    db.refresh(loan)
    audit.record(
        db,
        "loan.rate_changed",
        user_id=user_id,
        entity="loan",
        entity_id=loan.id,
        after={"effective": effective.isoformat(), "rate": str(rate)},
    )
    return row


def make_schedule(
    db: Session, loan: Loan, auto_post: bool, remind_days: int, user_id: int, today: date
) -> Schedule:
    from app.services.control import save_schedule

    if loan.payment_account_id is None:
        raise LedgerError("Set the account the instalment is paid from first.")
    existing = db.scalar(select(Schedule).where(Schedule.loan_id == loan.id))
    _, nd = next_unpaid(db, loan)
    s0 = split(db, loan, nd)
    names = full_names([db.get(Account, loan.account_id)])
    template = {
        "payee": loan.lender or names[loan.account_id],
        "memo": "Loan instalment (split worked out when recorded)",
        "reference": None,
        "tags": [],
        "postings": [
            {"account_id": loan.payment_account_id, "amount": f"-{s0['amount']}"},
            {"account_id": loan.account_id, "amount": s0["principal"], "memo": "Principal"},
            {"account_id": loan.interest_category_id, "amount": s0["interest"], "memo": "Interest"},
        ],
    }
    s = save_schedule(
        db,
        existing,
        {
            "name": f"{names[loan.account_id]} instalment",
            "template": template,
            "frequency": "MONTHLY",
            "next_date": nd,
            "end_date": None,
            "auto_post": auto_post,
            "remind_days": remind_days,
            "is_active": True,
        },
        user_id,
    )
    s.anchor_day = loan.first_payment.day
    s.loan_id = loan.id
    db.flush()
    return s
