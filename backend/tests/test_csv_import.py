from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.services.csv_import import parse_amount, parse_date
from tests.helpers import enrol, make_user

FIXTURES = Path(__file__).parent / "fixtures"
MAYBANK = (FIXTURES / "sample_maybank_statement.csv").read_bytes()
CIMB = (FIXTURES / "sample_cimb_statement.csv").read_bytes()


@pytest.fixture
def api(client, db):
    make_user(db)
    enrol(client, db)
    return client


def account(api, name, type_="ASSET", subtype="SAVINGS"):
    r = api.post("/api/accounts", json={"name": name, "type": type_, "subtype": subtype})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def cat(api, full_name):
    return next(a["id"] for a in api.get("/api/accounts").json() if a["full_name"] == full_name)


def balance(api, account_id):
    return next(a for a in api.get("/api/accounts").json() if a["id"] == account_id)["balance"]


def upload(api, data, account_id, name="statement.csv", **extra):
    return api.post(
        "/api/imports/csv",
        files={"file": (name, data, "text/csv")},
        data={"account_id": str(account_id), **extra},
    )


def test_amount_formats_used_by_malaysian_banks():
    assert parse_amount("1,234.56") == Decimal("1234.56")
    assert parse_amount("45.20-") == Decimal("-45.20")
    assert parse_amount("(45.20)") == Decimal("-45.20")
    assert parse_amount("RM 1,000.00 DR") == Decimal("-1000.00")
    assert parse_amount("250.00 CR") == Decimal("250.00")
    assert parse_amount("+12") == Decimal("12.00")
    assert parse_amount("") is None and parse_amount("-") is None
    with pytest.raises(ValueError):
        parse_amount("abc")


def test_date_formats():
    assert parse_date("05/11/2026", "DMY") == date(2026, 11, 5)
    assert parse_date("11/05/2026", "MDY") == date(2026, 11, 5)
    assert parse_date("2026-11-05", "DMY") == date(2026, 11, 5)
    assert parse_date("05 Nov 2026", "DMY") == date(2026, 11, 5)
    assert parse_date("05-NOV-26", "DMY") == date(2026, 11, 5)
    assert parse_date("05 Mei 2026", "DMY") == date(2026, 5, 5)
    assert parse_date("05/11/2026 13:45:00", "DMY") == date(2026, 11, 5)


def test_statement_columns_are_found_and_rows_imported(api):
    maybank = account(api, "Maybank Savings")
    r = upload(api, MAYBANK, maybank)
    assert r.status_code == 201, r.text
    batch = r.json()
    o = batch["options"]
    assert (o["skip_rows"], o["date_col"], o["amount_col"], o["reference_col"]) == (3, 0, 3, 2)
    assert o["description_cols"] == [1] and o["date_order"] == "DMY"
    staged = batch["staged"]
    assert staged["counts"]["rows"] == 9 and staged["counts"]["new"] == 9
    assert staged["columns"][:2] == ["Transaction Date", "Transaction Description"]
    assert staged["warnings"] == []  # the total lines at the end are not dates: skipped quietly
    tolls = [row for row in staged["rows"] if row["description"] == "PLUS TOLL"]
    assert len(tolls) == 2 and tolls[0]["import_ref"] != tolls[1]["import_ref"]

    r = api.post(f"/api/imports/{batch['id']}/commit")
    assert r.status_code == 200, r.text
    assert r.json()["result"]["transactions"] == 9
    assert balance(api, maybank) == "5577.91"  # 9,851.86 in, 4,273.95 out
    rows = api.get(f"/api/accounts/{maybank}/register").json()["rows"]
    assert all(row["cleared"] == "C" for row in rows)  # it is on the bank's statement

    # The same statement again: every row is recognised.
    again = upload(api, MAYBANK, maybank).json()
    assert again["staged"]["counts"]["duplicate"] == 9
    r = api.post(f"/api/imports/{again['id']}/commit")
    assert r.json()["result"]["transactions"] == 0


def test_rules_set_payee_and_category(api):
    maybank = account(api, "Maybank Savings")
    electricity = cat(api, "Utilities : Electricity")
    r = api.post(
        "/api/rules",
        json={
            "match_op": "contains",
            "match_value": "tnb",
            "set_payee": "TNB",
            "set_account_id": electricity,
        },
    )
    assert r.status_code == 201, r.text
    assert api.post("/api/rules", json={"match_value": "x"}).status_code == 422
    batch = upload(api, MAYBANK, maybank).json()
    tnb = next(row for row in batch["staged"]["rows"] if "TNB" in row["description"])
    assert tnb["payee"] == "TNB" and tnb["account_id"] == electricity
    other = next(row for row in batch["staged"]["rows"] if "TESCO" in row["description"])
    assert other["account_id"] == cat(api, "Uncategorised")
    salary = next(row for row in batch["staged"]["rows"] if "SALARY" in row["description"])
    assert salary["account_id"] == cat(api, "Uncategorised Income")

    # Choices made on the review screen win over the rules.
    groceries = cat(api, "Food : Groceries")
    r = api.post(
        f"/api/imports/{batch['id']}/commit",
        json={
            "rows": {
                str(other["row"]): {"account_id": groceries, "payee": "Tesco"},
                str(salary["row"]): {"include": False},
            }
        },
    )
    assert r.json()["result"] == {
        **r.json()["result"],
        "transactions": 8,
        "skipped": 1,
    }
    assert balance(api, groceries) == "45.20" and balance(api, electricity) == "186.35"
    payees = {p["name"]: p for p in api.get("/api/payees").json()}
    assert payees["Tesco"]["default_account_id"] == groceries  # learnt for next time
    assert payees["TNB"]["txn_count"] == 1


def test_hand_entered_transaction_is_spotted(api):
    maybank = account(api, "Maybank Savings")
    groceries = cat(api, "Food : Groceries")
    r = api.post(
        "/api/transactions",
        json={
            "date": "2026-11-02",
            "payee": "Tesco",
            "postings": [
                {"account_id": maybank, "amount": "-45.20"},
                {"account_id": groceries, "amount": "45.20"},
            ],
        },
    )
    assert r.status_code == 201
    batch = upload(api, MAYBANK, maybank).json()
    tesco = next(row for row in batch["staged"]["rows"] if "TESCO" in row["description"])
    assert tesco["status"] == "duplicate" and not tesco["include"]
    assert "02/11/2026" in tesco["note"]


def test_second_statement_completes_a_transfer(api, db):
    maybank = account(api, "Maybank Savings")
    cimb = account(api, "CIMB Current", subtype="CHECKING")
    first = upload(api, MAYBANK, maybank).json()
    api.post(f"/api/imports/{first['id']}/commit")
    uncategorised = cat(api, "Uncategorised")
    assert balance(api, uncategorised) == "4273.95"

    second = upload(api, CIMB, cimb).json()
    o = second["options"]
    assert o["amount_mode"] == "split" and (o["debit_col"], o["credit_col"]) == (3, 4)
    rows = second["staged"]["rows"]
    assert rows[0]["status"] == "transfer" and "Maybank Savings" in rows[0]["note"]
    assert rows[1]["status"] == "new" and rows[1]["amount"] == "-1100.00"
    r = api.post(f"/api/imports/{second['id']}/commit")
    assert r.json()["result"]["transfers_completed"] == 1
    assert balance(api, cimb) == "2900.00"
    assert balance(api, uncategorised) == "1373.95"  # 4,000 is now a transfer; + 1,100

    # Undo the CIMB statement: the transfer goes back to how it was.
    r = api.post(f"/api/imports/{second['id']}/undo")
    assert r.json()["result"]["undo"]["transactions_restored"] == 1
    assert balance(api, cimb) == "0.00" and balance(api, uncategorised) == "4273.95"


def test_column_layout_saved_as_profile(api):
    maybank = account(api, "Maybank Savings")
    batch = upload(api, MAYBANK, maybank).json()
    opts = {**batch["options"], "save_profile": "Maybank2u"}
    r = api.put(f"/api/imports/{batch['id']}/csv-options", json=opts)
    assert r.status_code == 200, r.text
    profiles = api.get("/api/csv-profiles").json()
    assert [p["name"] for p in profiles] == ["Maybank2u"]
    r = upload(api, MAYBANK, maybank, profile_id=str(profiles[0]["id"]))
    assert r.json()["options"]["skip_rows"] == 3


def test_changing_columns_restages(api):
    maybank = account(api, "Maybank Savings")
    batch = upload(api, MAYBANK, maybank).json()
    opts = {**batch["options"], "negate": True}
    r = api.put(f"/api/imports/{batch['id']}/csv-options", json=opts)
    first = r.json()["staged"]["rows"][0]
    assert first["amount"] == "-9850.00"
    r = api.put(f"/api/imports/{batch['id']}/csv-options", json={**opts, "date_col": None})
    assert r.json()["staged"]["warnings"] == ["Choose the date column."]


def test_card_statement_purchases_are_negated(api):
    visa = account(api, "Maybank Visa", "LIABILITY", "CREDIT_CARD")
    data = (
        b"Date,Description,Amount\n03/11/2026,SHOPEE,120.00\n04/11/2026,GRAB,15.50\n"
        b"15/11/2026,PAYMENT RECEIVED,-500.00\n"
    )
    batch = upload(api, data, visa).json()
    assert batch["options"]["negate"] is True
    assert [row["amount"] for row in batch["staged"]["rows"]] == ["-120.00", "-15.50", "500.00"]


def test_csv_into_a_category_is_refused(api):
    assert upload(api, MAYBANK, cat(api, "Food : Groceries")).status_code == 400
