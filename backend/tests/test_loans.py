"""Loans: amortisation, instalment splits, rate changes, hire purchase, schedules."""

from datetime import date
from decimal import Decimal

import pytest

from app.api import loans as loans_api
from app.services import loans
from tests.helpers import enrol, make_user
from tests.test_ledger import new_account


@pytest.fixture
def api(client, db, monkeypatch):
    make_user(db)
    enrol(client, db)
    monkeypatch.setattr(loans_api, "_today", lambda: date(2026, 3, 10))
    return client


def interest_cat(api):
    r = api.post("/api/accounts", json={"name": "Loan Interest", "type": "EXPENSE"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


@pytest.fixture
def home(api):
    bank = new_account(api, "Maybank", opening="100000")["id"]
    acc = new_account(api, "Home Loan", "LIABILITY", "MORTGAGE", opening="-500000")["id"]
    r = api.post(
        "/api/loans",
        json={
            "account_id": acc,
            "principal": "500000",
            "annual_rate": "4.0",
            "term_months": 420,
            "first_payment": "2026-02-01",
            "payment_account_id": bank,
            "interest_category_id": interest_cat(api),
            "lender": "Maybank Islamic",
        },
    )
    assert r.status_code == 201, r.text
    return {"bank": bank, "acc": acc, "loan": r.json()["id"]}


def test_annuity_matches_the_formula():
    p, r, n = 500000, 0.04 / 12, 420
    expected = round(p * r / (1 - (1 + r) ** -n), 2)
    assert loans.annuity(Decimal(500000), Decimal("4.0"), 420) == Decimal(str(expected))
    assert expected == pytest.approx(2213.87, abs=0.01)
    assert loans.annuity(Decimal(1200), Decimal(0), 12) == Decimal("100.00")


def test_rule_of_78():
    total = Decimal(18000)  # RM 80,000 at 2.5% flat for 9 years
    first = loans.rule78_interest(total, 108, 1)
    assert first == Decimal("330.28")  # 18,000 x 108 / 5,886
    assert sum(loans.rule78_interest(total, 108, k) for k in range(1, 109)) == pytest.approx(
        18000, abs=1
    )
    assert loans.rule78_rebate(total, 108, 0) == total
    assert loans.rule78_rebate(total, 108, 108) == 0


def test_home_loan_schedule_split_and_payment(api, home):
    d = api.get(f"/api/loans/{home['loan']}").json()
    assert d["scheduled_instalment"] == "2213.87"
    assert len(d["original"]) == 420
    assert d["original"][0]["interest"] == "1666.67"  # 500,000 x 4% / 12
    assert d["original"][-1]["balance"] == "0.00"

    s = api.get(f"/api/loans/{home['loan']}/split?date=2026-02-01").json()
    assert s["interest"] == "1666.67" and s["principal"] == "547.20"
    r = api.post(f"/api/loans/{home['loan']}/payments", json={"date": "2026-02-01"})
    assert r.status_code == 201, r.text
    t = api.get(f"/api/transactions/{r.json()['txn_id']}").json()
    amounts = sorted(Decimal(p["amount"]) for p in t["postings"])
    assert amounts == [Decimal("-2213.87"), Decimal("547.20"), Decimal("1666.67")]

    # next month: interest on the lower balance
    s2 = api.get(f"/api/loans/{home['loan']}/split?date=2026-03-01").json()
    assert s2["owed_before"] == "499452.80"
    assert s2["interest"] == "1664.84"

    summ = next(x for x in api.get("/api/loans").json() if x["id"] == home["loan"])
    assert summ["owed"] == "499452.80"
    assert summ["interest_paid"] == "1666.67"
    assert summ["months_left"] == 419
    assert summ["next_date"] == "2026-03-01"  # today is 10 Mar; March not yet recorded (overdue)


def test_extra_payment_what_if(api, home):
    w = api.get(f"/api/loans/{home['loan']}/what-if?extra_monthly=500").json()
    assert w["months_saved"] > 90
    assert Decimal(w["interest_saved"]) > 100000
    lump = api.get(f"/api/loans/{home['loan']}/what-if?lump_sum=50000").json()
    assert lump["months_saved"] > 50


def test_rate_change_and_daily_rest(api, home):
    r = api.post(
        f"/api/loans/{home['loan']}/rates", json={"effective": "2026-06-01", "annual_rate": "3.75"}
    )
    assert r.status_code == 201, r.text
    d = api.get(f"/api/loans/{home['loan']}").json()
    row = next(x for x in d["original"] if x["date"] == "2026-06-01")
    assert row["rate"] == "3.7500"
    # recalculated to keep the original end date: a lower instalment
    assert Decimal(row["payment"]) < Decimal("2213.87")
    assert d["original"][-1]["date"] == "2061-01-01"


def test_daily_rest_interest(db):
    ln = loans.Loan(
        method="REDUCING",
        interest_basis="DAILY",
        principal=Decimal(100000),
        annual_rate=Decimal("3.65"),
        term_months=120,
        first_payment=date(2026, 2, 1),
    )
    # 31 days in January: 100,000 x 3.65% x 31 / 365
    assert loans.period_interest(
        ln, Decimal(100000), Decimal("3.65"), date(2026, 1, 1), date(2026, 2, 1)
    ) == Decimal("310.00")


def test_hire_purchase(api):
    bank = new_account(api, "CIMB", opening="20000")["id"]
    acc = new_account(api, "Myvi HP", "LIABILITY", "HIRE_PURCHASE", opening="-80000")["id"]
    r = api.post(
        "/api/loans",
        json={
            "account_id": acc,
            "method": "FLAT",
            "principal": "80000",
            "annual_rate": "2.5",
            "term_months": 108,
            "first_payment": "2026-02-15",
            "payment_account_id": bank,
            "interest_category_id": interest_cat(api),
        },
    )
    assert r.status_code == 201, r.text
    lid = r.json()["id"]
    assert r.json()["scheduled_instalment"] == "907.41"
    s = api.get(f"/api/loans/{lid}/split?date=2026-02-15").json()
    assert s["interest"] == "330.28" and s["principal"] == "577.13"
    api.post(f"/api/loans/{lid}/payments", json={"date": "2026-02-15"})
    summ = next(x for x in api.get("/api/loans").json() if x["id"] == lid)
    assert summ["months_left"] == 107
    assert Decimal(summ["settlement"]["rebate"]) < Decimal(18000)
    # a flat-rate loan's rate can't change
    bad = api.post(f"/api/loans/{lid}/rates", json={"effective": "2026-06-01", "annual_rate": "3"})
    assert bad.status_code == 400


def test_loan_schedule_records_split_instalments(api, home):
    r = api.post(f"/api/loans/{home['loan']}/schedule", json={"auto_post": True})
    assert r.status_code == 201, r.text
    assert r.json()["next_date"] == "2026-02-01"
    sid = r.json()["schedule_id"]
    # recording it splits by the balance at the time
    r = api.post(f"/api/schedules/{sid}/post")
    assert r.status_code in (200, 201), r.text
    d = api.get(f"/api/loans/{home['loan']}").json()
    assert d["history"][-1] == {"date": "2026-02-01", "owed": "499452.80"}
    assert Decimal(d["interest_paid"]) == Decimal("1666.67")


def test_validation(api):
    bank = new_account(api, "Bank")["id"]
    cat = interest_cat(api)
    base = {
        "principal": "10000",
        "annual_rate": "5",
        "term_months": 12,
        "first_payment": "2026-02-01",
        "interest_category_id": cat,
    }
    assert api.post("/api/loans", json={**base, "account_id": bank}).status_code == 400
    acc = new_account(api, "PL", "LIABILITY", "LOAN")["id"]
    never = api.post("/api/loans", json={**base, "account_id": acc, "instalment": "10"})
    assert never.status_code == 400 and "never be paid off" in never.json()["detail"]
    assert api.post("/api/loans", json={**base, "account_id": acc}).status_code == 201
    assert api.post("/api/loans", json={**base, "account_id": acc}).status_code == 409
