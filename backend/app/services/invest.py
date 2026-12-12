"""Investments (securities, holdings, gains) and foreign-currency values.

Investment accounts are kept at cost: book balance = cash + cost of units held. Buying
moves cash into cost inside the account, so it needs no ledger entry. The ledger gets
only what changes your wealth on paper: realised gains or losses on sales, dividends
(less any withholding tax), interest and fees, and units moved in or out at cost.

Cost of units sold: AVERAGE (the Malaysian practice: total cost / units, so each sale
takes the average cost) or FIFO (the oldest units first, which is Quicken's default).

Every change re-runs the account's history in date order, so a back-dated purchase
correctly changes the gain on later sales.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, selectinload

from app.models import Account, FxRate, InvTxn, Posting, Security, SecurityPrice, Txn
from app.models.invest import INV_ACTIONS
from app.services import audit
from app.services.ledger import LedgerError, check_open, get_account, system_account, to_myr

ZERO = Decimal(0)
CENT = Decimal("0.01")
UNIT_EPS = Decimal("0.000001")
INVESTMENT_SUBTYPES = ("INVESTMENT", "PRS")


def _q(x: Decimal) -> Decimal:
    return x.quantize(CENT, rounding=ROUND_HALF_UP)


def _s(x: Decimal | None) -> str | None:
    return None if x is None else str(_q(x))


def _u(x: Decimal) -> str:
    """Units without trailing zeros: 1000, 152.3741."""
    n = x.quantize(Decimal("0.000001")).normalize()
    return f"{n:f}"


# --------------------------------------------------------------------------- FX rates


def fx_rate(db: Session, currency: str, on: date) -> Decimal | None:
    """Ringgit per unit on a day: the latest rate on or before it."""
    if currency == "MYR":
        return Decimal(1)
    return db.scalar(
        select(FxRate.rate)
        .where(FxRate.currency == currency, FxRate.rate_date <= on)
        .order_by(FxRate.rate_date.desc())
        .limit(1)
    )


def fx_rates(db: Session, currency: str | None = None) -> list[FxRate]:
    q = select(FxRate).order_by(FxRate.currency, FxRate.rate_date.desc())
    if currency:
        q = q.where(FxRate.currency == currency)
    return list(db.scalars(q))


def set_fx_rates(db: Session, items: list[tuple[str, date, Decimal]], user_id: int) -> int:
    for cur, d, rate in items:
        if cur == "MYR":
            raise LedgerError("Ringgit is the base currency; it needs no rate.")
        if rate <= 0:
            raise LedgerError("A rate must be above zero.")
        row = db.scalar(select(FxRate).where(FxRate.currency == cur, FxRate.rate_date == d))
        if row is None:
            db.add(FxRate(currency=cur, rate_date=d, rate=rate))
        else:
            row.rate = rate
    db.flush()
    audit.record(db, "fx.rates_set", user_id=user_id, after={"count": len(items)})
    return len(items)


def delete_fx_rate(db: Session, rate_id: int) -> None:
    row = db.get(FxRate, rate_id)
    if row is None:
        raise LedgerError("Rate not found.", 404)
    db.delete(row)


# --------------------------------------------------------------------------- securities


def get_security(db: Session, security_id: int) -> Security:
    s = db.get(Security, security_id)
    if s is None:
        raise LedgerError("Security not found.", 404)
    return s


def save_security(
    db: Session, sec: Security | None, data: dict[str, Any], user_id: int
) -> Security:
    symbol = data["symbol"].strip().upper()
    clash = db.scalar(
        select(Security.id).where(
            func.upper(Security.symbol) == symbol, Security.id != (sec.id if sec else -1)
        )
    )
    if clash:
        raise LedgerError(f"There is already a security {symbol}.", 409)
    changes_currency = sec is not None and data.get("currency") not in (None, sec.currency)
    if changes_currency and db.scalar(select(func.count()).where(InvTxn.security_id == sec.id)):
        raise LedgerError("The currency can't change once the security has transactions.")
    creating = sec is None
    if sec is None:
        sec = Security()
        db.add(sec)
    for k, v in data.items():
        setattr(sec, k, v)
    sec.symbol = symbol
    db.flush()
    audit.record(
        db,
        "security.created" if creating else "security.updated",
        user_id=user_id,
        entity="security",
        entity_id=sec.id,
        after={"symbol": sec.symbol},
    )
    return sec


def delete_security(db: Session, security_id: int, user_id: int) -> None:
    sec = get_security(db, security_id)
    if db.scalar(select(func.count()).where(InvTxn.security_id == sec.id)):
        raise LedgerError("This security has transactions, so it can't be deleted.", 409)
    audit.record(
        db,
        "security.deleted",
        user_id=user_id,
        entity="security",
        entity_id=sec.id,
        before={"symbol": sec.symbol},
    )
    db.delete(sec)


def set_prices(db: Session, items: list[tuple[int, date, Decimal]]) -> int:
    for sid, d, price in items:
        get_security(db, sid)
        if price < 0:
            raise LedgerError("A price can't be negative.")
        row = db.scalar(
            select(SecurityPrice).where(
                SecurityPrice.security_id == sid, SecurityPrice.price_date == d
            )
        )
        if row is None:
            db.add(SecurityPrice(security_id=sid, price_date=d, price=price))
        else:
            row.price = price
    db.flush()
    return len(items)


DAY_MOVE_DAYS = 5


def latest_prices(db: Session, on: date) -> dict[int, tuple[Decimal, date]]:
    """Each security's latest price on or before a day."""
    return _nth_prices(db, on, 1)


def previous_prices(db: Session, on: date) -> dict[int, tuple[Decimal, date]]:
    """Each security's price before its latest one: the day's move is latest - previous."""
    return _nth_prices(db, on, 2)


def _nth_prices(db: Session, on: date, n: int) -> dict[int, tuple[Decimal, date]]:
    ranked = (
        select(
            SecurityPrice.security_id,
            SecurityPrice.price,
            SecurityPrice.price_date,
            func.row_number()
            .over(partition_by=SecurityPrice.security_id, order_by=SecurityPrice.price_date.desc())
            .label("rn"),
        )
        .where(SecurityPrice.price_date <= on)
        .subquery()
    )
    return {
        sid: (price, d) for sid, price, d, _ in db.execute(select(ranked).where(ranked.c.rn == n))
    }


# --------------------------------------------------------------------------- the engine


@dataclass
class Position:
    units: Decimal = ZERO
    cost: Decimal = ZERO
    lots: list[list[Decimal]] = field(default_factory=list)  # [units, cost], oldest first


@dataclass
class Effect:
    """What one investment transaction does to money (account currency)."""

    cash: Decimal = ZERO  # change in the account's cash
    gain: Decimal = ZERO  # realised gain (SELL)
    cost_out: Decimal = ZERO  # cost of units removed (SELL, SHARES_OUT)
    income: Decimal = ZERO  # dividend / interest (gross)
    withholding: Decimal = ZERO
    fee: Decimal = ZERO


def run(
    txns: list[InvTxn], method: str, until: date | None = None
) -> tuple[dict[int, Position], dict[int, Effect]]:
    """Replay an account's investment transactions in date order."""
    pos: dict[int, Position] = defaultdict(Position)
    effects: dict[int, Effect] = {}
    for t in sorted(txns, key=lambda t: (t.trade_date, t.id or 0)):
        if until is not None and t.trade_date > until:
            break
        e = Effect()
        p = pos[t.security_id] if t.security_id else None
        qty = t.quantity or ZERO
        if t.action in ("BUY", "REINVEST"):
            # The amount actually paid when known (e.g. from Quicken), else units x price + fees.
            cost = _q(t.amount) if t.amount is not None else _q(qty * (t.price or ZERO) + t.fees)
            p.units += qty
            p.cost += cost
            p.lots.append([qty, cost])
            if t.action == "BUY":
                e.cash = -cost
            else:
                e.income = cost  # the dividend, paid as units
        elif t.action == "SHARES_IN":
            cost = _q(t.amount or ZERO)
            p.units += qty
            p.cost += cost
            p.lots.append([qty, cost])
        elif t.action in ("SELL", "SHARES_OUT"):
            if qty > p.units + UNIT_EPS:
                raise LedgerError(
                    f"{t.trade_date:%d/%m/%Y}: selling {_u(qty)} units but only {_u(p.units)} "
                    "are held then."
                )
            if method == "FIFO":
                left, cost_out = qty, ZERO
                while left > UNIT_EPS and p.lots:
                    lot = p.lots[0]
                    take = min(left, lot[0])
                    part = lot[1] if take >= lot[0] - UNIT_EPS else _q(lot[1] * take / lot[0])
                    cost_out += part
                    lot[0] -= take
                    lot[1] -= part
                    left -= take
                    if lot[0] <= UNIT_EPS:
                        p.lots.pop(0)
            else:
                cost_out = p.cost if qty >= p.units - UNIT_EPS else _q(p.cost * qty / p.units)
                p.lots = [[p.units - qty, p.cost - cost_out]]
            p.units -= qty
            p.cost -= cost_out
            if p.units <= UNIT_EPS:
                p.units, p.cost, p.lots = ZERO, ZERO, []
            e.cost_out = cost_out
            if t.action == "SELL":
                proceeds = (
                    _q(t.amount) if t.amount is not None else _q(qty * (t.price or ZERO) - t.fees)
                )
                e.cash = proceeds
                e.gain = proceeds - cost_out
        elif t.action == "BONUS":
            p.units += qty
            p.lots.append([qty, ZERO])
        elif t.action == "SPLIT":
            r = t.ratio or Decimal(1)
            p.units *= r
            for lot in p.lots:
                lot[0] *= r
        elif t.action in ("DIV", "INTEREST"):
            e.income = t.amount or ZERO
            e.withholding = t.fees
            e.cash = e.income - e.withholding
        elif t.action == "FEE":
            e.fee = t.amount or ZERO
            e.cash = -e.fee
        if t.id is not None:
            effects[t.id] = e
    return {k: v for k, v in pos.items() if k is not None}, effects


def _account_txns(db: Session, account_id: int) -> list[InvTxn]:
    return list(
        db.scalars(
            select(InvTxn)
            .where(InvTxn.account_id == account_id)
            .order_by(InvTxn.trade_date, InvTxn.id)
        )
    )


def _category(db: Session, cid: int | None, fallback: tuple[str, str | None]) -> int:
    if cid:
        return cid
    parent, child = fallback
    q = select(Account).where(
        Account.name == (child or parent), Account.type.in_(("INCOME", "EXPENSE"))
    )
    if child:
        p = db.scalar(select(Account.id).where(Account.name == parent, Account.parent_id.is_(None)))
        q = q.where(Account.parent_id == p)
    acc = db.scalar(q.limit(1))
    if acc is None:
        raise LedgerError(f"Choose a category (there is no {child or parent!r}).")
    return acc.id


def recompute_account(db: Session, account_id: int) -> None:
    """Re-run the account and make its ledger entries match (gains, income, fees)."""
    acc = get_account(db, account_id)
    txns = _account_txns(db, account_id)
    if not txns:
        return
    _, effects = run(txns, acc.cost_method)
    secs = {
        s.id: s
        for s in db.scalars(
            select(Security).where(Security.id.in_({t.security_id for t in txns if t.security_id}))
        )
    }
    gains = system_account(db, "REALISED_GAINS").id
    obe = system_account(db, "OPENING_BALANCE").id
    existing = {
        t.id: t
        for t in db.scalars(
            select(Txn)
            .where(Txn.id.in_({t.txn_id for t in txns if t.txn_id}))
            .options(selectinload(Txn.postings))
        )
    }
    for t in txns:
        e = effects[t.id]
        lines: list[tuple[int, Decimal]] = []  # (account, amount in account currency)
        if t.action == "SELL" and e.gain != ZERO:
            lines = [(acc.id, e.gain), (gains, -e.gain)]
        elif t.action in ("DIV", "REINVEST", "INTEREST"):
            default = ("Interest", None) if t.action == "INTEREST" else ("Dividends", None)
            cat = _category(db, t.category_id, default)
            net = e.income - e.withholding
            lines = [(acc.id, net), (cat, -e.income)]
            if e.withholding:
                lines.append((_category(db, None, ("Taxes", "Withholding Tax")), e.withholding))
        elif t.action == "FEE":
            lines = [
                (acc.id, -e.fee),
                (_category(db, t.category_id, ("Financial", "Bank Fees")), e.fee),
            ]
        elif t.action == "SHARES_IN" and t.amount:
            lines = [(acc.id, _q(t.amount)), (obe, -_q(t.amount))]
        elif t.action == "SHARES_OUT" and e.cost_out:
            lines = [(acc.id, -e.cost_out), (obe, e.cost_out)]
        lines = [(a, v) for a, v in lines if v != ZERO]
        txn = existing.get(t.txn_id) if t.txn_id else None
        if len([1 for a, _ in lines if a != acc.id]) == 0 or not lines:
            if txn is not None:
                db.delete(txn)
                t.txn_id = None
            continue
        rate = fx_rate(db, acc.currency, t.trade_date)
        if rate is None:
            raise LedgerError(
                f"There is no {acc.currency} exchange rate on or before "
                f"{t.trade_date:%d/%m/%Y}. Add one under Investments › Exchange rates."
            )
        postings = []
        for a, v in lines:
            if a == acc.id:
                myr = to_myr(v, rate)
                postings.append(
                    Posting(
                        account_id=a,
                        amount=myr,
                        fx_amount=v if acc.currency != "MYR" else None,
                        cleared="C",
                    )
                )
            else:
                postings.append(Posting(account_id=a, amount=ZERO, cleared="U"))
        # Categories are in ringgit: share the account posting's ringgit amount among them
        # in proportion, so the transaction balances to the sen.
        mine = postings[0].amount
        others = [(p, v) for p, (a, v) in zip(postings, lines, strict=True) if a != acc.id]
        total_other = sum((v for _, v in others), ZERO)
        given = ZERO
        for i, (p, v) in enumerate(others):
            if i == len(others) - 1:
                p.amount = -mine - given
            else:
                p.amount = _q(-mine * v / total_other) if total_other else ZERO
                given += p.amount
        postings = [p for p in postings if p.amount != ZERO]
        if len(postings) < 2:
            if txn is not None:
                db.delete(txn)
                t.txn_id = None
            continue
        sec = secs.get(t.security_id)
        memo = _describe(t, sec)
        if txn is None:
            txn = Txn(
                txn_date=t.trade_date, status="POSTED", memo=memo, import_batch_id=t.import_batch_id
            )
            db.add(txn)
        txn.txn_date = t.trade_date
        txn.memo = memo
        txn.postings = postings
        db.flush()
        t.txn_id = txn.id
    db.flush()


def _describe(t: InvTxn, sec: Security | None) -> str:
    sym = sec.symbol if sec else ""
    words = {
        "BUY": "Buy",
        "SELL": "Sell",
        "DIV": "Dividend",
        "REINVEST": "Dividend reinvested",
        "BONUS": "Bonus issue",
        "SPLIT": "Split",
        "SHARES_IN": "Units in",
        "SHARES_OUT": "Units out",
        "INTEREST": "Interest",
        "FEE": "Fee",
    }
    text = f"{words[t.action]} {sym}".strip()
    if t.quantity and t.action not in ("DIV", "INTEREST", "FEE"):
        text += f" {_u(t.quantity)} units"
    if t.price and t.action in ("BUY", "SELL", "REINVEST"):
        text += f" @ {_u(t.price)}"
    if t.memo:
        text += f" ({t.memo})"
    return text


# --------------------------------------------------------------------------- saving actions


REQUIRED = {
    "BUY": ("security", "quantity", "price"),
    "SELL": ("security", "quantity", "price"),
    "REINVEST": ("security", "quantity", "price"),
    "BONUS": ("security", "quantity"),
    "SPLIT": ("security", "ratio"),
    "SHARES_IN": ("security", "quantity", "amount"),
    "SHARES_OUT": ("security", "quantity"),
    "DIV": ("amount",),
    "INTEREST": ("amount",),
    "FEE": ("amount",),
}


def _check_account(db: Session, account_id: int) -> Account:
    acc = get_account(db, account_id)
    if acc.type != "ASSET" or acc.subtype not in INVESTMENT_SUBTYPES:
        raise LedgerError("Investment transactions go in an investment or PRS account.")
    if acc.is_closed:
        raise LedgerError(f"{acc.name!r} is closed.")
    return acc


def save_inv_txn(db: Session, t: InvTxn | None, data: dict[str, Any], user_id: int) -> InvTxn:
    acc = _check_account(db, data["account_id"])
    action = data["action"]
    if action not in INV_ACTIONS:
        raise LedgerError("Unknown action.")
    for f in REQUIRED[action]:
        key = "security_id" if f == "security" else f
        if data.get(key) in (None, ""):
            raise LedgerError(f"{action.title()} needs the {f.replace('_', ' ')}.")
    if data.get("security_id"):
        sec = get_security(db, data["security_id"])
        if sec.currency != acc.currency:
            raise LedgerError(
                f"{sec.symbol} is in {sec.currency} but {acc.name!r} is in {acc.currency}."
            )
    if action in ("BUY", "SELL", "REINVEST", "BONUS", "SHARES_IN", "SHARES_OUT") and (
        data.get("quantity") is None or data["quantity"] <= 0
    ):
        raise LedgerError("Units must be more than zero.")
    if action == "SPLIT" and data["ratio"] <= 0:
        raise LedgerError("The split ratio must be more than zero.")
    if action in ("DIV", "INTEREST", "FEE") and data["amount"] <= 0:
        raise LedgerError("The amount must be more than zero.")
    check_open(db, data["trade_date"], *([t.trade_date] if t else []))
    creating = t is None
    old_account = t.account_id if t else None
    if t is None:
        t = InvTxn()
        db.add(t)
    for k in (
        "account_id",
        "security_id",
        "action",
        "trade_date",
        "quantity",
        "price",
        "amount",
        "ratio",
        "category_id",
        "memo",
    ):
        setattr(t, k, data.get(k))
    t.fees = data.get("fees") or ZERO
    if action in ("DIV", "INTEREST", "FEE", "SPLIT"):
        t.quantity = None  # these carry an amount or a ratio, not units
    db.flush()
    recompute_account(db, acc.id)
    if old_account and old_account != acc.id:
        recompute_account(db, old_account)
    audit.record(
        db,
        "inv_txn.created" if creating else "inv_txn.updated",
        user_id=user_id,
        entity="inv_txn",
        entity_id=t.id,
        after={k: str(v) if isinstance(v, Decimal | date) else v for k, v in data.items()},
    )
    return t


def delete_inv_txn(db: Session, inv_id: int, user_id: int) -> None:
    t = db.get(InvTxn, inv_id)
    if t is None:
        raise LedgerError("Investment transaction not found.", 404)
    check_open(db, t.trade_date)
    account_id = t.account_id
    if t.txn_id:
        txn = db.get(Txn, t.txn_id)
        if txn is not None:
            db.delete(txn)
    audit.record(
        db,
        "inv_txn.deleted",
        user_id=user_id,
        entity="inv_txn",
        entity_id=t.id,
        before={"action": t.action, "date": t.trade_date.isoformat()},
    )
    db.delete(t)
    db.flush()
    try:
        recompute_account(db, account_id)
    except LedgerError as e:
        raise LedgerError(f"Deleting it would leave a later sale without units: {e}") from e


# --------------------------------------------------------------------------- holdings & values


def _book_native(db: Session, account_ids: list[int], on: date) -> dict[int, Decimal]:
    return dict(
        db.execute(
            select(Posting.account_id, func.sum(func.coalesce(Posting.fx_amount, Posting.amount)))
            .join(Txn, Txn.id == Posting.txn_id)
            .where(Posting.account_id.in_(account_ids), Txn.status == "POSTED", Txn.txn_date <= on)
            .group_by(Posting.account_id)
        ).all()
    )


def _book_myr(db: Session, account_ids: list[int], on: date) -> dict[int, Decimal]:
    return dict(
        db.execute(
            select(Posting.account_id, func.sum(Posting.amount))
            .join(Txn, Txn.id == Posting.txn_id)
            .where(Posting.account_id.in_(account_ids), Txn.status == "POSTED", Txn.txn_date <= on)
            .group_by(Posting.account_id)
        ).all()
    )


def holdings(db: Session, on: date, account_id: int | None = None) -> dict[str, Any]:
    """Units, cost and market value of everything held on a day, per account."""
    q = select(Account).where(Account.type == "ASSET", Account.subtype.in_(INVESTMENT_SUBTYPES))
    if account_id is not None:
        q = q.where(Account.id == account_id)
    accounts = list(db.scalars(q.order_by(Account.name)))
    prices = latest_prices(db, on)
    previous = previous_prices(db, on)
    secs = {s.id: s for s in db.scalars(select(Security))}
    ids = [a.id for a in accounts]
    native = _book_native(db, ids, on)
    by_account = defaultdict(list)
    for t in db.scalars(select(InvTxn).where(InvTxn.account_id.in_(ids))):
        by_account[t.account_id].append(t)
    out_accounts = []
    totals = defaultdict(lambda: ZERO)
    for a in accounts:
        pos, _ = run(by_account[a.id], a.cost_method, on)
        rate = fx_rate(db, a.currency, on)
        rows = []
        cost_total = ZERO
        value_total = ZERO
        move_total = ZERO
        for sid, p in pos.items():
            if p.units <= UNIT_EPS:
                continue
            s = secs[sid]
            price, pdate = prices.get(sid, (None, None))
            value = _q(p.units * price) if price is not None else p.cost
            prev, prev_date = previous.get(sid, (None, None))
            # Only a recent price makes a "day's" move: allow for weekends and holidays.
            recent = pdate is not None and (on - pdate).days <= DAY_MOVE_DAYS
            move = _q(p.units * (price - prev)) if recent and prev is not None else None
            cost_total += p.cost
            value_total += value
            move_total += move or ZERO
            rows.append(
                {
                    "security_id": sid,
                    "symbol": s.symbol,
                    "name": s.name,
                    "kind": s.kind,
                    "units": _u(p.units),
                    "avg_cost": str((p.cost / p.units).quantize(Decimal("0.0001"))),
                    "cost": _s(p.cost),
                    "price": str(price) if price is not None else None,
                    "price_date": pdate.isoformat() if pdate else None,
                    "value": _s(value),
                    "gain": _s(value - p.cost),
                    "gain_pct": round(float((value - p.cost) / p.cost * 100), 2)
                    if p.cost
                    else None,
                    "prev_price": str(prev) if prev is not None else None,
                    "prev_date": prev_date.isoformat() if prev_date else None,
                    "day_change": _s(move),
                    "day_change_pct": round(float((price - prev) / prev * 100), 2)
                    if move is not None and prev
                    else None,
                }
            )
        rows.sort(key=lambda r: -Decimal(r["value"]))
        book = native.get(a.id, ZERO)
        cash = book - cost_total
        value = cash + value_total
        myr = _q(value * rate) if rate is not None else None
        for r in rows:
            r["value_myr"] = _s(Decimal(r["value"]) * rate) if rate is not None else None
        out_accounts.append(
            {
                "account_id": a.id,
                "name": a.name,
                "currency": a.currency,
                "cost_method": a.cost_method,
                "rate": str(rate) if rate is not None and a.currency != "MYR" else None,
                "cash": _s(cash),
                "holdings": rows,
                "cost": _s(cost_total),
                "holdings_value": _s(value_total),
                "value": _s(value),
                "value_myr": _s(myr),
                "gain": _s(value_total - cost_total),
                "day_change": _s(move_total),
                "day_change_myr": _s(move_total * rate) if rate is not None else None,
            }
        )
        if myr is not None:
            totals["day_myr"] += _q(move_total * rate)
            totals["value_myr"] += myr
            totals["holdings_myr"] += _q(value_total * rate)
            totals["cost_myr"] += _q(cost_total * rate)
            totals["cash_myr"] += _q(cash * rate)
    return {
        "as_of": on.isoformat(),
        "accounts": out_accounts,
        "total_value": _s(totals["value_myr"]),
        "total_holdings": _s(totals["holdings_myr"]),
        "total_cost": _s(totals["cost_myr"]),
        "total_cash": _s(totals["cash_myr"]),
        "total_gain": _s(totals["holdings_myr"] - totals["cost_myr"]),
        "total_day_change": _s(totals["day_myr"]),
        "total_day_change_pct": round(
            float(totals["day_myr"] / (totals["holdings_myr"] - totals["day_myr"]) * 100), 2
        )
        if totals["holdings_myr"] - totals["day_myr"]
        else None,
    }


def market_values(db: Session, on: date) -> dict[int, Decimal]:
    """Ringgit value on a day of every account whose value differs from its book
    balance: foreign-currency accounts (latest rate) and investment accounts (latest
    prices). Accounts not listed are worth their book balance."""
    foreign = list(
        db.scalars(
            select(Account).where(
                Account.type.in_(("ASSET", "LIABILITY")), Account.currency != "MYR"
            )
        )
    )
    inv_ids = set(db.scalars(select(InvTxn.account_id).distinct()))
    out: dict[int, Decimal] = {}
    if inv_ids:
        h = holdings(db, on)
        for a in h["accounts"]:
            if a["account_id"] in inv_ids and a["value_myr"] is not None:
                out[a["account_id"]] = Decimal(a["value_myr"])
    rest = [a for a in foreign if a.id not in out]
    if rest:
        native = _book_native(db, [a.id for a in rest], on)
        for a in rest:
            rate = fx_rate(db, a.currency, on)
            if rate is not None and a.id in native:
                out[a.id] = _q(native[a.id] * rate)
    return out


def revaluation(db: Session, on: date) -> dict[int, Decimal]:
    """Market value less book value (ringgit), per account that needs revaluing."""
    values = market_values(db, on)
    if not values:
        return {}
    book = _book_myr(db, list(values), on)
    return {aid: v - book.get(aid, ZERO) for aid, v in values.items()}


def income_report(db: Session, year: int) -> dict[str, Any]:
    """Dividends and realised gains in a year, per security (account currency)."""
    first, last = date(year, 1, 1), date(year, 12, 31)
    secs = {s.id: s for s in db.scalars(select(Security))}
    rows: dict[tuple[int, int | None], dict[str, Any]] = {}
    for a in db.scalars(select(Account).where(Account.subtype.in_(INVESTMENT_SUBTYPES))):
        txns = _account_txns(db, a.id)
        if not txns:
            continue
        _, effects = run(txns, a.cost_method)
        for t in txns:
            if not first <= t.trade_date <= last:
                continue
            e = effects[t.id]
            key = (a.id, t.security_id)
            r = rows.setdefault(
                key,
                {
                    "account": a.name,
                    "currency": a.currency,
                    "symbol": secs[t.security_id].symbol if t.security_id else "(cash)",
                    "dividends": ZERO,
                    "withholding": ZERO,
                    "realised": ZERO,
                    "proceeds": ZERO,
                },
            )
            if t.action in ("DIV", "REINVEST", "INTEREST"):
                r["dividends"] += e.income
                r["withholding"] += e.withholding
            if t.action == "SELL":
                r["realised"] += e.gain
                r["proceeds"] += e.cash
    out = [
        {**r, **{k: _s(r[k]) for k in ("dividends", "withholding", "realised", "proceeds")}}
        for r in rows.values()
        if r["dividends"] or r["realised"] or r["proceeds"]
    ]
    out.sort(key=lambda r: (r["account"], r["symbol"]))
    return {"year": year, "rows": out}


def delete_batch_inv_txns(db: Session, batch_id: int) -> int:
    """Undo of an import: remove its investment transactions (their ledger entries are
    removed with the batch's transactions)."""
    return db.execute(delete(InvTxn).where(InvTxn.import_batch_id == batch_id)).rowcount
