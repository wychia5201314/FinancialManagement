"""Automatic daily prices and exchange rates.

Each security with a quote symbol (``1155.KL`` for a Bursa share, ``AAPL``, ``D05.SI``)
gets its daily closing prices from a public market data feed, and each foreign currency
in use gets its daily ringgit rate (``USDMYR=X``). The server runs this on a schedule
(``PRICE_UPDATE_TIMES``, Malaysia time), and it can be run by hand from the app.

The feed is Yahoo Finance's public chart data: free, no key, and covering Bursa
Malaysia, the US, Singapore, Hong Kong and London, but unofficial, so it may change or
stop. Everything degrades to entering prices by hand, which always keeps working. Unit
trusts have no market feed and stay manual.
"""

import json
import logging
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import Decimal
from time import monotonic, sleep
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.models import Account, FxRate, Security, SecurityPrice
from app.models.control import AppSetting
from app.services import invest

log = logging.getLogger(__name__)

MYT = timezone(timedelta(hours=8), "MYT")  # Malaysia has no daylight saving
STATUS_KEY = "price_update"
LOCK_ID = 74_070_001  # Postgres advisory lock: one update at a time
FIRST_FETCH_DAYS = 365  # history fetched the first time a symbol is added
OVERLAP_DAYS = 7  # re-fetch the last week each time, to fill any gaps
CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
# Minor currency units some exchanges quote in.
MINOR_UNITS = {"GBp": "GBP", "GBX": "GBP", "ZAc": "ZAR", "ILA": "ILS"}
# Exchange suffixes by currency, for suggesting quote symbols.
SUFFIX = {"SGD": ".SI", "HKD": ".HK", "GBP": ".L", "AUD": ".AX", "JPY": ".T"}
NO_FEED_KINDS = ("UNIT_TRUST", "BOND", "OTHER")
# Bursa stock codes for well-known short names, as Quicken often holds the name rather
# than the code. Only a suggestion: the owner confirms it before it is used.
BURSA_CODES = {
    "AIRPORT": "5014",
    "AMBANK": "1015",
    "AXIATA": "6888",
    "CDB": "6947",
    "CIMB": "1023",
    "DIALOG": "7277",
    "GAMUDA": "5398",
    "GENM": "4715",
    "GENTING": "3182",
    "HARTA": "5168",
    "HLBANK": "5819",
    "HLFG": "1082",
    "IHH": "5225",
    "INARI": "0166",
    "IOICORP": "1961",
    "KLCC": "5235SS",
    "KLK": "2445",
    "MAXIS": "6012",
    "MAYBANK": "1155",
    "MISC": "3816",
    "MRDIY": "5296",
    "NESTLE": "4707",
    "PBBANK": "1295",
    "PCHEM": "5183",
    "PETDAG": "5681",
    "PETGAS": "6033",
    "PMETAL": "8869",
    "PPB": "4065",
    "QL": "7084",
    "RHBBANK": "1066",
    "SIME": "4197",
    "SUNWAY": "5211",
    "TENAGA": "5347",
    "TM": "4863",
    "TOPGLOV": "7113",
    "YTL": "4677",
    "YTLPOWR": "6742",
}


class FeedError(Exception):
    pass


@dataclass
class Quote:
    currency: str | None
    closes: list[tuple[date, Decimal]]


Fetcher = Callable[[str, date, date], Quote]


def now_myt() -> datetime:
    return datetime.now(MYT)


# ----------------------------------------------------------------------- the feed


def parse_chart(data: dict[str, Any], now: datetime | None = None) -> Quote:
    """Closing prices of finished trading days, dated in the exchange's own time zone.

    A day whose session has not closed yet is left out (its price would only be the
    latest trade), so only closing prices are ever stored."""
    chart = data.get("chart") or {}
    if chart.get("error"):
        err = chart["error"]
        raise FeedError(err.get("description") or err.get("code") or "not found")
    result = (chart.get("result") or [None])[0]
    if not result:
        raise FeedError("no data for this symbol")
    meta = result.get("meta") or {}
    offset = int(meta.get("gmtoffset") or 0)
    currency = meta.get("currency")
    divisor = Decimal(1)
    if currency in MINOR_UNITS:
        currency, divisor = MINOR_UNITS[currency], Decimal(100)

    def day(ts: int) -> date:
        return datetime.fromtimestamp(ts + offset, UTC).date()

    def price(x: float) -> Decimal:
        return (Decimal(repr(x)) / divisor).quantize(Decimal("0.000001"))

    out: dict[date, Decimal] = {}
    quotes = (result.get("indicators") or {}).get("quote") or [{}]
    for ts, close in zip(result.get("timestamp") or [], quotes[0].get("close") or [], strict=False):
        if close is not None and close > 0:
            out[day(ts)] = price(close)
    now_ts = (now or datetime.now(UTC)).timestamp()
    session = ((meta.get("currentTradingPeriod") or {}).get("regular")) or {}
    if session.get("end"):
        open_day = day(int(session["end"])) if now_ts < int(session["end"]) else None
    else:
        # No session times given: be safe and leave out the exchange's current day.
        open_day = day(int(now_ts))
    # After the close, the last trade is the official closing price.
    live, live_ts = meta.get("regularMarketPrice"), meta.get("regularMarketTime")
    if live and live_ts:
        out[day(int(live_ts))] = price(live)
    if open_day is not None:
        out.pop(open_day, None)
    if not out:
        raise FeedError("no closing prices yet")
    return Quote(currency.upper() if currency else None, sorted(out.items()))


_last_call = [0.0]


def fetch_yahoo(symbol: str, start: date, end: date) -> Quote:
    # Be polite to the feed: at most about two requests a second.
    wait = _last_call[0] + 0.5 - monotonic()
    if wait > 0:
        sleep(wait)
    _last_call[0] = monotonic()
    period1 = int(datetime.combine(start, time(), UTC).timestamp())
    period2 = int(datetime.combine(end + timedelta(days=1), time(), UTC).timestamp())
    url = (
        CHART_URL.format(symbol=quote(symbol, safe=""))
        + "?"
        + urlencode({"period1": period1, "period2": period2, "interval": "1d"})
    )
    req = Request(  # noqa: S310 - fixed https URL
        url,
        headers={"User-Agent": "Mozilla/5.0 (personal finance app)", "Accept": "application/json"},
    )
    try:
        with urlopen(req, timeout=20) as r:  # noqa: S310
            data = json.load(r)
    except HTTPError as e:
        if e.code == 404:
            raise FeedError("symbol not found on the price feed") from None
        try:
            return parse_chart(json.load(e))
        except Exception:
            raise FeedError(f"price feed answered HTTP {e.code}") from None
    except (URLError, TimeoutError) as e:
        reason = getattr(e, "reason", e)
        raise FeedError(f"could not reach the price feed ({reason})") from None
    return parse_chart(data)


fetch_quote: Fetcher = fetch_yahoo


# ----------------------------------------------------------------------- suggestions


def suggest_quote_symbol(sec: Security) -> str | None:
    """A likely feed symbol for a security, or None if there is no good guess."""
    if sec.kind in NO_FEED_KINDS:
        return None
    s = sec.symbol.strip().upper()
    if "." in s or "=" in s:
        return s
    if sec.currency == "MYR":
        # Bursa is quoted by stock code (1155 for Maybank, 5235SS for KLCC Stapled).
        if s in BURSA_CODES:
            return f"{BURSA_CODES[s]}.KL"
        return f"{s}.KL" if re.fullmatch(r"\d{4}[A-Z]{0,2}", s) else None
    if sec.currency == "USD":
        return s if re.fullmatch(r"[A-Z][A-Z0-9-]{0,9}", s) else None
    if sec.currency in SUFFIX:
        return s + SUFFIX[sec.currency]
    return None


# ----------------------------------------------------------------------- the update


def _foreign_currencies(db: Session) -> list[str]:
    acc = db.scalars(
        select(Account.currency)
        .where(Account.currency != "MYR", Account.type.in_(("ASSET", "LIABILITY")))
        .distinct()
    )
    sec = db.scalars(
        select(Security.currency)
        .where(Security.currency != "MYR", Security.quote_symbol.is_not(None))
        .distinct()
    )
    return sorted(set(acc) | set(sec))


def _start(last: date | None, today: date) -> date:
    return last - timedelta(days=OVERLAP_DAYS) if last else today - timedelta(days=FIRST_FETCH_DAYS)


def update_all(db: Session, now: datetime | None = None, fetch: Fetcher | None = None) -> dict:
    """Fetch new prices and rates. Saves a status record; the caller commits."""
    fetch = fetch or fetch_quote
    now = now or now_myt()
    today = now.astimezone(MYT).date()
    if not db.scalar(text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": LOCK_ID}):
        return {"result": "busy", "message": "An update is already running."}
    updated: list[dict] = []
    failed: list[dict] = []
    n_prices = n_rates = 0

    secs = db.scalars(
        select(Security).where(Security.quote_symbol.is_not(None)).order_by(Security.symbol)
    )
    for s in secs:
        last = db.scalar(
            select(func.max(SecurityPrice.price_date)).where(SecurityPrice.security_id == s.id)
        )
        try:
            q = fetch(s.quote_symbol, _start(last, today), today)
            if q.currency and q.currency != s.currency:
                raise FeedError(
                    f"{s.quote_symbol} is priced in {q.currency} but {s.symbol} is in {s.currency}"
                )
            rows = [(s.id, d, p) for d, p in q.closes if d <= today]
            invest.set_prices(db, rows)
            n_prices += len(rows)
            updated.append({"symbol": s.symbol, "date": rows[-1][1].isoformat() if rows else None})
        except Exception as e:  # one bad symbol must not stop the rest
            failed.append({"symbol": s.symbol, "quote_symbol": s.quote_symbol, "error": _msg(e)})

    for cur in _foreign_currencies(db):
        last = db.scalar(select(func.max(FxRate.rate_date)).where(FxRate.currency == cur))
        try:
            q = fetch(f"{cur}MYR=X", _start(last, today), today)
            for d, rate in q.closes:
                if d > today:
                    continue
                row = db.scalar(select(FxRate).where(FxRate.currency == cur, FxRate.rate_date == d))
                if row is None:
                    db.add(FxRate(currency=cur, rate_date=d, rate=rate))
                else:
                    row.rate = rate
                n_rates += 1
            db.flush()
            updated.append({"symbol": f"{cur}/MYR", "date": q.closes[-1][0].isoformat()})
        except Exception as e:
            failed.append({"symbol": f"{cur}/MYR", "quote_symbol": f"{cur}MYR=X", "error": _msg(e)})

    total = len(updated) + len(failed)
    status = {
        "time": now.isoformat(timespec="seconds"),
        "result": "nothing"
        if total == 0
        else "ok"
        if not failed
        else "partial"
        if updated
        else "failed",
        "prices": n_prices,
        "rates": n_rates,
        "updated": updated,
        "failed": failed,
    }
    _save_status(db, status)
    return status


def _msg(e: Exception) -> str:
    return str(e) if isinstance(e, FeedError) else f"{type(e).__name__}: {e}"


def _save_status(db: Session, status: dict) -> None:
    row = db.get(AppSetting, STATUS_KEY)
    if row is None:
        db.add(AppSetting(key=STATUS_KEY, value=status))
    else:
        row.value = status
    db.flush()


def last_status(db: Session) -> dict | None:
    row = db.get(AppSetting, STATUS_KEY)
    return row.value if row else None


# ----------------------------------------------------------------------- the schedule


def parse_times(spec: str) -> list[time]:
    out = []
    for part in spec.replace(";", ",").split(","):
        part = part.strip()
        if part:
            hh, mm = part.split(":")
            out.append(time(int(hh), int(mm)))
    return sorted(set(out))


def next_run(now: datetime, times: list[time]) -> datetime:
    local = now.astimezone(MYT)
    for days in range(2):
        d = local.date() + timedelta(days=days)
        for t in times:
            at = datetime.combine(d, t, MYT)
            if at > local:
                return at
    raise ValueError("no update times")


def is_due_on_start(status: dict | None, now: datetime, times: list[time]) -> bool:
    """Catch up after a restart if a scheduled run was missed."""
    if status is None or "time" not in status:
        return True
    last = datetime.fromisoformat(status["time"])
    return next_run(last, times) <= now


class PriceScheduler:
    """Runs the update in a background thread at fixed Malaysia times each day."""

    def __init__(self, times: list[time], session_factory: Callable[[], Session]):
        self.times = times
        self.session_factory = session_factory
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._loop, name="price-updates", daemon=True)

    def start(self) -> None:
        self.thread.start()

    def shutdown(self) -> None:
        self.stop.set()

    def _run(self) -> None:
        try:
            with self.session_factory() as db:
                status = update_all(db)
                db.commit()
                log.info("price update: %s", status.get("result"))
        except Exception:
            log.exception("price update failed")

    def _loop(self) -> None:
        if self.stop.wait(30):  # let the app finish starting
            return
        try:
            with self.session_factory() as db:
                due = is_due_on_start(last_status(db), now_myt(), self.times)
        except Exception:
            log.exception("price update: could not read status")
            due = False
        if due:
            self._run()
        while not self.stop.is_set():
            wait = (next_run(now_myt(), self.times) - now_myt()).total_seconds()
            if self.stop.wait(max(wait, 1)):
                return
            self._run()
