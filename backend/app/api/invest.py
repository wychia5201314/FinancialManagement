"""Investments: securities, prices, investment transactions, holdings; exchange rates."""

from datetime import date
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.db import get_db
from app.models import InvTxn, Security, User
from app.models.invest import SECURITY_KINDS
from app.schemas.ledger import CURRENCIES, Currency, MoneyIn, Rate
from app.services import invest, prices
from app.services.ledger import LedgerError

router = APIRouter(prefix="/api", tags=["investments"])

Units = Decimal
Price = Decimal


def _today() -> date:
    return date.today()


class SecurityIn(BaseModel):
    symbol: str = Field(min_length=1, max_length=32)
    name: str = Field(min_length=1, max_length=200)
    kind: Literal[SECURITY_KINDS] = "SHARE"  # type: ignore[valid-type]
    currency: Currency = "MYR"
    exchange: str | None = Field(default=None, max_length=32)
    lot_size: int = Field(default=100, ge=1, le=1_000_000)
    note: str | None = Field(default=None, max_length=1000)
    quote_symbol: str | None = Field(default=None, max_length=32, pattern=r"^[A-Za-z0-9.\-=^]*$")

    @field_validator("quote_symbol")
    @classmethod
    def _quote(cls, v: str | None) -> str | None:
        return v.strip().upper() or None if v else None


class PriceIn(BaseModel):
    security_id: int
    date: date
    price: Decimal = Field(ge=0, max_digits=19, decimal_places=6)


class PricesIn(BaseModel):
    items: list[PriceIn] = Field(min_length=1, max_length=5000)


class RateIn(BaseModel):
    currency: Literal[CURRENCIES]  # type: ignore[valid-type]
    date: date
    rate: Rate


class RatesIn(BaseModel):
    items: list[RateIn] = Field(min_length=1, max_length=5000)


class InvTxnIn(BaseModel):
    account_id: int
    action: Literal[
        "BUY",
        "SELL",
        "DIV",
        "REINVEST",
        "BONUS",
        "SPLIT",
        "SHARES_IN",
        "SHARES_OUT",
        "INTEREST",
        "FEE",
    ]
    trade_date: date
    security_id: int | None = None
    quantity: Decimal | None = Field(default=None, gt=0, max_digits=24, decimal_places=6)
    price: Decimal | None = Field(default=None, ge=0, max_digits=19, decimal_places=6)
    fees: MoneyIn = Decimal(0)
    amount: MoneyIn | None = None
    ratio: Decimal | None = Field(default=None, gt=0, max_digits=24, decimal_places=6)
    category_id: int | None = None
    memo: str | None = Field(default=None, max_length=500)

    @field_validator("memo")
    @classmethod
    def _strip(cls, v: str | None) -> str | None:
        return " ".join(v.split()) or None if v else None


def security_out(s: Security) -> dict:
    return {
        "id": s.id,
        "symbol": s.symbol,
        "name": s.name,
        "kind": s.kind,
        "currency": s.currency,
        "exchange": s.exchange,
        "lot_size": s.lot_size,
        "note": s.note,
        "quote_symbol": s.quote_symbol,
        "suggested_quote_symbol": None if s.quote_symbol else prices.suggest_quote_symbol(s),
    }


def inv_out(t: InvTxn) -> dict:
    def d(x):
        return None if x is None else str(x)

    return {
        "id": t.id,
        "account_id": t.account_id,
        "security_id": t.security_id,
        "action": t.action,
        "trade_date": t.trade_date.isoformat(),
        "quantity": invest._u(t.quantity) if t.quantity is not None else None,
        "price": d(t.price),
        "fees": str(t.fees.quantize(Decimal("0.01"))),
        "amount": d(t.amount.quantize(Decimal("0.01")) if t.amount is not None else None),
        "ratio": d(t.ratio),
        "category_id": t.category_id,
        "memo": t.memo,
        "txn_id": t.txn_id,
    }


# ----------------------------------------------------------------------- securities


@router.get("/securities")
def list_securities(db: Session = Depends(get_db), _user: User = Depends(current_user)):
    prices = invest.latest_prices(db, _today())
    out = []
    for s in db.scalars(select(Security).order_by(Security.symbol)):
        p = prices.get(s.id)
        out.append(
            {
                **security_out(s),
                "price": str(p[0]) if p else None,
                "price_date": p[1].isoformat() if p else None,
            }
        )
    return out


@router.post("/securities", status_code=201)
def create_security(
    body: SecurityIn, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    s = invest.save_security(db, None, body.model_dump(), user.id)
    db.commit()
    return security_out(s)


@router.put("/securities/{security_id}")
def update_security(
    security_id: int,
    body: SecurityIn,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    s = invest.save_security(db, invest.get_security(db, security_id), body.model_dump(), user.id)
    db.commit()
    return security_out(s)


@router.delete("/securities/{security_id}", status_code=204)
def delete_security(
    security_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    invest.delete_security(db, security_id, user.id)
    db.commit()
    return Response(status_code=204)


@router.get("/securities/{security_id}/prices")
def price_history(
    security_id: int, db: Session = Depends(get_db), _user: User = Depends(current_user)
):
    from app.models import SecurityPrice

    invest.get_security(db, security_id)
    rows = db.scalars(
        select(SecurityPrice)
        .where(SecurityPrice.security_id == security_id)
        .order_by(SecurityPrice.price_date.desc())
        .limit(500)
    )
    return [{"date": p.price_date.isoformat(), "price": str(p.price)} for p in rows]


@router.put("/prices")
def set_prices(body: PricesIn, db: Session = Depends(get_db), _user: User = Depends(current_user)):
    n = invest.set_prices(db, [(i.security_id, i.date, i.price) for i in body.items])
    db.commit()
    return {"saved": n}


# ----------------------------------------------------------------------- price feed


@router.get("/prices/status")
def price_status(db: Session = Depends(get_db), _user: User = Depends(current_user)):
    from app.config import get_settings

    times = prices.parse_times(get_settings().price_update_times)
    auto = db.scalar(
        select(func.count()).select_from(Security).where(Security.quote_symbol.is_not(None))
    )
    return {
        "schedule": [t.strftime("%H:%M") for t in times],
        "next_run": prices.next_run(prices.now_myt(), times).isoformat(timespec="minutes")
        if times
        else None,
        "automatic": auto,
        "last": prices.last_status(db),
    }


@router.post("/prices/update")
def update_prices(db: Session = Depends(get_db), _user: User = Depends(current_user)):
    status = prices.update_all(db)
    db.commit()
    return status


@router.post("/prices/use-suggestions")
def use_suggestions(db: Session = Depends(get_db), user: User = Depends(current_user)):
    """Fill in the suggested quote symbol for every security that has none."""
    done = []
    for s in db.scalars(select(Security).where(Security.quote_symbol.is_(None))):
        sym = prices.suggest_quote_symbol(s)
        if sym:
            s.quote_symbol = sym
            done.append(s.symbol)
    if done:
        from app.services import audit

        audit.record(db, "security.quote_symbols_set", user_id=user.id, after={"symbols": done})
    db.commit()
    return {"set": len(done), "symbols": done}


# ----------------------------------------------------------------------- FX rates


@router.get("/fx-rates")
def list_rates(
    currency: str | None = None, db: Session = Depends(get_db), _user: User = Depends(current_user)
):
    return [
        {"id": r.id, "currency": r.currency, "date": r.rate_date.isoformat(), "rate": str(r.rate)}
        for r in invest.fx_rates(db, currency)
    ]


@router.put("/fx-rates")
def set_rates(body: RatesIn, db: Session = Depends(get_db), user: User = Depends(current_user)):
    n = invest.set_fx_rates(db, [(i.currency, i.date, i.rate) for i in body.items], user.id)
    db.commit()
    return {"saved": n}


@router.delete("/fx-rates/{rate_id}", status_code=204)
def delete_rate(rate_id: int, db: Session = Depends(get_db), _user: User = Depends(current_user)):
    invest.delete_fx_rate(db, rate_id)
    db.commit()
    return Response(status_code=204)


@router.get("/fx-rates/lookup")
def lookup_rate(
    currency: str,
    on: date = Query(alias="date"),
    db: Session = Depends(get_db),
    _user: User = Depends(current_user),
):
    rate = invest.fx_rate(db, currency, on)
    return {"currency": currency, "date": on.isoformat(), "rate": str(rate) if rate else None}


# ----------------------------------------------------------------------- investment txns


@router.get("/investments/transactions")
def list_inv_txns(
    account_id: int, db: Session = Depends(get_db), _user: User = Depends(current_user)
):
    rows = db.scalars(
        select(InvTxn)
        .where(InvTxn.account_id == account_id)
        .order_by(InvTxn.trade_date.desc(), InvTxn.id.desc())
    )
    return [inv_out(t) for t in rows]


@router.post("/investments/transactions", status_code=201)
def create_inv_txn(
    body: InvTxnIn, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    t = invest.save_inv_txn(db, None, body.model_dump(), user.id)
    db.commit()
    return inv_out(t)


@router.put("/investments/transactions/{inv_id}")
def update_inv_txn(
    inv_id: int, body: InvTxnIn, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    t = db.get(InvTxn, inv_id)
    if t is None:
        raise LedgerError("Investment transaction not found.", 404)
    invest.save_inv_txn(db, t, body.model_dump(), user.id)
    db.commit()
    return inv_out(t)


@router.delete("/investments/transactions/{inv_id}", status_code=204)
def delete_inv_txn(inv_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    invest.delete_inv_txn(db, inv_id, user.id)
    db.commit()
    return Response(status_code=204)


@router.get("/investments/holdings")
def holdings(
    on: date | None = Query(default=None, alias="date"),
    account_id: int | None = None,
    db: Session = Depends(get_db),
    _user: User = Depends(current_user),
):
    return invest.holdings(db, on or _today(), account_id)


@router.get("/investments/income")
def income(
    year: int = Query(ge=1990, le=2100),
    db: Session = Depends(get_db),
    _user: User = Depends(current_user),
):
    return invest.income_report(db, year)
