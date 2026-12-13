"""Commute: SimplyGo history screenshots into trips, recorded in SGD."""

import shutil
from datetime import date
from decimal import Decimal

import pytest

from app.api import commute as commute_api
from app.services import commute
from tests import simplygo_screens
from tests.helpers import enrol, make_user
from tests.test_ledger import cat, new_account

TODAY = date(2026, 12, 12)


def test_parse_history_text():
    r = commute.parse_text(simplygo_screens.text(), TODAY)
    assert r["balance"] == "12.35"
    assert r["trips"] == [
        {
            "kind": "FARE",
            "date": "2026-12-11",
            "time": "08:15",
            "mode": "Bus 190",
            "route": "Opp Blk 123 > Orchard Stn",
            "amount": "1.28",
        },
        {
            "kind": "FARE",
            "date": "2026-12-11",
            "time": "18:30",
            "mode": "MRT",
            "route": "Orchard > Bukit Panjang",
            "amount": "1.79",
        },
        {
            "kind": "TOPUP",
            "date": "2026-12-11",
            "time": "12:02",
            "mode": None,
            "route": None,
            "amount": "20.00",
        },
        {
            "kind": "FARE",
            "date": "2026-12-10",
            "time": "07:58",
            "mode": "Bus 972",
            "route": "Bt Panjang Int > Choa Chu Kang",
            "amount": "0.99",
        },
    ]


def test_relative_dates_and_no_year():
    r = commute.parse_text(
        "Yesterday\nMRT -$1.50\nJurong East > Clementi\n28 Dec\nBus 52 $0.90", date(2027, 1, 3)
    )
    assert [(t["date"], t["amount"]) for t in r["trips"]] == [
        ("2027-01-02", "1.50"),
        ("2026-12-28", "0.90"),
    ]


@pytest.fixture
def api(client, db, monkeypatch):
    make_user(db)
    enrol(client, db)
    monkeypatch.setattr(commute_api, "_today", lambda: TODAY)
    r = client.put(
        "/api/fx-rates", json={"items": [{"currency": "SGD", "date": "2026-12-01", "rate": "3.30"}]}
    )
    assert r.status_code == 200, r.text
    bank = new_account(client, "Maybank", opening="5000", when="2026-12-01")["id"]
    r = client.post(
        "/api/accounts",
        json={
            "name": "SimplyGo card",
            "type": "ASSET",
            "subtype": "EWALLET",
            "currency": "SGD",
            "opening_balance": "0",
            "opening_date": "2026-12-01",
        },
    )
    card = r.json()["id"]
    fares = cat(client, "Transport : Public Transport")
    s = client.put(
        "/api/commute/settings",
        json={"card_account_id": card, "fare_category_id": fares, "topup_account_id": bank},
    )
    assert s.status_code == 200, s.text
    client.ids = {"bank": bank, "card": card, "fares": fares}
    return client


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="needs tesseract")
def test_screenshot_read_and_recorded_once(api):
    r = api.post("/api/commute/read", files=[("files", ("history.png", simplygo_screens.png()))])
    assert r.status_code == 200, r.text
    got = r.json()
    amounts = sorted((t["kind"], t["amount"]) for t in got["trips"])
    assert amounts == [("FARE", "0.99"), ("FARE", "1.28"), ("FARE", "1.79"), ("TOPUP", "20.00")]
    assert got["balance"] == "12.35"
    assert all(t["recorded"] is False for t in got["trips"])

    rec = api.post("/api/commute/record", json={"trips": got["trips"]})
    assert rec.status_code == 200, rec.text
    assert rec.json() == {
        "fares": 3,
        "topups": 1,
        "transactions": 3,
        "skipped": 0,
    }  # 2 days + top-up

    # the card: +20 top-up, -4.06 fares, in SGD; the ringgit at 3.30
    reg = api.get(f"/api/accounts/{api.ids['card']}/register").json()
    assert reg["account"]["balance_native"] == "15.94"
    bank = api.get(f"/api/accounts/{api.ids['bank']}/register").json()["account"]
    assert bank["balance"] == "4934.00"  # 5,000 - SGD 20 x 3.30

    # uploading the same screen again records nothing twice
    again = api.post(
        "/api/commute/read", files=[("files", ("history.png", simplygo_screens.png()))]
    ).json()
    assert all(t["recorded"] for t in again["trips"])
    assert api.post("/api/commute/record", json={"trips": again["trips"]}).json()["skipped"] == 4

    rep = api.get("/api/commute").json()
    assert rep["this_month"]["trips"] == 3 and rep["this_month"]["cost"] == "4.06"
    assert rep["this_month"]["myr"] == "13.40"  # 4.06 x 3.30
    assert {m["mode"] for m in rep["modes"]} == {"Bus", "MRT"}
    assert rep["card"]["balance"] == "15.94"


def test_record_needs_rate_and_setup(api, client):
    trips = [{"kind": "FARE", "date": "2026-11-20", "amount": "1.50"}]  # before the first rate
    r = client.post("/api/commute/record", json={"trips": trips})
    assert r.status_code == 400 and "exchange rate" in r.json()["detail"]
    bad = client.put(
        "/api/commute/settings",
        json={"card_account_id": api.ids["fares"], "fare_category_id": api.ids["fares"]},
    )
    assert bad.status_code == 400
    assert Decimal(client.get("/api/commute").json()["card"]["balance"]) == 0
