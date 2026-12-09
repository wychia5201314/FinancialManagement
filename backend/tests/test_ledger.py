from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app.db import get_engine
from app.models import AuditLog, Posting
from tests.helpers import enrol, make_user


@pytest.fixture
def api(client, db):
    """A signed-in client."""
    make_user(db)
    enrol(client, db)
    return client


def cat(api, full_name):
    return next(a["id"] for a in api.get("/api/accounts").json() if a["full_name"] == full_name)


def new_account(api, name, type_="ASSET", subtype="CHECKING", opening="0", when="2026-01-01"):
    r = api.post(
        "/api/accounts",
        json={
            "name": name,
            "type": type_,
            "subtype": subtype,
            "opening_balance": opening,
            "opening_date": when,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def spend(api, account_id, category_id, amount, when="2026-03-05", payee="Shop", **extra):
    r = api.post(
        "/api/transactions",
        json={
            "date": when,
            "payee": payee,
            "postings": [
                {"account_id": account_id, "amount": f"-{amount}"},
                {"account_id": category_id, "amount": amount},
            ],
            **extra,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def balance(api, account_id):
    return next(a for a in api.get("/api/accounts").json() if a["id"] == account_id)["balance"]


def test_ledger_requires_sign_in(client):
    for path in ("/api/accounts", "/api/payees", "/api/summary", "/api/tags"):
        assert client.get(path).status_code == 401


def test_default_malaysian_categories_are_seeded(api):
    names = {a["full_name"] for a in api.get("/api/accounts").json()}
    assert {"Transport : Tolls", "Giving : Zakat", "Taxes : Income Tax (PCB)", "Salary"} <= names
    obe = next(a for a in api.get("/api/accounts").json() if a["name"] == "Opening Balance Equity")
    assert obe["is_system"] and obe["type"] == "EQUITY"


def test_opening_balance_and_spending(api):
    bank = new_account(api, "Maybank Savings", subtype="SAVINGS", opening="5000.00")
    assert bank["balance"] == "5000.00" and bank["cleared_balance"] == "5000.00"
    spend(api, bank["id"], cat(api, "Food : Groceries"), "123.45")
    assert balance(api, bank["id"]) == "4876.55"


def test_credit_card_balance_is_negative_when_owed(api):
    card = new_account(api, "CIMB Visa", "LIABILITY", "CREDIT_CARD")
    spend(api, card["id"], cat(api, "Food : Dining Out"), "80.00")
    assert balance(api, card["id"]) == "-80.00"
    s = api.get("/api/summary", params={"month": "2026-03"}).json()
    assert s["liabilities"] == "-80.00" and s["net_worth"] == "-80.00"


def test_transfer_moves_money_without_income_or_expense(api):
    bank = new_account(api, "Maybank", opening="1000")
    card = new_account(api, "Visa", "LIABILITY", "CREDIT_CARD")
    spend(api, card["id"], cat(api, "Transport : Fuel"), "300")
    r = api.post(
        "/api/transactions",
        json={
            "date": "2026-03-20",
            "payee": "Card payment",
            "postings": [
                {"account_id": bank["id"], "amount": "-300"},
                {"account_id": card["id"], "amount": "300"},
            ],
        },
    )
    assert r.status_code == 201
    assert balance(api, card["id"]) == "0.00" and balance(api, bank["id"]) == "700.00"
    s = api.get("/api/summary", params={"month": "2026-03"}).json()
    assert s["expenses"] == "300.00" and s["income"] == "0.00" and s["net_worth"] == "700.00"
    reg = api.get(f"/api/accounts/{bank['id']}/register").json()
    assert reg["rows"][0]["counterpart"] == "Transfer: Visa"


def test_split_salary_with_epf_and_pcb(api):
    """Gross salary split into net pay, EPF (an asset) and PCB tax, a typical Malaysian payslip."""
    bank = new_account(api, "Maybank")
    epf = new_account(api, "EPF", subtype="EPF")
    r = api.post(
        "/api/transactions",
        json={
            "date": "2026-03-25",
            "payee": "Employer Sdn Bhd",
            "memo": "March salary",
            "postings": [
                {"account_id": cat(api, "Salary"), "amount": "-8000.00"},
                {"account_id": bank["id"], "amount": "6250.00"},
                {"account_id": epf["id"], "amount": "880.00", "memo": "Employee EPF 11%"},
                {"account_id": cat(api, "Taxes : Income Tax (PCB)"), "amount": "820.00"},
                {"account_id": cat(api, "Taxes : SOCSO & EIS"), "amount": "50.00"},
            ],
        },
    )
    assert r.status_code == 201, r.text
    reg = api.get(f"/api/accounts/{bank['id']}/register").json()
    assert reg["rows"][0]["counterpart"] == "Split"
    assert len(reg["rows"][0]["txn"]["postings"]) == 5
    s = api.get("/api/summary", params={"month": "2026-03"}).json()
    assert s["income"] == "8000.00" and s["expenses"] == "870.00"
    assert s["net_worth"] == "7130.00"
    assert s["savings_rate"] == pytest.approx(0.89125)


def test_unbalanced_transaction_is_refused(api):
    bank = new_account(api, "Maybank")
    r = api.post(
        "/api/transactions",
        json={
            "date": "2026-03-01",
            "postings": [
                {"account_id": bank["id"], "amount": "-10.00"},
                {"account_id": cat(api, "Food : Groceries"), "amount": "9.99"},
            ],
        },
    )
    assert r.status_code == 400 and "does not balance" in r.json()["detail"]


def test_database_itself_refuses_unbalanced_postings():
    """Even SQL that bypasses the API cannot leave a transaction unbalanced."""
    with pytest.raises(IntegrityError, match="unbalanced"), get_engine().begin() as conn:
        tid = conn.execute(
            text("INSERT INTO txn (txn_date, status) VALUES ('2026-01-01', 'POSTED') RETURNING id")
        ).scalar()
        acc = conn.execute(text("SELECT id FROM account LIMIT 1")).scalar()
        conn.execute(
            text(
                "INSERT INTO posting (txn_id, account_id, amount, cleared)"
                " VALUES (:t, :a, 10, 'U'), (:t, :a, -9, 'U')"
            ),
            {"t": tid, "a": acc},
        )
    with pytest.raises(IntegrityError, match="unbalanced"), get_engine().begin() as conn:
        conn.execute(text("INSERT INTO txn (txn_date, status) VALUES ('2026-01-01', 'POSTED')"))


def test_amounts_have_at_most_two_decimals(api):
    bank = new_account(api, "Maybank")
    r = api.post(
        "/api/transactions",
        json={
            "date": "2026-03-01",
            "postings": [
                {"account_id": bank["id"], "amount": "-10.005"},
                {"account_id": cat(api, "Food : Groceries"), "amount": "10.005"},
            ],
        },
    )
    assert r.status_code == 422


def test_only_categories_is_refused(api):
    r = api.post(
        "/api/transactions",
        json={
            "date": "2026-03-01",
            "postings": [
                {"account_id": cat(api, "Food : Groceries"), "amount": "-10"},
                {"account_id": cat(api, "Food : Dining Out"), "amount": "10"},
            ],
        },
    )
    assert r.status_code == 400


def test_register_running_balance_newest_first_and_search(api):
    bank = new_account(api, "Maybank", opening="100", when="2026-01-01")
    groceries = cat(api, "Food : Groceries")
    spend(api, bank["id"], groceries, "10", when="2026-02-01", payee="Jaya Grocer")
    spend(api, bank["id"], groceries, "20", when="2026-02-03", payee="Lotus's")
    spend(api, bank["id"], groceries, "5", when="2026-02-02", payee="99 Speedmart")
    reg = api.get(f"/api/accounts/{bank['id']}/register").json()
    assert [(r["txn"]["date"], r["balance"]) for r in reg["rows"]] == [
        ("2026-02-03", "65.00"),
        ("2026-02-02", "85.00"),
        ("2026-02-01", "90.00"),
        ("2026-01-01", "100.00"),
    ]
    found = api.get(f"/api/accounts/{bank['id']}/register", params={"search": "speedmart"}).json()
    # The running balance is still the true balance, even when filtered.
    assert [(r["txn"]["payee"], r["balance"]) for r in found["rows"]] == [("99 Speedmart", "85.00")]
    by_amount = api.get(f"/api/accounts/{bank['id']}/register", params={"search": "20.00"}).json()
    assert by_amount["total_rows"] == 1
    dated = api.get(
        f"/api/accounts/{bank['id']}/register",
        params={"date_from": "2026-02-02", "date_to": "2026-02-02"},
    ).json()
    assert dated["total_rows"] == 1


def test_edit_transaction_is_audited(api, db):
    bank = new_account(api, "Maybank", opening="100")
    t = spend(api, bank["id"], cat(api, "Food : Groceries"), "10")
    body = {
        "date": "2026-03-06",
        "payee": "Shop",
        "memo": "fixed amount",
        "postings": [
            {"account_id": bank["id"], "amount": "-12.50"},
            {"account_id": cat(api, "Food : Groceries"), "amount": "12.50"},
        ],
    }
    r = api.put(f"/api/transactions/{t['id']}", json=body)
    assert r.status_code == 200 and r.json()["memo"] == "fixed amount"
    assert balance(api, bank["id"]) == "87.50"
    row = db.scalars(select(AuditLog).where(AuditLog.action == "txn.updated")).one()
    assert row.before["postings"][0]["amount"].startswith("-10")
    assert row.after["postings"][0]["amount"].startswith("-12.5")


def test_void_keeps_record_but_removes_from_balances(api):
    bank = new_account(api, "Maybank", opening="100")
    t = spend(api, bank["id"], cat(api, "Food : Groceries"), "40")
    assert api.post(f"/api/transactions/{t['id']}/void").json()["status"] == "VOID"
    assert balance(api, bank["id"]) == "100.00"
    reg = api.get(f"/api/accounts/{bank['id']}/register").json()
    assert reg["rows"][0]["txn"]["status"] == "VOID" and reg["rows"][0]["balance"] == "100.00"
    edit = api.put(
        f"/api/transactions/{t['id']}",
        json={
            "date": "2026-03-05",
            "postings": [
                {"account_id": bank["id"], "amount": "-1"},
                {"account_id": cat(api, "Food : Groceries"), "amount": "1"},
            ],
        },
    )
    assert edit.status_code == 409


def test_delete_transaction(api, db):
    bank = new_account(api, "Maybank", opening="100")
    t = spend(api, bank["id"], cat(api, "Food : Groceries"), "40")
    assert api.delete(f"/api/transactions/{t['id']}").status_code == 204
    assert balance(api, bank["id"]) == "100.00"
    assert api.get(f"/api/transactions/{t['id']}").status_code == 404
    assert db.scalar(select(func.count()).where(AuditLog.action == "txn.deleted")) == 1


def test_reconciled_transactions_are_locked(api, db):
    bank = new_account(api, "Maybank", opening="100")
    t = spend(api, bank["id"], cat(api, "Food : Groceries"), "40")
    db.execute(text("UPDATE posting SET cleared = 'R' WHERE txn_id = :t"), {"t": t["id"]})
    db.commit()
    assert api.delete(f"/api/transactions/{t['id']}").status_code == 409
    assert api.post(f"/api/transactions/{t['id']}/void").status_code == 409
    pid = t["postings"][0]["id"]
    assert api.put(f"/api/postings/{pid}/cleared", json={"cleared": "U"}).status_code == 409


def test_reconciled_transaction_can_be_recategorised_but_not_changed(api, db):
    bank = new_account(api, "Maybank", opening="100")
    groceries, dining = cat(api, "Food : Groceries"), cat(api, "Food : Dining Out")
    t = spend(api, bank["id"], groceries, "40")
    db.execute(
        text("UPDATE posting SET cleared = 'R' WHERE txn_id = :t AND account_id = :a"),
        {"t": t["id"], "a": bank["id"]},
    )
    db.commit()

    def edit(amount="40", when="2026-03-05", category=dining, cleared="R"):
        return api.put(
            f"/api/transactions/{t['id']}",
            json={
                "date": when,
                "payee": "Kedai Makan",
                "postings": [
                    {"account_id": bank["id"], "amount": f"-{amount}", "cleared": cleared},
                    {"account_id": category, "amount": amount},
                ],
            },
        )

    assert edit(amount="41").status_code == 409  # the reconciled amount is fixed
    assert edit(when="2026-03-06").status_code == 409  # so is the date
    r = edit()
    assert r.status_code == 200, r.text
    lines = {p["account_id"]: p for p in r.json()["postings"]}
    assert lines[dining]["amount"] == "40.00" and lines[bank["id"]]["cleared"] == "R"
    # Sending the line as uncleared does not unreconcile it either.
    assert edit(cleared="U").json()["postings"][0]["cleared"] == "R"
    # And a new transaction cannot claim to be reconciled.
    r = api.post(
        "/api/transactions",
        json={
            "date": "2026-03-07",
            "postings": [
                {"account_id": bank["id"], "amount": "-1", "cleared": "R"},
                {"account_id": dining, "amount": "1"},
            ],
        },
    )
    assert r.status_code == 400


def test_cleared_toggle_moves_cleared_balance(api):
    bank = new_account(api, "Maybank", opening="100")
    t = spend(api, bank["id"], cat(api, "Food : Groceries"), "40")
    bank_posting = next(p for p in t["postings"] if p["account_id"] == bank["id"])
    acc = lambda: next(a for a in api.get("/api/accounts").json() if a["id"] == bank["id"])  # noqa: E731
    assert acc()["cleared_balance"] == "100.00"
    api.put(f"/api/postings/{bank_posting['id']}/cleared", json={"cleared": "C"})
    assert acc()["cleared_balance"] == "60.00"
    # Reconciled ("R") is set only by the reconciliation wizard (Phase 6).
    r = api.put(f"/api/postings/{bank_posting['id']}/cleared", json={"cleared": "R"})
    assert r.status_code == 422


def test_payee_learns_default_category_and_can_be_renamed(api):
    bank = new_account(api, "Maybank")
    toll = cat(api, "Transport : Tolls")
    spend(api, bank["id"], toll, "5.60", payee="Touch n Go")
    spend(api, bank["id"], toll, "3.20", payee="touch n go")  # same payee, any case
    payees = api.get("/api/payees").json()
    assert len(payees) == 1
    assert payees[0]["default_account_id"] == toll and payees[0]["txn_count"] == 2
    r = api.patch(f"/api/payees/{payees[0]['id']}", json={"name": "Touch 'n Go"})
    assert r.json()["name"] == "Touch 'n Go"


def test_tags(api):
    bank = new_account(api, "Maybank")
    spend(
        api,
        bank["id"],
        cat(api, "Lifestyle : Travel"),
        "500",
        tags=["Japan Trip 2026", "japan trip 2026", " Holiday "],
    )
    assert api.get("/api/tags").json() == ["Holiday", "Japan Trip 2026"]


def test_category_hierarchy_rules(api):
    food = cat(api, "Food")
    r = api.post("/api/accounts", json={"name": "Hawker", "type": "EXPENSE", "parent_id": food})
    assert r.status_code == 201 and r.json()["full_name"] == "Food : Hawker"
    dup = api.post("/api/accounts", json={"name": "hawker", "type": "EXPENSE", "parent_id": food})
    assert dup.status_code == 409
    wrong_kind = api.post("/api/accounts", json={"name": "X", "type": "INCOME", "parent_id": food})
    assert wrong_kind.status_code == 400
    # No cycles: Food cannot move under its own child.
    cycle = api.patch(f"/api/accounts/{food}", json={"parent_id": r.json()["id"]})
    assert cycle.status_code == 400
    # Moving to the top level works.
    top = api.patch(f"/api/accounts/{r.json()['id']}", json={"parent_id": None})
    assert top.json()["full_name"] == "Hawker"


def test_delete_category_moves_its_transactions(api, db):
    bank = new_account(api, "Maybank")
    old = api.post("/api/accounts", json={"name": "Snacks", "type": "EXPENSE"}).json()
    spend(api, bank["id"], old["id"], "8.00")
    refused = api.delete(f"/api/accounts/{old['id']}")
    assert refused.status_code == 409 and "used by 1" in refused.json()["detail"]
    groceries = cat(api, "Food : Groceries")
    r = api.delete(f"/api/accounts/{old['id']}", params={"reassign_to": groceries})
    assert r.status_code == 204
    assert db.scalar(select(func.count()).where(Posting.account_id == groceries)) == 1


def test_accounts_with_history_are_closed_not_deleted(api):
    bank = new_account(api, "Old account", opening="50")
    assert api.delete(f"/api/accounts/{bank['id']}").status_code == 409
    close = api.patch(f"/api/accounts/{bank['id']}", json={"is_closed": True})
    assert close.status_code == 400 and "must be zero" in close.json()["detail"]
    other = new_account(api, "New account")
    api.post(
        "/api/transactions",
        json={
            "date": "2026-02-01",
            "postings": [
                {"account_id": bank["id"], "amount": "-50"},
                {"account_id": other["id"], "amount": "50"},
            ],
        },
    )
    assert api.patch(f"/api/accounts/{bank['id']}", json={"is_closed": True}).json()["is_closed"]
    # A closed account takes no new transactions.
    r = api.post(
        "/api/transactions",
        json={
            "date": "2026-02-02",
            "postings": [
                {"account_id": bank["id"], "amount": "-1"},
                {"account_id": other["id"], "amount": "1"},
            ],
        },
    )
    assert r.status_code == 400 and "closed" in r.json()["detail"]


def test_system_accounts_cannot_be_deleted(api):
    obe = next(a for a in api.get("/api/accounts").json() if a["is_system"])
    assert api.delete(f"/api/accounts/{obe['id']}").status_code == 400


def test_subtype_must_match_type(api):
    r = api.post("/api/accounts", json={"name": "X", "type": "ASSET", "subtype": "CREDIT_CARD"})
    assert r.status_code == 400


def test_summary_for_a_month(api):
    bank = new_account(api, "Maybank", opening="1000", when="2026-01-01")
    spend(api, bank["id"], cat(api, "Food : Groceries"), "100", when="2026-02-10")
    spend(api, bank["id"], cat(api, "Food : Groceries"), "50", when="2026-03-10")
    feb = api.get("/api/summary", params={"month": "2026-02"}).json()
    assert feb["expenses"] == "100.00" and feb["net_worth"] == "900.00"
    assert feb["savings_rate"] is None  # no income that month
    assert feb["accounts"] == [
        {
            "id": bank["id"],
            "name": "Maybank",
            "type": "ASSET",
            "subtype": "CHECKING",
            "balance": "900.00",
        }
    ]
    assert api.get("/api/summary", params={"month": "2026-13"}).status_code == 400


def test_money_is_exact(api):
    """0.1 + 0.2 must be exactly 0.30: amounts never pass through floating point."""
    bank = new_account(api, "Maybank")
    for amount in ("0.10", "0.20"):
        spend(api, bank["id"], cat(api, "Food : Groceries"), amount)
    assert balance(api, bank["id"]) == "-0.30"
    assert isinstance(Decimal(balance(api, bank["id"])), Decimal)
    assert date.today()  # keep imports used


def test_payees_can_be_merged_and_unused_ones_removed(api, db):
    bank = new_account(api, "Maybank")
    toll = cat(api, "Transport : Tolls")
    spend(api, bank["id"], toll, "5.60", payee="PLUS TOLL")
    spend(api, bank["id"], toll, "3.20", payee="Plus Highway")
    t = spend(api, bank["id"], toll, "1.00", payee="Typo")
    api.delete(f"/api/transactions/{t['id']}")
    ids = {p["name"]: p["id"] for p in api.get("/api/payees").json()}
    r = api.post(
        "/api/payees/merge",
        json={"source_ids": [ids["PLUS TOLL"]], "target_id": ids["Plus Highway"]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["txn_count"] == 2
    assert (
        api.post(
            "/api/payees/merge", json={"source_ids": [999], "target_id": ids["Plus Highway"]}
        ).status_code
        == 404
    )
    assert api.post("/api/payees/delete-unused").json() == {"removed": 1}
    assert [p["name"] for p in api.get("/api/payees").json()] == ["Plus Highway"]
    assert db.scalar(select(func.count()).where(AuditLog.action == "payee.merged")) == 1
