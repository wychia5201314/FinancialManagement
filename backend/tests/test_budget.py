from datetime import date
from decimal import Decimal

import pytest

from app.api import budget as budget_api
from app.services.budget import spread
from tests.helpers import enrol, make_user


@pytest.fixture
def api(client, db, monkeypatch):
    make_user(db)
    enrol(client, db)
    monkeypatch.setattr(budget_api, "_today", lambda: date(2026, 7, 15))
    return client


def cat(api, full_name):
    return next(a["id"] for a in api.get("/api/accounts").json() if a["full_name"] == full_name)


def account(api, name="Maybank", subtype="SAVINGS", opening="0"):
    r = api.post(
        "/api/accounts",
        json={
            "name": name,
            "type": "ASSET",
            "subtype": subtype,
            "opening_balance": opening,
            "opening_date": "2025-01-01",
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def txn(api, bank, category, amount, when):
    """amount > 0 is money out of the bank into an expense; < 0 is income in."""
    r = api.post(
        "/api/transactions",
        json={
            "date": when,
            "payee": "X",
            "postings": [
                {"account_id": bank, "amount": str(-Decimal(amount))},
                {"account_id": category, "amount": str(Decimal(amount))},
            ],
        },
    )
    assert r.status_code == 201, r.text


def set_budget(api, items):
    r = api.put(
        "/api/budget/amounts",
        json={"items": [{"category_id": c, "month": m, "amount": a} for c, m, a in items]},
    )
    assert r.status_code == 200, r.text


def row(view, full_name):
    return next(r for r in view["rows"] if r["full_name"] == full_name)


def test_spread_adds_up_to_the_sen():
    parts = spread(Decimal("1000.00"))
    assert sum(parts) == Decimal("1000.00") and len(parts) == 12
    assert parts[0] == Decimal("83.34") and parts[-1] == Decimal("83.33")
    assert spread(Decimal("0.05"))[:6] == [Decimal("0.01")] * 5 + [Decimal("0.00")]


def test_budget_versus_actual_for_a_month(api):
    bank = account(api)
    groceries, dining = cat(api, "Food : Groceries"), cat(api, "Food : Dining Out")
    salary, fun = cat(api, "Salary"), cat(api, "Lifestyle : Entertainment")
    set_budget(
        api,
        [(groceries, "2026-03", "500"), (dining, "2026-03", "200"), (salary, "2026-03", "8000")],
    )
    txn(api, bank, groceries, "450", "2026-03-05")
    txn(api, bank, dining, "260.50", "2026-03-09")
    txn(api, bank, salary, "-8000", "2026-03-25")
    txn(api, bank, fun, "30", "2026-03-20")
    txn(api, bank, groceries, "999", "2026-04-01")  # next month: not counted
    v = api.get("/api/budget/month", params={"month": "2026-03"}).json()
    g = row(v, "Food : Groceries")
    assert (g["budget"], g["actual"], g["remaining"], g["pct"], g["status"]) == (
        "500.00",
        "450.00",
        "50.00",
        90.0,
        "near",
    )
    assert row(v, "Food : Dining Out")["status"] == "over"
    food = row(v, "Food")  # a parent shows its children's totals
    assert (food["budget"], food["actual"], food["own_budget"]) == ("700.00", "710.50", "0.00")
    assert row(v, "Salary")["actual"] == "8000.00" and row(v, "Salary")["status"] == "ok"
    assert row(v, "Lifestyle")["status"] == "unbudgeted"
    t = v["totals"]
    assert t["expense_budget"] == "700.00" and t["expense_actual"] == "740.50"
    assert t["unbudgeted_actual"] == "30.00" and t["left_to_budget"] == "7300.00"
    # Income rows come first, and parents before their children.
    names = [r["full_name"] for r in v["rows"]]
    assert names.index("Salary") < names.index("Food") < names.index("Food : Groceries")


def test_rollover_carries_unspent_and_overspent_money(api):
    bank = account(api)
    service = cat(api, "Transport : Car Service & Repairs")
    set_budget(api, [(service, f"2026-0{m}", "100") for m in (1, 2, 3)])
    assert api.put(f"/api/budget/settings/{service}", json={"rollover": True}).status_code == 200
    txn(api, bank, service, "50", "2026-02-10")
    txn(api, bank, service, "400", "2026-03-10")

    def month(m):
        return row(
            api.get("/api/budget/month", params={"month": m}).json(),
            "Transport : Car Service & Repairs",
        )

    assert month("2026-01")["carry_in"] == "0.00"
    assert month("2026-02")["carry_in"] == "100.00"
    mar = month("2026-03")
    assert (mar["carry_in"], mar["available"], mar["remaining"], mar["status"]) == (
        "150.00",
        "250.00",
        "-150.00",
        "over",
    )
    assert month("2026-04")["carry_in"] == "-150.00"  # overspending is made up later
    # Rollover off: each month stands alone.
    api.put(f"/api/budget/settings/{service}", json={"rollover": False})
    assert month("2026-03")["carry_in"] == "0.00"


def test_year_grid_and_fill_tools(api):
    bank = account(api)
    electricity = cat(api, "Utilities : Electricity")
    for m, amt in ((1, "150"), (2, "180.40"), (7, "210")):
        txn(api, bank, electricity, amt, f"2025-{m:02d}-05")
    r = api.post(
        "/api/budget/fill",
        json={"category_id": electricity, "year": 2026, "mode": "spread", "amount": "2000"},
    )
    assert r.status_code == 200, r.text
    e = row(r.json(), "Utilities : Electricity")
    assert e["total_budget"] == "2000.00" and e["own_budget"][0] == "166.67"
    assert e["last_year_actual"] == "540.40"
    r = api.post(
        "/api/budget/fill", json={"category_id": electricity, "year": 2026, "mode": "last_year"}
    )
    e = row(r.json(), "Utilities : Electricity")
    assert e["own_budget"][:3] == ["150.00", "180.40", "0.00"] and e["total_budget"] == "540.40"
    r = api.post(
        "/api/budget/fill",
        json={"category_id": electricity, "year": 2026, "mode": "same", "amount": "200"},
    )
    v = r.json()
    assert row(v, "Utilities")["budget"] == ["200.00"] * 12  # the parent adds up children
    assert v["totals"]["expense_budget"] == ["200.00"] * 12
    assert (
        api.post(
            "/api/budget/fill", json={"category_id": electricity, "year": 2026, "mode": "same"}
        ).status_code
        == 400
    )


def test_copy_month_and_clearing(api):
    groceries, rent = cat(api, "Food : Groceries"), cat(api, "Housing : Rent")
    set_budget(
        api,
        [(groceries, "2026-05", "600"), (rent, "2026-05", "1800"), (groceries, "2026-06", "650")],
    )
    r = api.post("/api/budget/copy-month", json={"source": "2026-05", "target": "2026-06"})
    assert r.json() == {"copied": 1}  # groceries in June was already set
    v = api.get("/api/budget/month", params={"month": "2026-06"}).json()
    assert row(v, "Food : Groceries")["budget"] == "650.00"
    assert row(v, "Housing : Rent")["budget"] == "1800.00"
    api.post(
        "/api/budget/copy-month", json={"source": "2026-05", "target": "2026-06", "overwrite": True}
    )
    set_budget(api, [(rent, "2026-06", "0")])  # zero clears it
    v = api.get("/api/budget/month", params={"month": "2026-06"}).json()
    assert row(v, "Food : Groceries")["budget"] == "600.00"
    assert row(v, "Housing : Rent")["budget"] == "0.00"


def test_bad_budget_input(api):
    bank = account(api)
    r = api.put(
        "/api/budget/amounts",
        json={"items": [{"category_id": bank, "month": "2026-01", "amount": "10"}]},
    )
    assert r.status_code == 400
    r = api.put(
        "/api/budget/amounts",
        json={"items": [{"category_id": cat(api, "Salary"), "month": "2026-01", "amount": "-10"}]},
    )
    assert r.status_code == 400
    r = api.put(
        "/api/budget/amounts",
        json={"items": [{"category_id": cat(api, "Salary"), "month": "2026-13", "amount": "10"}]},
    )
    assert r.status_code == 422
    assert (
        api.put(f"/api/budget/settings/{cat(api, 'Salary')}", json={"rollover": True}).status_code
        == 400
    )
    assert api.get("/api/budget/month", params={"month": "May"}).status_code == 422


def test_fifty_thirty_twenty(api):
    bank = account(api)
    txn(api, bank, cat(api, "Salary"), "-10000", "2026-03-25")
    txn(api, bank, cat(api, "Taxes : Income Tax (PCB)"), "1000", "2026-03-25")
    txn(api, bank, cat(api, "Housing : Rent"), "3000", "2026-03-01")
    txn(api, bank, cat(api, "Food : Dining Out"), "900", "2026-03-10")  # a want, under Food
    txn(api, bank, cat(api, "Food : Groceries"), "600", "2026-03-10")  # a need
    s = api.get("/api/budget/month", params={"month": "2026-03"}).json()
    a = s["fifty_thirty_twenty"]["actual"]
    assert a["after_tax_income"] == "9000.00"
    assert (a["needs"], a["wants"], a["savings"]) == ("3600.00", "900.00", "4500.00")
    assert (a["needs_pct"], a["wants_pct"], a["savings_pct"]) == (40.0, 10.0, 50.0)
    # Move groceries to wants.
    api.put(f"/api/budget/settings/{cat(api, 'Food : Groceries')}", json={"group": "WANTS"})
    s = api.get("/api/budget/month", params={"month": "2026-03"}).json()
    assert s["fifty_thirty_twenty"]["actual"]["wants"] == "1500.00"


def test_goals(api):
    asb = account(api, "ASB", "ASB", opening="4000")
    bank = account(api, opening="20000")
    groceries = cat(api, "Food : Groceries")
    for m in range(1, 7):  # Jan-Jun 2026: RM 1,500 a month
        txn(api, bank, groceries, "1500", f"2026-{m:02d}-10")
    txn(api, bank, cat(api, "Taxes : Income Tax (PCB)"), "900", "2026-06-25")  # left out
    r = api.post(
        "/api/goals",
        json={
            "name": "Car down payment",
            "target_amount": "10000",
            "target_date": "2027-07-01",
            "account_ids": [asb],
        },
    )
    assert r.status_code == 201, r.text
    g = r.json()
    assert (g["current"], g["remaining"], g["pct"], g["months_left"], g["monthly_needed"]) == (
        "4000.00",
        "6000.00",
        40.0,
        12,
        "500.00",
    )
    r = api.post(
        "/api/goals",
        json={
            "name": "Emergency fund",
            "kind": "EMERGENCY",
            "emergency_months": 6,
            "account_ids": [bank],
        },
    )
    e = r.json()
    assert e["average_monthly_spending"] == "1500.00" and e["target_amount"] == "9000.00"
    assert e["current"] == "10100.00" and e["pct"] == 100.0  # 20,000 - 9,000 - 900
    r = api.post(
        "/api/goals", json={"name": "Holiday", "target_amount": "3000", "saved_manual": "750"}
    )
    assert r.json()["pct"] == 25.0
    assert api.post("/api/goals", json={"name": "No target"}).status_code == 400
    assert (
        api.post(
            "/api/goals", json={"name": "Bad", "target_amount": "5", "account_ids": [groceries]}
        ).status_code
        == 400
    )
    hid = r.json()["id"]
    upd = api.put(
        f"/api/goals/{hid}",
        json={
            "name": "Holiday",
            "target_amount": "3000",
            "saved_manual": "3000",
            "is_archived": True,
        },
    )
    assert upd.json()["remaining"] == "0.00" and upd.json()["is_archived"]
    assert [x["name"] for x in api.get("/api/goals").json()][-1] == "Holiday"
    assert api.delete(f"/api/goals/{hid}").status_code == 204
    assert len(api.get("/api/goals").json()) == 2


def test_dashboard(api):
    bank = account(api, opening="5000")
    groceries = cat(api, "Food : Groceries")
    set_budget(api, [(groceries, "2026-07", "500")])
    txn(api, bank, cat(api, "Salary"), "-6000", "2026-06-25")
    txn(api, bank, groceries, "480", "2026-07-03")
    d = api.get("/api/dashboard", params={"month": "2026-07"}).json()
    assert len(d["trend"]) == 12 and d["trend"][-1]["month"] == "2026-07"
    assert d["trend"][-2]["income"] == "6000.00"
    assert d["trend"][-1]["net_worth"] == "10520.00"  # 5,000 + 6,000 - 480
    assert d["trend"][0]["net_worth"] == "5000.00"  # opening balance, Jan 2025 < Aug 2025
    assert d["budget"]["watch"][0]["name"] == "Food"
    assert d["spending_by_category"][0] == {
        "category_id": cat(api, "Food"),
        "name": "Food",
        "actual": "480.00",
        "budget": "500.00",
    }
    assert d["emergency"]["liquid_assets"] == "10520.00"
    assert api.get("/api/dashboard").status_code == 200


def test_deleting_a_category_moves_its_budget(api):
    groceries, dining = cat(api, "Food : Groceries"), cat(api, "Food : Dining Out")
    set_budget(
        api, [(groceries, "2026-03", "500"), (dining, "2026-03", "200"), (dining, "2026-04", "50")]
    )
    r = api.delete(f"/api/accounts/{dining}", params={"reassign_to": groceries})
    assert r.status_code == 204, r.text
    v = api.get("/api/budget/month", params={"month": "2026-03"}).json()
    assert row(v, "Food : Groceries")["budget"] == "700.00"
    v = api.get("/api/budget/month", params={"month": "2026-04"}).json()
    assert row(v, "Food : Groceries")["budget"] == "50.00"


def test_budget_requires_sign_in(client):
    assert client.get("/api/budget/month", params={"month": "2026-01"}).status_code == 401
    assert client.get("/api/dashboard").status_code == 401
    assert client.get("/api/goals").status_code == 401
