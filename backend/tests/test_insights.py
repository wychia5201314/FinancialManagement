"""Subscriptions and spending insights."""

from datetime import date

import pytest

from app.api import insights as insights_api
from tests.helpers import enrol, make_user
from tests.test_ledger import cat, new_account
from tests.test_reports import post

TODAY = date(2026, 12, 15)


@pytest.fixture
def api(client, db, monkeypatch):
    make_user(db)
    enrol(client, db)
    monkeypatch.setattr(insights_api, "_today", lambda: TODAY)
    card = new_account(client, "Visa", "LIABILITY", "CREDIT_CARD", when="2025-01-01")["id"]
    fun, util = cat(client, "Lifestyle : Entertainment"), cat(client, "Utilities : Electricity")
    ins = cat(client, "Insurance : Life Insurance")
    groc = cat(client, "Food : Groceries")
    for m in range(1, 13):  # 2026
        price = "54.90" if m < 11 else "64.90"  # Netflix went up in November
        post(client, f"2026-{m:02d}-03", [(card, f"-{price}"), (fun, price)], "Netflix")
        bill = str(150 + (m % 4) * 25)  # electricity varies
        if m < 12:
            post(client, f"2026-{m:02d}-20", [(card, f"-{bill}"), (util, bill)], "TNB")
    for m in range(1, 9):  # a gym that stopped in August
        post(client, f"2026-{m:02d}-10", [(card, "-120"), (fun, "120")], "Celebrity Fitness")
    for y in (2024, 2025, 2026):  # a yearly premium
        if y >= 2025:
            post(client, f"{y}-03-01", [(card, "-2400"), (ins, "2400")], "Great Eastern")
    post(client, "2024-03-01", [(card, "-2400"), (ins, "2400")], "Great Eastern")
    # groceries: usual months, then a big December
    for m in range(9, 12):
        post(client, f"2026-{m:02d}-15", [(card, "-600"), (groc, "600")], "Aeon")
    post(client, "2026-12-05", [(card, "-2100"), (groc, "2100")], "Aeon")
    post(client, "2026-12-06", [(card, "-300"), (groc, "300")], "Jaya Grocer")  # new payee
    return client


def test_subscriptions(api):
    s = api.get("/api/insights/subscriptions").json()
    by = {x["payee"]: x for x in s["items"]}
    nf = by["Netflix"]
    assert nf["frequency"] == "MONTHLY" and nf["status"] == "active"
    assert nf["price_rise"] == {"from": "54.90", "to": "64.90", "pct": 18.2}
    assert nf["next_date"] == "2027-01-02"
    tnb = by["TNB"]
    assert tnb["varies"] is True and tnb["price_rise"] is None
    gym = by["Celebrity Fitness"]
    assert gym["status"] == "stopped"
    ge = by["Great Eastern"]
    assert ge["frequency"] == "YEARLY" and ge["yearly_cost"] == "2400.00"
    assert "Aeon" not in by  # not steady enough
    assert s["price_rises"] == 1
    # active only: Netflix 64.90 + TNB (median) + Great Eastern 200 a month
    assert float(s["monthly_total"]) > 64.90 + 200


def test_spending_changes(api):
    r = api.get("/api/insights/spending", params={"month": "2026-12"}).json()
    assert r["month"] == "2026-12" and r["partial"] is True
    groc = next(x for x in r["categories"] if x["name"] == "Food : Groceries")
    assert groc["this_month"] == "2400.00" and groc["usual"] == "600.00"
    assert [p["name"] for p in r["new_payees"]] == ["Jaya Grocer"]
    assert [u["payee"] for u in r["unusual"]] == ["Aeon"]  # 2,100 against a usual 600


def test_salary_deductions_and_loans_are_not_bills(api, client):
    bank = new_account(client, "Bank", when="2025-01-01")["id"]
    home = new_account(client, "Home Loan", "LIABILITY", "MORTGAGE", when="2025-01-01")["id"]
    salary, pcb = cat(client, "Salary"), cat(client, "Taxes : Income Tax (PCB)")
    interest = client.post(
        "/api/accounts", json={"name": "Loan interest", "type": "EXPENSE"}
    ).json()["id"]
    for m in range(1, 12):
        post(client, f"2026-{m:02d}-25", [(bank, "7000"), (pcb, "500"), (salary, "-7500")], "ACME")
        post(
            client,
            f"2026-{m:02d}-01",
            [(bank, "-2000"), (home, "900"), (interest, "1100")],
            "Bank Islam",
        )
    payees = {x["payee"] for x in client.get("/api/insights/subscriptions").json()["items"]}
    assert "ACME" not in payees and "Bank Islam" not in payees
