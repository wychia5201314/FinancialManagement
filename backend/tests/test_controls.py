from datetime import date

import pytest

from app.api import control as control_api
from app.services.control import advance
from tests.helpers import enrol, make_user


@pytest.fixture
def api(client, db, monkeypatch):
    make_user(db)
    enrol(client, db)
    monkeypatch.setattr(control_api, "_today", lambda: date(2026, 4, 5))
    return client


def ids(api):
    return {a["full_name"]: a for a in api.get("/api/accounts").json()}


def account(api, name="Maybank", opening="1000", subtype="SAVINGS", when="2026-01-01"):
    r = api.post(
        "/api/accounts",
        json={
            "name": name,
            "type": "ASSET",
            "subtype": subtype,
            "opening_balance": opening,
            "opening_date": when,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def spend(api, acc, amount, when, payee="Shop", category="Food : Groceries", expect=201):
    cat = ids(api)[category]["id"]
    r = api.post(
        "/api/transactions",
        json={
            "date": when,
            "payee": payee,
            "postings": [
                {"account_id": acc, "amount": str(-float(amount))},
                {"account_id": cat, "amount": amount},
            ],
        },
    )
    assert r.status_code == expect, r.text
    return r.json()


# ------------------------------------------------------------------ period lock


def test_period_lock(api):
    bank = account(api)
    t_old = spend(api, bank, "10", "2026-03-01")
    t_new = spend(api, bank, "20", "2026-04-01")
    assert api.put("/api/settings/lock", json={"lock_date": "2027-01-01"}).status_code == 400
    assert api.put("/api/settings/lock", json={"lock_date": "2026-03-31"}).status_code == 200
    assert api.get("/api/settings/lock").json() == {"lock_date": "2026-03-31"}
    r = spend(api, bank, "5", "2026-03-15", expect=409)
    assert "locked up to 31/03/2026" in r["detail"]
    spend(api, bank, "5", "2026-04-02")
    assert api.delete(f"/api/transactions/{t_old['id']}").status_code == 409
    assert api.post(f"/api/transactions/{t_old['id']}/void").status_code == 409
    body = {
        "date": "2026-03-30",
        "payee": "Shop",
        "postings": [
            {"account_id": p["account_id"], "amount": p["amount"]} for p in t_new["postings"]
        ],
    }
    assert api.put(f"/api/transactions/{t_new['id']}", json=body).status_code == 409
    # Investments too.
    rak = account(api, "Rakuten", opening="0", subtype="INVESTMENT")
    sec = api.post("/api/securities", json={"symbol": "MAYBANK", "name": "Maybank"}).json()["id"]
    r = api.post(
        "/api/investments/transactions",
        json={
            "account_id": rak,
            "action": "BUY",
            "trade_date": "2026-02-01",
            "security_id": sec,
            "quantity": "100",
            "price": "9",
        },
    )
    assert r.status_code == 409
    # Unlock: allowed again.
    api.put("/api/settings/lock", json={"lock_date": None})
    assert api.delete(f"/api/transactions/{t_old['id']}").status_code == 204


def test_lock_applies_to_statement_imports(api):
    bank = account(api)
    api.put("/api/settings/lock", json={"lock_date": "2026-02-28"})
    data = b"Date,Description,Amount\n27/02/2026,OLD,-5.00\n03/03/2026,NEW,-7.00\n"
    batch = api.post(
        "/api/imports/csv",
        files={"file": ("s.csv", data, "text/csv")},
        data={"account_id": str(bank)},
    ).json()
    r = api.post(f"/api/imports/{batch['id']}/commit")
    assert r.status_code == 409
    old_row = next(x for x in batch["staged"]["rows"] if x["description"] == "OLD")
    r = api.post(
        f"/api/imports/{batch['id']}/commit",
        json={"rows": {str(old_row["row"]): {"include": False}}},
    )
    assert r.status_code == 200 and r.json()["result"]["transactions"] == 1


# ------------------------------------------------------------------ reconciliation


def test_reconcile_a_statement(api):
    bank = account(api)  # the opening balance is entered as cleared
    a = spend(api, bank, "100", "2026-01-05")
    b = spend(api, bank, "50", "2026-01-10")
    salary = ids(api)["Salary"]["id"]
    c = api.post(
        "/api/transactions",
        json={
            "date": "2026-01-25",
            "payee": "ACME",
            "postings": [
                {"account_id": bank, "amount": "2000"},
                {"account_id": salary, "amount": "-2000"},
            ],
        },
    ).json()
    d = spend(api, bank, "30", "2026-02-02")
    r = api.post(
        "/api/reconciliations",
        json={"account_id": bank, "statement_date": "2026-01-31", "statement_balance": "2850"},
    )
    assert r.status_code == 201, r.text
    rec = r.json()
    assert (rec["opening_balance"], rec["cleared_balance"], rec["difference"]) == (
        "0.00",
        "1000.00",
        "1850.00",
    )
    assert [x["after_statement"] for x in rec["rows"]] == [False, False, False, False, True]
    assert api.post(f"/api/reconciliations/{rec['id']}/finish", json={}).status_code == 409
    for t in (a, b, c):
        pid = next(p["id"] for p in t["postings"] if p["account_id"] == bank)
        api.put(f"/api/postings/{pid}/cleared", json={"cleared": "C"})
    rec = api.get(f"/api/reconciliations/{rec['id']}").json()
    assert rec["difference"] == "0.00"
    r = api.post(f"/api/reconciliations/{rec['id']}/finish", json={})
    assert r.status_code == 200 and r.json()["status"] == "FINISHED"
    reg = api.get(f"/api/accounts/{bank}/register").json()["rows"]
    assert [x["cleared"] for x in reg] == ["U", "R", "R", "R", "R"]
    # Reconciled lines are locked against changes to amount or date.
    assert api.delete(f"/api/transactions/{a['id']}").status_code == 409

    # February's statement shows 2,810: ten ringgit we never recorded.
    r = api.post(
        "/api/reconciliations",
        json={"account_id": bank, "statement_date": "2026-01-15", "statement_balance": "0"},
    )
    assert r.status_code == 400  # before the last reconciled statement
    rec = api.post(
        "/api/reconciliations",
        json={"account_id": bank, "statement_date": "2026-02-28", "statement_balance": "2810"},
    ).json()
    assert rec["opening_balance"] == "2850.00"
    pid = next(p["id"] for p in d["postings"] if p["account_id"] == bank)
    api.put(f"/api/postings/{pid}/cleared", json={"cleared": "C"})
    assert api.get(f"/api/reconciliations/{rec['id']}").json()["difference"] == "-10.00"
    r = api.post(f"/api/reconciliations/{rec['id']}/finish", json={"adjust": True})
    assert r.status_code == 200, r.text
    assert ids(api)["Maybank"]["balance"] == "2810.00"
    assert ids(api)["Uncategorised"]["balance"] == "10.00"
    hist = api.get(f"/api/accounts/{bank}/reconciliations").json()
    assert [h["statement_date"] for h in hist["history"]] == ["2026-02-28", "2026-01-31"]
    assert hist["history"][0]["adjustment_txn_id"]
    # Undo the last one: its lines go back to cleared.
    assert api.post(f"/api/accounts/{bank}/reconciliations/undo-last").status_code == 200
    reg = api.get(f"/api/accounts/{bank}/register").json()["rows"]
    assert [x["cleared"] for x in reg][:2] == ["C", "C"]
    # Cancelling one in progress leaves the ticks alone.
    rec = api.post(
        "/api/reconciliations",
        json={"account_id": bank, "statement_date": "2026-02-28", "statement_balance": "2810"},
    ).json()
    assert api.delete(f"/api/reconciliations/{rec['id']}").status_code == 204


# ------------------------------------------------------------------ data check


def test_data_check(api):
    bank = account(api)
    spend(api, bank, "12.50", "2026-03-03", payee="Kedai", category="Uncategorised")
    spend(api, bank, "8", "2026-03-04", payee="Tesco")
    spend(api, bank, "8", "2026-03-04", payee="Tesco")
    spend(api, bank, "1", "2062-03-04", payee="Typo year")
    r = api.get("/api/data-check").json()
    assert r["summary"]["unbalanced"] == 0
    assert r["uncategorised"]["count"] == 1 and r["uncategorised"]["recent"][0]["amount"] == "12.50"
    assert r["uncategorised"]["recent"][0]["account"] == "Maybank"
    assert len(r["duplicates"]) == 1 and r["duplicates"][0]["count"] == 2
    assert r["reconciliation"][0]["account"] == "Maybank"
    assert r["reconciliation"][0]["last_reconciled"] is None
    assert len(r["future"]) == 1
    assert r["issues"] == 1 + 1 + 1 + 1


# ------------------------------------------------------------------ schedules


def test_month_end_anchoring():
    assert advance(date(2026, 1, 31), "MONTHLY", 31) == date(2026, 2, 28)
    assert advance(date(2026, 2, 28), "MONTHLY", 31) == date(2026, 3, 31)
    assert advance(date(2024, 1, 31), "MONTHLY", 31) == date(2024, 2, 29)
    assert advance(date(2026, 11, 15), "QUARTERLY", 15) == date(2027, 2, 15)
    assert advance(date(2026, 1, 1), "FORTNIGHTLY", 1) == date(2026, 1, 15)
    assert advance(date(2026, 3, 1), "YEARLY", 1) == date(2027, 3, 1)


def schedule(api, bank, **extra):
    cat = ids(api)["Housing : Rent"]["id"]
    body = {
        "name": "Rent",
        "frequency": "MONTHLY",
        "next_date": "2026-01-31",
        "template": {
            "payee": "Landlord",
            "postings": [
                {"account_id": bank, "amount": "-1800"},
                {"account_id": cat, "amount": "1800"},
            ],
        },
        **extra,
    }
    r = api.post("/api/schedules", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_schedules(api):
    bank = account(api)
    s = schedule(api, bank)
    assert (s["account"], s["counterpart"], s["amount"]) == ("Maybank", "Housing : Rent", "-1800")
    r = api.post(f"/api/schedules/{s['id']}/post").json()
    assert r["date"] == "2026-01-31"
    assert api.get("/api/schedules").json()[0]["next_date"] == "2026-02-28"
    api.post(f"/api/schedules/{s['id']}/skip")
    assert api.get("/api/schedules").json()[0]["next_date"] == "2026-03-31"
    up = api.get("/api/schedules/upcoming", params={"days": 60}).json()
    assert [(u["date"], u["status"]) for u in up] == [
        ("2026-03-31", "overdue"),
        ("2026-04-30", "upcoming"),
        ("2026-05-31", "upcoming"),
    ]
    # Bad template: doesn't balance.
    bad = api.post(
        "/api/schedules",
        json={
            "name": "x",
            "frequency": "MONTHLY",
            "next_date": "2026-05-01",
            "template": {
                "postings": [
                    {"account_id": bank, "amount": "-1"},
                    {"account_id": bank, "amount": "2"},
                ]
            },
        },
    )
    assert bad.status_code == 400


def test_automatic_schedules_catch_up_and_end(api):
    bank = account(api)
    s = schedule(api, bank, auto_post=True, end_date="2026-03-31")
    r = api.post("/api/schedules/run-due").json()
    assert [p["date"] for p in r["posted"]] == ["2026-01-31", "2026-02-28", "2026-03-31"]
    assert ids(api)["Maybank"]["balance"] == str(1000 - 3 * 1800) + ".00"
    row = api.get("/api/schedules").json()[0]
    assert row["is_active"] is False and row["last_posted"] == "2026-03-31"
    assert api.post("/api/schedules/run-due").json()["posted"] == []  # nothing twice
    assert api.post(f"/api/schedules/{s['id']}/post").status_code == 409


def test_schedule_from_an_existing_transaction(api):
    bank = account(api)
    t = spend(api, bank, "149", "2026-03-05", payee="Unifi", category="Utilities : Internet")
    r = api.post(
        "/api/schedules",
        json={
            "name": "Unifi",
            "frequency": "MONTHLY",
            "next_date": "2026-04-05",
            "from_txn_id": t["id"],
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["counterpart"] == "Utilities : Internet"
    assert api.post(f"/api/schedules/{r.json()['id']}/post").json()["date"] == "2026-04-05"


def test_controls_require_sign_in(client):
    assert client.get("/api/data-check").status_code == 401
    assert client.get("/api/schedules").status_code == 401
    assert client.get("/api/settings/lock").status_code == 401


def test_backup_status_shows_in_system_status_and_data_check(api, tmp_path, monkeypatch):
    import json
    from datetime import UTC, datetime, timedelta

    from app.config import get_settings

    status = tmp_path / "status.json"
    monkeypatch.setattr(get_settings(), "backup_status_file", str(status))
    r = api.get("/api/system/status").json()
    assert r["backup"] is None and r["transactions"] == 0 and r["database_bytes"] > 0
    assert "backup" not in [k for k, v in api.get("/api/data-check").json()["summary"].items() if v]

    def write(hours_ago, result="ok", offsite="ok"):
        when = (datetime.now(UTC) - timedelta(hours=hours_ago)).isoformat()
        status.write_text(
            json.dumps(
                {
                    "time": when,
                    "result": result,
                    "file": "f.dump",
                    "size": 1234,
                    "offsite": offsite,
                    "message": "",
                }
            )
        )

    write(3)
    b = api.get("/api/system/status").json()["backup"]
    assert b["ok"] and b["offsite"] == "ok" and b["size"] == 1234
    write(50)
    assert "No backup for 50 hours" in api.get("/api/system/status").json()["backup"]["problem"]
    write(2, offsite="failed")
    d = api.get("/api/data-check").json()
    assert d["summary"]["backup"] == 1 and "off-site copy failed" in d["backup"]["problem"]
    write(2, offsite="off")
    assert "only on the server" in api.get("/api/system/status").json()["backup"]["problem"]
    write(2, result="failed")
    assert api.get("/api/system/status").json()["backup"]["problem"] == "The last backup failed."
