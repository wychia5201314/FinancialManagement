"""Reminders and alerts: what is noticed, sent once, outside quiet hours."""

from datetime import UTC, datetime

import pytest

from app.services import alerts
from app.services.prices import MYT
from tests.helpers import enrol, make_user
from tests.test_budget import set_budget
from tests.test_ledger import cat, new_account
from tests.test_reports import post

MORNING = datetime(2026, 12, 15, 9, 0, tzinfo=MYT)
NIGHT = datetime(2026, 12, 15, 23, 30, tzinfo=MYT)


@pytest.fixture
def api(client, db, monkeypatch):
    make_user(db)
    enrol(client, db)
    sent = {"push": [], "email": []}
    monkeypatch.setattr(
        alerts, "push_sender", lambda sub, payload, keys: sent["push"].append(payload)
    )
    monkeypatch.setattr(alerts, "email_sender", lambda s, b: sent["email"].append((s, b)))
    client.sent = sent
    return client


def setup_book(api):
    bank = new_account(api, "Maybank", opening="2000", when="2026-01-01")["id"]
    groc, rent = cat(api, "Food : Groceries"), cat(api, "Housing : Rent")
    r = api.post(
        "/api/schedules",
        json={
            "name": "Rent",
            "frequency": "MONTHLY",
            "next_date": "2026-12-17",
            "template": {
                "payee": "Landlord",
                "postings": [
                    {"account_id": bank, "amount": "-1800"},
                    {"account_id": rent, "amount": "1800"},
                ],
            },
        },
    )
    assert r.status_code == 201, r.text
    set_budget(api, [(groc, "2026-12", "1000")])
    post(api, "2026-12-10", [(bank, "-950"), (groc, "950")], "Aeon")
    return bank, groc


def test_alerts_found_once_and_sent(api, db):
    bank, groc = setup_book(api)
    s = api.get("/api/alerts/settings").json()
    s["low_balance"] = {"on": True, "amount": 2000}
    assert api.put("/api/alerts/settings", json=s).status_code == 200
    api.post(
        "/api/alerts/push-subscriptions",
        json={
            "endpoint": "https://push.example/abc",
            "keys": {"p256dh": "x", "auth": "y"},
            "label": "Phone",
        },
    )
    new = alerts.check(db, MORNING)
    db.commit()
    titles = sorted(n.title for n in new)
    assert "Rent due on 17 Dec" in titles
    assert "Food : Groceries: 95% of budget" in titles
    assert any(t.startswith("Maybank is low") for t in titles)
    assert len(api.sent["push"]) == len(new)  # each sent to the phone
    assert api.sent["push"][0]["url"].startswith("/")
    # nothing new the second time
    assert alerts.check(db, MORNING) == []
    # going over budget is a new alert
    post(api, "2026-12-14", [(bank, "-100"), (groc, "100")], "Aeon")
    again = alerts.check(db, MORNING)
    db.commit()
    assert [n.title for n in again] == ["Food : Groceries: over budget"]
    n = api.get("/api/notifications").json()
    assert n["unread"] == len(new) + 1
    api.post("/api/notifications/read")
    assert api.get("/api/notifications").json()["unread"] == 0


def test_large_payment_and_quiet_hours(api, db, monkeypatch):
    bank, groc = setup_book(api)
    alerts.check(db, MORNING)
    db.commit()
    api.sent["push"].clear()
    api.post(
        "/api/alerts/push-subscriptions",
        json={"endpoint": "https://push.example/abc", "keys": {"p256dh": "x", "auth": "y"}},
    )
    from app.models.control import AppSetting

    # the clock in these tests is ahead of when the rows are really created
    db.get(AppSetting, "alerts_state").value = {"last_check": "2026-01-01T00:00:00+00:00"}
    db.commit()
    tv = api.post("/api/accounts", json={"name": "Electronics", "type": "EXPENSE"}).json()["id"]
    post(api, "2026-12-15", [(bank, "-3200"), (tv, "3200")], "Harvey Norman")
    late = alerts.check(db, NIGHT)
    db.commit()
    assert [n.title for n in late] == ["Large payment: RM 3,200.00"]
    assert api.sent["push"] == []  # quiet hours: kept for the morning
    alerts.check(db, datetime(2026, 12, 16, 8, 30, tzinfo=MYT))
    assert [p["title"] for p in api.sent["push"]] == ["Large payment: RM 3,200.00"]


def test_email_and_test_alert(api, db, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "smtp_host", "smtp.example")
    monkeypatch.setattr(get_settings(), "alert_email_to", "me@example.com")
    s = api.get("/api/alerts/settings").json()
    assert s["email_configured"] is True
    s["email"] = True
    api.put("/api/alerts/settings", json=s)
    r = api.post("/api/alerts/test").json()
    assert r["delivery"]["email"] is True
    assert api.sent["email"][0][0] == "Test alert"
    key = api.get("/api/alerts/push-key").json()["key"]
    assert len(key) > 80  # an uncompressed P-256 public key, base64url


def test_quiet_hours_window():
    cfg = {"quiet": {"from": "22:00", "to": "08:00"}}
    assert alerts._quiet(NIGHT, cfg)
    assert not alerts._quiet(MORNING, cfg)
    assert alerts._quiet(datetime(2026, 12, 15, 23, 0, tzinfo=UTC), cfg)  # 07:00 in Malaysia
    assert not alerts._quiet(datetime(2026, 12, 16, 1, 0, tzinfo=UTC), cfg)  # 09:00
