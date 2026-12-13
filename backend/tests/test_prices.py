"""Automatic prices and exchange rates (the feed itself is simulated)."""

from datetime import UTC, date, datetime, time
from decimal import Decimal

import pytest

from app.services import prices
from app.services.prices import MYT, FeedError, Quote
from tests.test_invest import account, act, api, security, transfer  # noqa: F401

NOW = datetime(2026, 12, 31, 18, 30, tzinfo=MYT)


def chart(closes, currency="MYR", offset=28800, live=None, session=None):
    """A chart response like the feed's, for days at 09:00 exchange time."""
    ts = [int(datetime(*d, 1, 0, tzinfo=UTC).timestamp()) for d, _ in closes]
    meta = {"currency": currency, "gmtoffset": offset}
    if session:  # (start, end) of the current trading session
        meta["currentTradingPeriod"] = {
            "regular": {"start": int(session[0].timestamp()), "end": int(session[1].timestamp())}
        }
    if live:
        meta["regularMarketPrice"], meta["regularMarketTime"] = (
            live[1],
            int(datetime(*live[0], 9, 0, tzinfo=UTC).timestamp()),
        )
    return {
        "chart": {
            "result": [
                {
                    "meta": meta,
                    "timestamp": ts,
                    "indicators": {"quote": [{"close": [c for _, c in closes]}]},
                }
            ],
            "error": None,
        }
    }


def test_parse_chart_keeps_only_closing_prices():
    bursa = (datetime(2026, 12, 31, 9, 0, tzinfo=MYT), datetime(2026, 12, 31, 17, 0, tzinfo=MYT))
    data = chart(
        [((2026, 12, 29), 9.890000343322754), ((2026, 12, 30), None), ((2026, 12, 31), 9.91)],
        live=((2026, 12, 31), 9.95),
        session=bursa,
    )
    # during trading on 31 Dec, that day's price is only the latest trade: left out
    during = prices.parse_chart(data, datetime(2026, 12, 31, 11, 0, tzinfo=MYT))
    assert during.closes == [(date(2026, 12, 29), Decimal("9.890000"))]
    # after the close, the last trade is the closing price
    after = prices.parse_chart(data, datetime(2026, 12, 31, 18, 0, tzinfo=MYT))
    assert after.currency == "MYR"
    assert after.closes == [
        (date(2026, 12, 29), Decimal("9.890000")),
        (date(2026, 12, 31), Decimal("9.950000")),
    ]
    # without session times, the exchange's current day is left out to be safe
    unknown = prices.parse_chart(
        chart([((2026, 12, 30), 9.8), ((2026, 12, 31), 9.9)]),
        datetime(2026, 12, 31, 18, 0, tzinfo=MYT),
    )
    assert [d for d, _ in unknown.closes] == [date(2026, 12, 30)]
    pence = prices.parse_chart(chart([((2026, 12, 30), 512.0)], currency="GBp", offset=0))
    assert pence.currency == "GBP" and pence.closes[0][1] == Decimal("5.12")
    with pytest.raises(FeedError, match="No data found"):
        prices.parse_chart({"chart": {"result": None, "error": {"description": "No data found"}}})


def test_suggestions(api):  # noqa: F811
    security(api, "1155", exchange="BURSA")
    security(api, "5235SS", exchange="BURSA")
    security(api, "MAYBANK", exchange="BURSA")
    security(api, "SOMECO", exchange="BURSA")
    security(api, "AAPL", currency="USD", exchange="NASDAQ")
    security(api, "D05", currency="SGD")
    security(api, "PBGROWTH", kind="UNIT_TRUST")
    got = {s["symbol"]: s["suggested_quote_symbol"] for s in api.get("/api/securities").json()}
    assert got == {
        "1155": "1155.KL",
        "5235SS": "5235SS.KL",
        "MAYBANK": "1155.KL",
        "AAPL": "AAPL",
        "D05": "D05.SI",
        "PBGROWTH": None,
        "SOMECO": None,
    }
    r = api.post("/api/prices/use-suggestions").json()
    assert r["set"] == 5
    after = {s["symbol"]: s["quote_symbol"] for s in api.get("/api/securities").json()}
    assert after["1155"] == "1155.KL" and after["SOMECO"] is None


class FakeFeed:
    def __init__(self, data):
        self.data = data
        self.calls = []

    def __call__(self, symbol, start, end):
        self.calls.append((symbol, start, end))
        v = self.data[symbol]
        if isinstance(v, Exception):
            raise v
        return v


def test_update_saves_prices_and_rates_and_shows_day_change(api, db, monkeypatch):  # noqa: F811
    r = api.put(
        "/api/fx-rates", json={"items": [{"currency": "USD", "date": "2026-01-01", "rate": "4.5"}]}
    )
    assert r.status_code == 200, r.text
    bank = account(api, "Maybank", opening="50000")
    rak = account(api, "Rakuten Trade", subtype="INVESTMENT")
    usd = account(api, "Moomoo US", subtype="INVESTMENT", currency="USD")
    transfer(api, bank, rak, "20000")
    mbb = security(api, "1155", exchange="BURSA", quote_symbol="1155.kl")
    aapl = security(api, "AAPL", currency="USD", quote_symbol="AAPL")
    security(api, "PBGROWTH", kind="UNIT_TRUST")  # manual: never fetched
    act(api, rak, "BUY", "2026-02-01", security_id=mbb, quantity="1000", price="9.00", fees="0")
    act(api, usd, "SHARES_IN", "2026-02-01", security_id=aapl, quantity="10", amount="2000")
    feed = FakeFeed(
        {
            "1155.KL": Quote(
                "MYR",
                [(date(2026, 12, 30), Decimal("10.00")), (date(2026, 12, 31), Decimal("10.20"))],
            ),
            "AAPL": Quote(
                "USD", [(date(2026, 12, 30), Decimal("250")), (date(2026, 12, 31), Decimal("245"))]
            ),
            "USDMYR=X": Quote("MYR", [(date(2026, 12, 31), Decimal("4.40"))]),
        }
    )
    status = prices.update_all(db, NOW, feed)
    db.commit()
    assert status["result"] == "ok", status
    assert status["prices"] == 4 and status["rates"] == 1
    # first fetch goes back a year; the unit trust is not asked for
    assert {c[0] for c in feed.calls} == {"1155.KL", "AAPL", "USDMYR=X"}
    assert feed.calls[0][1] == date(2025, 12, 31)

    h = api.get("/api/investments/holdings?date=2026-12-31").json()
    rows = {r["symbol"]: r for a in h["accounts"] for r in a["holdings"]}
    assert rows["1155"]["day_change"] == "200.00"  # 1000 x 0.20
    assert rows["1155"]["day_change_pct"] == 2.0
    assert rows["AAPL"]["day_change"] == "-50.00"  # USD
    # RM 200 - USD 50 x 4.40
    assert h["total_day_change"] == "-20.00"

    # a month later the same prices are no longer a day's move
    old = api.get("/api/investments/holdings?date=2027-01-31").json()
    assert old["total_day_change"] == "0.00"
    assert all(r["day_change"] is None for a in old["accounts"] for r in a["holdings"])

    # the next run only re-fetches the last week
    feed.calls.clear()
    prices.update_all(db, NOW, feed)
    assert feed.calls[0][1] == date(2026, 12, 24)

    s = api.get("/api/prices/status").json()
    assert s["automatic"] == 2 and s["last"]["result"] == "ok"


def test_one_bad_symbol_does_not_stop_the_rest(api, db):  # noqa: F811
    security(api, "1155", quote_symbol="1155.KL")
    security(api, "9999", quote_symbol="9999.KL")
    security(api, "AAPL", quote_symbol="AAPL")  # wrongly set up as a ringgit security
    feed = FakeFeed(
        {
            "1155.KL": Quote("MYR", [(date(2026, 12, 31), Decimal("10.20"))]),
            "9999.KL": FeedError("symbol not found on the price feed"),
            "AAPL": Quote("USD", [(date(2026, 12, 31), Decimal("245"))]),
        }
    )
    status = prices.update_all(db, NOW, feed)
    assert status["result"] == "partial"
    errors = {f["symbol"]: f["error"] for f in status["failed"]}
    assert errors["9999"] == "symbol not found on the price feed"
    assert "priced in USD" in errors["AAPL"]
    assert [u["symbol"] for u in status["updated"]] == ["1155"]


def test_update_endpoint(api, monkeypatch):  # noqa: F811
    security(api, "1155", quote_symbol="1155.KL")
    monkeypatch.setattr(
        prices,
        "fetch_quote",
        FakeFeed({"1155.KL": Quote("MYR", [(date(2026, 12, 11), Decimal("10.1"))])}),
    )
    r = api.post("/api/prices/update")
    assert r.status_code == 200 and r.json()["result"] == "ok"
    sec = api.get("/api/securities").json()[0]
    assert sec["price"] == "10.100000"


def test_schedule():
    times = prices.parse_times("18:30, 07:30")
    assert times == [time(7, 30), time(18, 30)]
    assert prices.next_run(datetime(2026, 12, 12, 8, 0, tzinfo=MYT), times) == datetime(
        2026, 12, 12, 18, 30, tzinfo=MYT
    )
    assert prices.next_run(datetime(2026, 12, 12, 19, 0, tzinfo=MYT), times) == datetime(
        2026, 12, 13, 7, 30, tzinfo=MYT
    )
    # 11:00 UTC is 19:00 in Malaysia
    assert prices.next_run(datetime(2026, 12, 12, 11, 0, tzinfo=UTC), times).hour == 7
    last = {"time": "2026-12-12T07:30:05+08:00"}
    assert not prices.is_due_on_start(last, datetime(2026, 12, 12, 12, 0, tzinfo=MYT), times)
    assert prices.is_due_on_start(last, datetime(2026, 12, 12, 19, 0, tzinfo=MYT), times)
    assert prices.is_due_on_start(None, datetime(2026, 12, 12, 19, 0, tzinfo=MYT), times)
