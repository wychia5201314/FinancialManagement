"""PDF bank and card statements, imported through the statement review."""

import pytest

from tests import pdf_statements
from tests.helpers import enrol, make_user
from tests.test_ledger import new_account


@pytest.fixture
def api(client, db):
    make_user(db)
    enrol(client, db)
    return client


def upload(api, data, account_id, password=None, name="statement.pdf"):
    form = {"account_id": str(account_id)}
    if password is not None:
        form["password"] = password
    return api.post("/api/imports/pdf", files={"file": (name, data)}, data=form)


def amounts(batch):
    return [(r["date"], r["amount"]) for r in batch["staged"]["rows"]]


def test_signed_savings_statement(api):
    acc = new_account(api, "Savings", opening="0")["id"]
    r = upload(api, pdf_statements.signed_savings(), acc)
    assert r.status_code == 201, r.text
    b = r.json()
    assert amounts(b) == [
        ("2026-12-01", "8500.00"),
        ("2026-12-03", "-182.40"),
        ("2026-12-05", "-1200.00"),
        ("2026-12-28", "3.15"),
    ]
    descs = [r["description"] for r in b["staged"]["rows"]]
    assert descs[0] == "SALARY CREDIT ACME SDN BHD DEC"  # the second line joins the first
    assert b["staged"]["warnings"][0].startswith("Checked: the rows agree")
    # it commits like a CSV statement
    c = api.post(f"/api/imports/{b['id']}/commit", json={"rows": {}})
    assert c.status_code == 200, c.text
    assert api.get(f"/api/accounts/{acc}/register").json()["account"]["balance"] == "7120.75"


def test_columns_settled_by_balance(api):
    acc = new_account(api, "Current", opening="0")["id"]
    b = upload(api, pdf_statements.column_current(), acc).json()
    assert amounts(b) == [
        ("2026-11-02", "-1800.00"),
        ("2026-11-15", "500.00"),
        ("2026-11-20", "-89.90"),
    ]
    assert b["staged"]["warnings"][0].startswith("Checked")


def test_card_statement_without_years(api):
    card = new_account(api, "Visa", "LIABILITY", "CREDIT_CARD")["id"]
    b = upload(api, pdf_statements.card(), card).json()
    assert amounts(b) == [
        ("2026-12-08", "1590.44"),  # the payment reduces what is owed
        ("2026-12-12", "-23.00"),
        ("2026-12-28", "-54.90"),
        ("2027-01-02", "-61.75"),  # the year rolls over with the statement date
    ]
    assert b["staged"]["rows"][1]["description"].startswith("GRAB* RIDE")
    assert b["staged"]["warnings"][0].startswith("Checked")


def test_password_protected(api):
    acc = new_account(api, "Savings")["id"]
    pdf = pdf_statements.signed_savings(password="880101145678")
    r = upload(api, pdf, acc)
    assert r.status_code == 422 and "password" in r.json()["detail"]
    assert upload(api, pdf, acc, password="wrong").status_code == 422
    r = upload(api, pdf, acc, password="880101145678")
    assert r.status_code == 201 and len(r.json()["staged"]["rows"]) == 4
    # neither the password nor the PDF is kept: only the rows read from it
    assert "%PDF" not in r.json()["staged"]["preview"].__repr__()


def test_not_a_statement(api):
    acc = new_account(api, "Savings")["id"]
    assert upload(api, b"hello", acc).status_code == 400
    from tests.test_receipts import receipt_pdf

    r = upload(api, receipt_pdf(["Just a letter", "No numbers here"]), acc)
    assert r.status_code == 400 and "No transactions" in r.json()["detail"]
