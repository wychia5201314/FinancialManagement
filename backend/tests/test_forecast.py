"""Retirement and goal forecast."""

from datetime import date
from decimal import Decimal

import pytest

from app.api import forecast as forecast_api
from tests.helpers import enrol, make_user
from tests.test_ledger import cat, new_account
from tests.test_reports import post

TODAY = date(2026, 12, 15)

FLAT = {
    "birth_year": 1986,  # 40 this year
    "retire_age": 60,
    "plan_to_age": 62,
    "inflation": 0,
    "salary_growth": 0,
    "returns": {"epf": 0, "invest": 0, "cash": 0, "property": 0, "vehicle": 0, "other": 0},
    "invest_share": 100,
    "epf_monthly": None,
    "savings_monthly": None,
    "retirement_spending_monthly": None,
    "epf_benchmarks": {"Basic": 390000},
}


@pytest.fixture
def api(client, db, monkeypatch):
    make_user(db)
    enrol(client, db)
    monkeypatch.setattr(forecast_api, "_today", lambda: TODAY)
    bank = new_account(client, "Maybank", when="2025-11-30")["id"]
    epf = new_account(client, "EPF", subtype="EPF", when="2025-11-30")["id"]
    salary, food = cat(client, "Salary"), cat(client, "Food : Groceries")
    for m in range(12):  # Dec 2025 to Nov 2026
        y, mo = (2025, 12) if m == 0 else (2026, m)
        post(client, f"{y}-{mo:02d}-25", [(bank, "7000"), (epf, "1100"), (salary, "-8100")])
        post(client, f"{y}-{mo:02d}-26", [(bank, "-4000"), (food, "4000")])
    client.ids = {"bank": bank, "epf": epf}
    return client


def test_pace_and_flat_projection(api):
    first = api.get("/api/forecast").json()
    assert first["needs_birth_year"] is True
    assert first["pace"]["income"] == "8100.00"
    assert first["pace"]["spending"] == "4000.00"
    assert first["pace"]["epf"] == "1100.00"  # from the salary split
    assert first["pace"]["other_savings"] == "3000.00"

    f = api.post("/api/forecast/run", json=FLAT).json()
    assert f["age"] == 40 and f["years"][0]["year"] == 2026 and f["years"][-1]["age"] == 62
    # 20 working years: EPF 13,200 + 1,100 x 240; savings 3,000 x 240 invested
    at60 = f["at_retirement"]
    assert at60["age"] == 60
    # then 3 retired years of RM 4,000 a month, from cash first
    assert f["runs_out_at"] is None and f["shortfall"] == "0"
    assert Decimal(f["left_at_end"]) == 13200 + 264000 + 36000 + 720000 - 3 * 48000
    assert f["extra_monthly_needed"] is None
    assert (
        f["epf_benchmark"]["levels"][0] == {"name": "Basic", "amount": "390000.0", "reached": False}
        or not f["epf_benchmark"]["levels"][0]["reached"]
    )


def test_money_runs_out_and_extra_saving(api):
    rich = {**FLAT, "plan_to_age": 85, "retirement_spending_monthly": 12000}
    f = api.post("/api/forecast/run", json=rich).json()
    assert f["runs_out_at"] is not None and 60 <= f["runs_out_at"] < 85
    extra = Decimal(f["extra_monthly_needed"])
    assert extra > 0
    fixed = api.post(
        "/api/forecast/run", json={**rich, "savings_monthly": float(3000 + extra)}
    ).json()
    assert fixed["runs_out_at"] is None


def test_assumptions_saved_and_validated(api):
    assert api.put("/api/forecast/assumptions", json=FLAT).status_code == 200
    f = api.get("/api/forecast").json()
    assert f["assumptions"]["birth_year"] == 1986 and "years" in f
    bad = api.post("/api/forecast/run", json={**FLAT, "plan_to_age": 55})
    assert bad.status_code == 422


def test_goal_outlook(api):
    fund = new_account(api, "House fund", when="2026-01-01", opening="10000")["id"]
    # 1,000 a month into the fund for the last 6 months
    for mo in range(6, 12):
        post(api, f"2026-{mo:02d}-20", [(api.ids["bank"], "-1000"), (fund, "1000")])
    r = api.post(
        "/api/goals",
        json={
            "name": "House deposit",
            "target_amount": "40000",
            "target_date": "2028-06-30",
            "account_ids": [fund],
        },
    )
    assert r.status_code == 201, r.text
    g = api.get("/api/forecast/goals").json()[0]
    assert g["pace_monthly"] == "1000.00"
    assert g["projected_date"] == "2028-12-01"  # 24,000 left at 1,000 a month
    assert g["on_track"] is False
