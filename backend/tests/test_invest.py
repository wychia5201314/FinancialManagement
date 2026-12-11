from datetime import date

import pytest

from app.api import invest as invest_api
from tests.helpers import enrol, make_user


@pytest.fixture
def api(client, db, monkeypatch):
    make_user(db)
    enrol(client, db)
    monkeypatch.setattr(invest_api, "_today", lambda: date(2026, 12, 31))
    return client


def ids(api):
    return {a["full_name"]: a for a in api.get("/api/accounts").json()}


def account(api, name, subtype="SAVINGS", opening="0", currency="MYR", **extra):
    r = api.post(
        "/api/accounts",
        json={
            "name": name,
            "type": "ASSET",
            "subtype": subtype,
            "opening_balance": opening,
            "opening_date": "2026-01-02",
            "currency": currency,
            **extra,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def security(api, symbol, currency="MYR", **extra):
    r = api.post(
        "/api/securities",
        json={"symbol": symbol, "name": symbol.title(), "currency": currency, **extra},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def act(api, account_id, action, when, expect=201, **fields):
    r = api.post(
        "/api/investments/transactions",
        json={"account_id": account_id, "action": action, "trade_date": when, **fields},
    )
    assert r.status_code == expect, r.text
    return r.json()


def transfer(api, src, dst, amount, when="2026-01-03"):
    r = api.post(
        "/api/transactions",
        json={
            "date": when,
            "payee": "Top-up",
            "postings": [
                {"account_id": src, "amount": f"-{amount}"},
                {"account_id": dst, "amount": amount},
            ],
        },
    )
    assert r.status_code == 201, r.text


@pytest.fixture
def broker(api):
    bank = account(api, "Maybank", opening="50000")
    rak = account(api, "Rakuten Trade", subtype="INVESTMENT")
    transfer(api, bank, rak, "20000")
    mbb = security(api, "MAYBANK", exchange="BURSA")
    act(api, rak, "BUY", "2026-02-01", security_id=mbb, quantity="1000", price="9.00", fees="30")
    act(api, rak, "BUY", "2026-03-01", security_id=mbb, quantity="1000", price="10.00", fees="30")
    return {"bank": bank, "rak": rak, "mbb": mbb}


def holding(api, account_id, symbol, on="2026-12-31"):
    h = api.get("/api/investments/holdings", params={"account_id": account_id, "date": on}).json()
    acc = h["accounts"][0]
    return acc, next((x for x in acc["holdings"] if x["symbol"] == symbol), None)


def test_average_cost_sale_dividend_bonus_and_market_value(api, broker):
    rak, mbb = broker["rak"], broker["mbb"]
    acc, h = holding(api, rak, "MAYBANK")
    assert (h["units"], h["cost"], h["avg_cost"]) == ("2000", "19060.00", "9.5300")
    assert acc["cash"] == "940.00"  # 20,000 - 9,030 - 10,030
    sale = act(
        api, rak, "SELL", "2026-04-01", security_id=mbb, quantity="500", price="11.00", fees="20"
    )
    assert sale["txn_id"]  # the gain went to the ledger
    gains = ids(api)["Realised Gains"]
    assert gains["balance"] == "-715.00"  # 5,480 proceeds - 4,765 average cost (income)
    act(api, rak, "DIV", "2026-05-01", security_id=mbb, amount="450")
    assert ids(api)["Dividends"]["balance"] == "-450.00"
    act(api, rak, "BONUS", "2026-06-01", security_id=mbb, quantity="300")
    api.put(
        "/api/prices",
        json={"items": [{"security_id": mbb, "date": "2026-11-30", "price": "10.50"}]},
    )
    acc, h = holding(api, rak, "MAYBANK")
    assert (h["units"], h["cost"], h["value"], h["gain"]) == (
        "1800",
        "14295.00",
        "18900.00",
        "4605.00",
    )
    assert acc["cash"] == "6870.00" and acc["value"] == "25770.00"
    a = ids(api)["Rakuten Trade"]
    assert a["balance"] == "21165.00"  # book: 20,000 + 715 gain + 450 dividend
    assert a["market_value"] == "25770.00"
    s = api.get("/api/summary", params={"month": "2026-12"}).json()
    assert s["net_worth"] == "55770.00"  # 30,000 left in Maybank + 25,770 at market
    inc = api.get("/api/investments/income", params={"year": 2026}).json()["rows"][0]
    assert (inc["dividends"], inc["realised"]) == ("450.00", "715.00")


def test_fifo_and_back_dated_purchase(api, broker):
    rak, mbb = broker["rak"], broker["mbb"]
    r = api.patch(f"/api/accounts/{rak}", json={"cost_method": "FIFO"})
    assert r.status_code == 200, r.text
    act(api, rak, "SELL", "2026-04-01", security_id=mbb, quantity="500", price="11.00", fees="20")
    assert ids(api)["Realised Gains"]["balance"] == "-965.00"  # 5,480 - half of the 9,030 lot
    # Switch back: the same sale is recalculated at average cost.
    api.patch(f"/api/accounts/{rak}", json={"cost_method": "AVERAGE"})
    assert ids(api)["Realised Gains"]["balance"] == "-715.00"
    # A purchase entered late, dated before the sale, changes its average cost.
    act(api, rak, "BUY", "2026-03-15", security_id=mbb, quantity="1000", price="8.00", fees="0")
    # 27,060 / 3,000 = 9.02 average; 500 units cost 4,510; gain 970
    assert ids(api)["Realised Gains"]["balance"] == "-970.00"


def test_selling_more_than_held_is_refused(api, broker):
    r = act(
        api,
        broker["rak"],
        "SELL",
        "2026-02-15",
        expect=400,
        security_id=broker["mbb"],
        quantity="1500",
        price="9.50",
    )
    assert "only 1000 are held" in r["detail"]


def test_split_and_delete(api, broker):
    rak, mbb = broker["rak"], broker["mbb"]
    split = act(api, rak, "SPLIT", "2026-07-01", security_id=mbb, ratio="2")
    _, h = holding(api, rak, "MAYBANK")
    assert (h["units"], h["cost"], h["avg_cost"]) == ("4000", "19060.00", "4.7650")
    _, h = holding(api, rak, "MAYBANK", on="2026-06-30")
    assert h["units"] == "2000"  # holdings on an earlier day
    assert api.delete(f"/api/investments/transactions/{split['id']}").status_code == 204
    sale = act(api, rak, "SELL", "2026-08-01", security_id=mbb, quantity="2000", price="10")
    assert api.delete(f"/api/investments/transactions/{sale['id']}").status_code == 204
    assert ids(api)["Realised Gains"]["balance"] == "0.00"
    txns = api.get("/api/investments/transactions", params={"account_id": rak}).json()
    assert [t["action"] for t in txns] == ["BUY", "BUY"]


def test_investment_rules(api, broker):
    bank = broker["bank"]
    act(
        api,
        bank,
        "BUY",
        "2026-02-01",
        expect=400,
        security_id=broker["mbb"],
        quantity="1",
        price="1",
    )
    act(api, broker["rak"], "BUY", "2026-02-01", expect=400, quantity="1", price="1")
    usd = security(api, "AAPL", currency="USD", exchange="NASDAQ", lot_size=1)
    r = act(
        api,
        broker["rak"],
        "BUY",
        "2026-02-01",
        expect=400,
        security_id=usd,
        quantity="1",
        price="1",
    )
    assert "USD" in r["detail"]
    assert api.post("/api/securities", json={"symbol": "maybank", "name": "x"}).status_code == 409
    assert api.delete(f"/api/securities/{broker['mbb']}").status_code == 409


# ------------------------------------------------------------------ foreign currency


def rates(api, *items):
    r = api.put(
        "/api/fx-rates",
        json={"items": [{"currency": c, "date": d, "rate": v} for c, d, v in items]},
    )
    assert r.status_code == 200, r.text


def test_foreign_currency_account(api):
    bank = account(api, "Maybank", opening="10000")
    assert (
        api.post(
            "/api/accounts",
            json={
                "name": "Wise USD",
                "type": "ASSET",
                "subtype": "SAVINGS",
                "currency": "USD",
                "opening_balance": "1000",
                "opening_date": "2026-01-02",
            },
        ).status_code
        == 400
    )  # no rate
    rates(api, ("USD", "2026-01-01", "4.40"), ("USD", "2026-06-01", "4.50"))
    usd = account(api, "Wise USD", opening="1000", currency="USD")
    a = ids(api)["Wise USD"]
    assert (a["currency"], a["balance"], a["balance_native"]) == ("USD", "4400.00", "1000.00")
    assert a["market_value"] == "4500.00"  # today's rate
    # Ringgit into the USD account: USD 500 bought for RM 2,250.
    r = api.post(
        "/api/transactions",
        json={
            "date": "2026-06-02",
            "payee": "Wise",
            "postings": [
                {"account_id": bank, "amount": "-2250"},
                {"account_id": usd, "amount": "2250", "fx_amount": "500"},
            ],
        },
    )
    assert r.status_code == 201, r.text
    groc = ids(api)["Food : Groceries"]["id"]
    r = api.post(
        "/api/transactions",
        json={
            "date": "2026-06-05",
            "payee": "Shop",
            "postings": [
                {"account_id": usd, "amount": "-90", "fx_amount": "-20"},
                {"account_id": groc["id"] if isinstance(groc, dict) else groc, "amount": "90"},
            ],
        },
    )
    assert r.status_code == 201, r.text
    reg = api.get(f"/api/accounts/{usd}/register").json()
    assert [(x["amount"], x["balance"]) for x in reg["rows"]] == [
        ("-20.00", "1480.00"),
        ("500.00", "1500.00"),
        ("1000.00", "1000.00"),
    ]
    a = ids(api)["Wise USD"]
    assert (a["balance"], a["balance_native"], a["market_value"]) == (
        "6560.00",
        "1480.00",
        "6660.00",
    )
    nw = api.get("/api/reports/net-worth", params={"from": "2026-12-01", "to": "2026-12-31"}).json()
    row = next(x for x in nw["rows"] if x["name"] == "Wise USD")
    assert row["values"] == ["6660.00"]

    def bad(postings):
        return api.post("/api/transactions", json={"date": "2026-06-05", "postings": postings})

    assert (
        bad(
            [{"account_id": usd, "amount": "-90"}, {"account_id": groc, "amount": "90"}]
        ).status_code
        == 400
    )
    assert (
        bad(
            [
                {"account_id": usd, "amount": "-90", "fx_amount": "20"},
                {"account_id": groc, "amount": "90"},
            ]
        ).status_code
        == 400
    )
    assert (
        bad(
            [
                {"account_id": bank, "amount": "-90", "fx_amount": "-90"},
                {"account_id": groc, "amount": "90"},
            ]
        ).status_code
        == 400
    )
    lookup = api.get("/api/fx-rates/lookup", params={"currency": "USD", "date": "2026-03-01"})
    assert lookup.json()["rate"] == "4.40000000"


def test_foreign_investment_dividend_with_withholding(api):
    rates(api, ("USD", "2026-01-01", "4.50"))
    ib = account(api, "IBKR", subtype="INVESTMENT", currency="USD", opening="1000")
    aapl = security(api, "AAPL", currency="USD", exchange="NASDAQ", lot_size=1)
    act(api, ib, "BUY", "2026-02-01", security_id=aapl, quantity="4", price="200", fees="1")
    act(api, ib, "DIV", "2026-05-01", security_id=aapl, amount="10", fees="3")
    a = ids(api)
    assert a["Dividends"]["balance"] == "-45.00"
    assert a["Taxes : Withholding Tax"]["balance"] == "13.50"
    assert a["IBKR"]["balance_native"] == "1007.00"
    api.put(
        "/api/prices", json={"items": [{"security_id": aapl, "date": "2026-12-01", "price": "250"}]}
    )
    acc, h = holding(api, ib, "AAPL")
    assert (h["value"], acc["cash"], acc["value"], acc["value_myr"]) == (
        "1000.00",
        "206.00",
        "1206.00",
        "5427.00",
    )
    rates(api, ("USD", "2026-12-05", "4.20"))
    assert ids(api)["IBKR"]["market_value"] == "5065.20"  # revalued at the new rate
    other = account(api, "Maybank", opening="0")
    r = act(api, other, "DIV", "2026-05-01", expect=400, amount="1")
    assert "investment" in r["detail"]


def test_investments_require_sign_in(client):
    assert client.get("/api/securities").status_code == 401
    assert client.get("/api/investments/holdings").status_code == 401
    assert client.get("/api/fx-rates").status_code == 401
