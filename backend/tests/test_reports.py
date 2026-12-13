from datetime import date
from decimal import Decimal

import pytest

from app.api import reports as reports_api
from tests.helpers import enrol, make_user


@pytest.fixture
def api(client, db, monkeypatch):
    make_user(db)
    enrol(client, db)
    monkeypatch.setattr(reports_api, "_today", lambda: date(2025, 12, 31))
    return client


def ids(api):
    return {a["full_name"]: a["id"] for a in api.get("/api/accounts").json()}


def account(api, name, type_="ASSET", subtype="SAVINGS", opening="0"):
    r = api.post(
        "/api/accounts",
        json={
            "name": name,
            "type": type_,
            "subtype": subtype,
            "opening_balance": opening,
            "opening_date": "2024-12-31",
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def post(api, when, lines, payee="X", tags=()):
    r = api.post(
        "/api/transactions",
        json={
            "date": when,
            "payee": payee,
            "tags": list(tags),
            "postings": [{"account_id": a, "amount": str(Decimal(v))} for a, v in lines],
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture
def book(api):
    """Two months of a small household, with numbers easy to check by hand."""
    c = ids(api)
    mb = account(api, "Maybank", opening="10000")
    cimb = account(api, "CIMB", subtype="CHECKING")
    visa = account(api, "Visa", "LIABILITY", "CREDIT_CARD")
    loan = account(api, "Car loan", "LIABILITY", "HIRE_PURCHASE", opening="-50000")
    sal, groc, dine = c["Salary"], c["Food : Groceries"], c["Food : Dining Out"]
    interest = c["Financial : Interest Paid"]
    post(api, "2025-01-25", [(mb, "8000"), (sal, "-8000")], "ACME")
    post(api, "2025-01-05", [(mb, "-500"), (groc, "500")], "Tesco")
    post(api, "2025-01-06", [(mb, "-100"), (dine, "100")], "Mamak")
    post(api, "2025-01-07", [(mb, "-1000"), (cimb, "1000")], "Transfer")
    post(api, "2025-01-08", [(visa, "-200"), (dine, "200")], "Sushi King")
    post(api, "2025-01-20", [(mb, "-200"), (visa, "200")], "Card payment")
    post(api, "2025-01-01", [(mb, "-1000"), (loan, "800"), (interest, "200")], "Honda")
    post(api, "2025-02-25", [(mb, "8000"), (sal, "-8000")], "ACME")
    post(api, "2025-02-05", [(mb, "-600"), (groc, "600")], "Tesco")
    return {"mb": mb, "cimb": cimb, "visa": visa, "loan": loan, "groc": groc, "sal": sal, **c}


def test_income_and_expense_statement(api, book):
    r = api.get(
        "/api/reports/income-expense",
        params={"from": "2025-01-01", "to": "2025-02-28", "interval": "month"},
    ).json()
    assert [c["label"] for c in r["columns"]] == ["Jan 2025", "Feb 2025"]
    assert r["income"] == ["8000.00", "8000.00", "16000.00"]
    assert r["expense"] == ["1000.00", "600.00", "1600.00"]
    assert r["net"][-1] == "14400.00"
    food = next(x for x in r["rows"] if x["full_name"] == "Food")
    assert food["values"] == ["800.00", "600.00"] and food["total"] == "1400.00"
    q = api.get(
        "/api/reports/income-expense",
        params={"from": "2025-01-01", "to": "2025-12-31", "interval": "quarter"},
    ).json()
    assert [c["label"] for c in q["columns"]] == ["Q1 2025", "Q2 2025", "Q3 2025", "Q4 2025"]
    bad = api.get("/api/reports/income-expense", params={"from": "2025-02-01", "to": "2025-01-01"})
    assert bad.status_code == 400


def test_net_worth_over_time(api, book):
    r = api.get(
        "/api/reports/net-worth",
        params={"from": "2025-01-01", "to": "2025-02-28", "interval": "month"},
    ).json()
    assert [c["date"] for c in r["columns"]] == ["2025-01-31", "2025-02-28"]
    by = {x["name"]: x["values"] for x in r["rows"]}
    assert by["Maybank"][0] == "15200.00" and by["Car loan"][0] == "-49200.00"
    assert r["net_worth"] == ["-33000.00", "-25600.00"]  # -40,000 + 8,000 - 1,000; then + 7,400


def test_cash_flow(api, book):
    r = api.get("/api/reports/cash-flow", params={"from": "2025-01-01", "to": "2025-01-31"}).json()
    mb = next(x for x in r["rows"] if x["name"] == "Maybank")
    assert (mb["opening"], mb["money_in"], mb["money_out"], mb["transfers_out"], mb["closing"]) == (
        "10000.00",
        "8000.00",
        "1600.00",
        "1200.00",
        "15200.00",
    )
    cimb = next(x for x in r["rows"] if x["name"] == "CIMB")
    assert cimb["transfers_in"] == "1000.00"


def test_budget_vs_actual(api, book):
    api.put(
        "/api/budget/amounts",
        json={
            "items": [
                {"category_id": book["groc"], "month": "2025-01", "amount": "550"},
                {"category_id": book["groc"], "month": "2025-02", "amount": "500"},
                {"category_id": book["sal"], "month": "2025-01", "amount": "8500"},
            ]
        },
    )
    r = api.get("/api/reports/budget-vs-actual", params={"from": "2025-01", "to": "2025-02"}).json()
    g = next(x for x in r["rows"] if x["full_name"] == "Food : Groceries")
    assert (g["budget"], g["actual"], g["variance"], g["variance_pct"]) == (
        "1050.00",
        "1100.00",
        "-50.00",
        -4.8,
    )
    s = next(x for x in r["rows"] if x["full_name"] == "Salary")
    assert s["variance"] == "7500.00"  # Feb had no budget: earned more than planned
    dine = next(x for x in r["rows"] if x["full_name"] == "Food : Dining Out")
    assert dine["budget"] == "0.00" and dine["variance_pct"] is None


def test_spending_by_payee_and_tag(api, book):
    post(api, "2025-02-10", [(book["mb"], "-50"), (book["groc"], "50")], "tesco", tags=["Trip"])
    r = api.get("/api/reports/by-payee", params={"from": "2025-01-01", "to": "2025-02-28"}).json()
    top = r["rows"][0]
    assert (top["name"], top["spent"], top["count"]) == ("Tesco", "1150.00", 3)
    assert top["trend"] == ["500.00", "650.00"]
    assert not any(x["name"] == "Transfer" for x in r["rows"])  # transfers aren't spending
    acme = next(x for x in r["rows"] if x["name"] == "ACME")
    assert acme["earned"] == "16000.00"
    t = api.get(
        "/api/reports/by-payee", params={"from": "2025-01-01", "to": "2025-02-28", "group": "tag"}
    ).json()
    assert [(x["name"], x["spent"]) for x in t["rows"]] == [("Trip", "50.00")]


def test_ratios(api, book):
    r = api.get("/api/reports/ratios", params={"year": 2025}).json()
    m = {x["key"]: x for x in r["measures"]}
    assert m["savings_rate"]["value"] == 90.0 and m["savings_rate"]["good"]
    assert m["debt_service"]["value"] == 6.2  # (800 principal + 200 interest) / 16,000
    assert r["net_worth_change"] == "14400.00"
    assert api.get("/api/reports/ratios", params={"year": 2030}).status_code == 400


def test_csv_downloads(api, book):
    r = api.get(
        "/api/reports/income-expense",
        params={"from": "2025-01-01", "to": "2025-02-28", "format": "csv"},
    )
    assert r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    text = r.content.decode("utf-8")
    assert text.startswith("﻿Category,Jan 2025,Feb 2025,Total")
    assert "  Groceries,500.00,600.00,1100.00" in text
    for path, params in [
        ("net-worth", {"from": "2025-01-01", "to": "2025-02-28"}),
        ("cash-flow", {"from": "2025-01-01", "to": "2025-02-28"}),
        ("budget-vs-actual", {"from": "2025-01", "to": "2025-02"}),
        ("by-payee", {"from": "2025-01-01", "to": "2025-02-28"}),
    ]:
        r = api.get(f"/api/reports/{path}", params={**params, "format": "csv"})
        assert r.status_code == 200 and r.content.startswith("﻿".encode()), path


# ------------------------------------------------------------------ LHDN tax reliefs


def test_tax_relief_summary(api, book):
    c = ids(api)
    mb = book["mb"]
    prs = account(api, "Public Mutual PRS", subtype="PRS")
    sspn = account(api, "SSPN-i", subtype="SSPN")
    life, elec = c["Insurance : Life Insurance"], c["Personal : Electronics"]
    clothing, dental = c["Personal : Clothing"], c["Health : Dental"]
    post(api, "2025-03-01", [(mb, "-2500"), (life, "2500")], "Great Eastern")
    post(api, "2025-09-01", [(mb, "-1000"), (life, "1000")], "Great Eastern")
    post(api, "2025-04-02", [(mb, "-2000"), (elec, "2000")], "Apple")
    post(
        api,
        "2025-04-09",
        [(mb, "300"), (elec, "-300")],
        "Apple",
    )  # a refund
    post(api, "2025-05-05", [(mb, "-800"), (clothing, "800")], "Decathlon", tags=["Sports kit"])
    post(api, "2025-06-01", [(mb, "-1500"), (dental, "1500")], "Klinik Pergigian")
    post(api, "2025-07-01", [(mb, "-3500"), (prs, "3500")], "PRS top-up")
    post(api, "2025-08-01", [(mb, "-5000"), (sspn, "5000")], "SSPN")
    post(api, "2025-11-01", [(mb, "1000"), (sspn, "-1000")], "SSPN withdrawal")
    post(api, "2024-12-15", [(mb, "-900"), (life, "900")], "Great Eastern")  # YA 2024
    tags = {x["name"]: x["id"] for x in api.get("/api/tags/detail").json()}
    tag_id = tags["Sports kit"]
    r = api.put(
        "/api/tax/mappings",
        json={"kind": "tag", "source_id": tag_id, "relief_code": "LIFESTYLE_SPORTS"},
    )
    assert r.status_code == 200, r.text
    for code, amount, note in [
        ("EPF", "4600", "EA form"),
        ("CHILD", "2000", "Aisyah"),
        ("CHILD", "2000", "Adam"),
    ]:
        r = api.post(
            "/api/tax/2025/claims", json={"relief_code": code, "amount": amount, "note": note}
        )
        assert r.status_code == 201, r.text

    rep = api.get("/api/tax/2025/report").json()
    rel = {x["code"]: x for x in rep["reliefs"]}
    assert rel["INDIVIDUAL"]["claimable"] == "9000.00"
    life_r = rel["LIFE_INSURANCE"]
    assert (life_r["claimed"], life_r["claimable"], life_r["over_cap"]) == (
        "3500.00",
        "3000.00",
        "500.00",
    )
    assert [x["date"] for x in life_r["receipts"]] == ["2025-03-01", "2025-09-01"]
    assert rel["LIFESTYLE"]["claimed"] == "1700.00"  # the refund reduced it
    assert rel["LIFESTYLE"]["unused"] == "800.00"
    assert rel["LIFESTYLE_SPORTS"]["claimable"] == "800.00"  # the tag beats the category
    assert rel["MEDICAL_DENTAL"]["claimable"] == "1000.00"
    assert rel["MEDICAL"]["claimed"] == "1000.00" and rel["MEDICAL"]["claimable"] == "1000.00"
    assert rel["PRS"]["claimable"] == "3000.00"
    assert rel["SSPN"]["from_accounts"] == "4000.00"  # net of the withdrawal
    assert rel["EPF"]["claimable"] == "4000.00"
    assert rel["CHILD"]["claimable"] == "4000.00" and rel["CHILD"]["cap"] is None
    assert rep["total_claimable"] == "30500.00"
    # 9,000 + 3,000 + 1,700 + 800 + 1,000 + 3,000 + 4,000 + 4,000 + 4,000 + SOCSO 0
    assert len(rep["claims"]) == 3

    csv = api.get("/api/tax/2025/report", params={"format": "csv"}).content.decode()
    assert "Great Eastern" in csv and "Entered by hand" in csv and "30500.00" in csv

    # Receipts: which claims have one, and a ZIP of them for LHDN's 7-year record keeping.
    assert rep["evidence"] == {"transactions": 9, "with_receipt": 0, "missing": 9}
    first = life_r["receipts"][0]["txn_id"]
    up = api.post(
        "/api/attachments",
        files={"file": ("policy.pdf", b"%PDF-1.4 premium statement")},
        data={"txn_id": str(first), "read": "false"},
    )
    assert up.status_code == 201, up.text
    rep2 = api.get("/api/tax/2025/report").json()
    life2 = next(x for x in rep2["reliefs"] if x["code"] == "LIFE_INSURANCE")
    assert (life2["with_receipt"], life2["missing_receipts"]) == (1, 1)
    assert life2["receipts"][0]["attachments"] == 1
    assert rep2["evidence"]["with_receipt"] == 1
    z = api.get("/api/tax/2025/receipts.zip")
    assert z.headers["content-type"] == "application/zip"
    import io
    import zipfile

    names = zipfile.ZipFile(io.BytesIO(z.content)).namelist()
    assert "summary.csv" in names and "README.txt" in names
    pdf = [n for n in names if n.endswith(".pdf")]
    assert len(pdf) == 1 and "Great Eastern RM2500.00" in pdf[0]
    summary = zipfile.ZipFile(io.BytesIO(z.content)).read("summary.csv").decode()
    assert "MISSING" in summary

    # Delete a claim; unlink the tag.
    api.delete(f"/api/tax/claims/{rep['claims'][2]['id']}")
    api.put("/api/tax/mappings", json={"kind": "tag", "source_id": tag_id, "relief_code": None})
    rel = {x["code"]: x for x in api.get("/api/tax/2025/report").json()["reliefs"]}
    assert rel["CHILD"]["claimable"] == "2000.00"
    assert rel["LIFESTYLE_SPORTS"]["claimable"] == "0.00"


def test_relief_table_per_year(api):
    assert api.get("/api/tax/years").json() == [2025]
    assert api.get("/api/tax/2026/report").status_code == 404
    r = api.post("/api/tax/2026/copy-from/2025")
    assert r.status_code == 201 and r.json()["copied"] == 24
    assert api.post("/api/tax/2026/copy-from/2025").status_code == 409
    r = api.patch("/api/tax/2026/reliefs/LIFESTYLE", json={"cap": "3000"})
    assert r.status_code == 200, r.text
    lifestyle = next(x for x in r.json()["reliefs"] if x["code"] == "LIFESTYLE")
    assert lifestyle["cap"] == "3000.00"
    old = next(
        x for x in api.get("/api/tax/2025/report").json()["reliefs"] if x["code"] == "LIFESTYLE"
    )
    assert old["cap"] == "2500.00"  # each year keeps its own caps
    r = api.post(
        "/api/tax/2026/reliefs",
        json={"code": "domestic tourism", "name": "Domestic tourism", "cap": "1000"},
    )
    assert r.status_code == 201
    assert any(x["code"] == "DOMESTIC_TOURISM" for x in r.json()["reliefs"])
    assert api.get("/api/tax/years").json() == [2026, 2025]


def test_mapping_rules(api):
    c = ids(api)
    maps = {m["label"]: m["relief_code"] for m in api.get("/api/tax/mappings").json()}
    assert maps["Insurance : Life Insurance"] == "LIFE_INSURANCE"
    assert maps["Personal : Sports & Fitness"] == "LIFESTYLE_SPORTS"
    r = api.put(
        "/api/tax/mappings",
        json={"kind": "category", "source_id": c["Salary"], "relief_code": "NOPE"},
    )
    assert r.status_code == 400
    bank = account(api, "Maybank")
    r = api.put(
        "/api/tax/mappings",
        json={"kind": "category", "source_id": bank, "relief_code": "LIFESTYLE"},
    )
    assert r.status_code == 400
    # A link on a parent covers its subcategories.
    r = api.put(
        "/api/tax/mappings",
        json={"kind": "category", "source_id": c["Education"], "relief_code": "EDUCATION_SELF"},
    )
    post(api, "2025-03-03", [(bank, "-100"), (c["Education : Books"], "100")])  # own link wins
    rel = {x["code"]: x for x in api.get("/api/tax/2025/report").json()["reliefs"]}
    assert rel["LIFESTYLE"]["claimed"] == "100.00" and rel["EDUCATION_SELF"]["claimed"] == "0.00"


def test_reports_require_sign_in(client):
    assert client.get("/api/reports/ratios", params={"year": 2025}).status_code == 401
    assert client.get("/api/tax/2025/report").status_code == 401
