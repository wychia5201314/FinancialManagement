"""Reminders and alerts.

Every few minutes the server checks for things worth telling you, records each one
once (a notification), and sends it to your phone (Web Push to the installed app)
and/or by email, outside quiet hours. Everything also stays in the app's bell.

What it checks (each can be turned off, with its own threshold):
- bills coming due: scheduled transactions and loan instalments, and recurring charges
  found in your history;
- budgets: a category passing 90% and 100% of this month's budget;
- spending: a single payment above an amount, or far above what that payee usually
  costs; a subscription's price going up;
- low balance: a bank account below an amount;
- the system: a failed or missing backup, prices that couldn't be updated.
"""

import json
import logging
import smtplib
import threading
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from email.message import EmailMessage
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Account, Notification, Payee, Posting, PushSubscription, Txn
from app.models.control import AppSetting
from app.services import budget, control, insights, prices, system
from app.services.ledger import account_balances

log = logging.getLogger(__name__)
KEY = "alerts"
VAPID_KEY = "vapid"
MYT = prices.MYT

DEFAULTS: dict[str, Any] = {
    "bills": {"on": True, "days": 3},
    "budget": {"on": True, "near": 90},
    "large": {"on": True, "amount": 1000},
    "unusual": {"on": True},
    "price_rise": {"on": True},
    "low_balance": {"on": False, "amount": 500},
    "system": {"on": True},
    "push": True,
    "email": False,
    "quiet": {"from": "22:00", "to": "08:00"},
}


def settings(db: Session) -> dict[str, Any]:
    row = db.get(AppSetting, KEY)
    saved = row.value if row else {}
    out = {k: (dict(v) if isinstance(v, dict) else v) for k, v in DEFAULTS.items()}
    for k, v in saved.items():
        if isinstance(out.get(k), dict) and isinstance(v, dict):
            out[k].update(v)
        else:
            out[k] = v
    return out


def save_settings(db: Session, data: dict[str, Any]) -> dict[str, Any]:
    row = db.get(AppSetting, KEY)
    if row is None:
        db.add(AppSetting(key=KEY, value=data))
    else:
        row.value = data
    db.flush()
    return settings(db)


def email_configured() -> bool:
    s = get_settings()
    return bool(s.smtp_host and s.alert_email_to)


def _money(x: Decimal | str) -> str:
    return f"RM {Decimal(x):,.2f}"


# --------------------------------------------------------------------------- the rules


def _bills(db: Session, today: date, cfg: dict) -> list[dict]:
    out = []
    horizon = int(cfg["days"])
    for u in control.upcoming(db, today, days=horizon):
        d = date.fromisoformat(u["date"])
        if not u["is_next"] or d < today:
            continue
        when = (
            "today"
            if d == today
            else ("tomorrow" if d == today + timedelta(days=1) else f"on {d:%d %b}")
        )
        auto = "will be recorded automatically" if u["auto_post"] else "to pay"
        out.append(
            {
                "kind": "bill",
                "key": f"bill:s{u['id']}:{u['date']}",
                "title": f"{u['name']} due {when}",
                "body": f"{_money(abs(Decimal(u['amount'])))} from {u['account']}, {auto}.",
                "url": "/schedules",
            }
        )
    scheduled = {o["title"].split(" due ")[0].lower() for o in out}
    for s in insights.subscriptions(db, today)["items"]:
        d = date.fromisoformat(s["next_date"])
        if s["status"] != "active" or not (today <= d <= today + timedelta(days=horizon)):
            continue
        if s["scheduled"] or s["payee"].lower() in scheduled:
            continue
        out.append(
            {
                "kind": "bill",
                "key": f"bill:p{s['payee_id']}:{s['next_date']}",
                "title": f"{s['payee']} usually charges about now",
                "body": f"Around {_money(s['typical'])} expected by {d:%d %b} ({s['category']}).",
                "url": "/insights",
            }
        )
    return out


def _budgets(db: Session, today: date, cfg: dict) -> list[dict]:
    out = []
    month = today.replace(day=1)
    view = budget.month_view(db, month)
    near = Decimal(str(cfg["near"]))
    for r in view["rows"]:
        # only categories with a budget of their own (a parent's total repeats its children)
        if r["type"] != "EXPENSE" or r["pct"] is None or Decimal(r["own_budget"]) <= 0:
            continue
        pct = Decimal(str(r["pct"]))
        level = 100 if pct >= 100 else (int(near) if pct >= near else None)
        if level is None:
            continue
        over = level == 100
        out.append(
            {
                "kind": "budget",
                "key": f"budget:{r['category_id']}:{month:%Y-%m}:{level}",
                "title": f"{r['full_name']}: {'over budget' if over else f'{pct:.0f}% of budget'}",
                "body": f"{_money(r['actual'])} spent of {_money(r['available'])} this month"
                + (f", {_money(-Decimal(r['remaining']))} over." if over else "."),
                "url": "/budget",
            }
        )
    return out


def _spending(db: Session, since: datetime, today: date, cfg: dict) -> list[dict]:
    """Payments recorded since the last check: large ones, and unusual ones."""
    out = []
    money = select(Account.id).where(Account.type.in_(("ASSET", "LIABILITY")))
    rows = db.execute(
        select(Txn.id, Txn.txn_date, Payee.name, func.sum(Posting.amount))
        .join(Posting, Posting.txn_id == Txn.id)
        .outerjoin(Payee, Payee.id == Txn.payee_id)
        .join(Account, Account.id == Posting.account_id)
        .where(
            Txn.status == "POSTED",
            Txn.created_at >= since,
            Txn.txn_date >= today - timedelta(days=7),
            Account.type == "EXPENSE",
            Posting.amount > 0,
            Txn.id.in_(select(Posting.txn_id).where(Posting.account_id.in_(money))),
        )
        .group_by(Txn.id, Txn.txn_date, Payee.name)
    ).all()
    large = Decimal(str(cfg["large"]["amount"]))
    for tid, d, payee, amount in rows:
        name = payee or "(no payee)"
        if cfg["large"]["on"] and amount >= large:
            out.append(
                {
                    "kind": "spending",
                    "key": f"large:{tid}",
                    "title": f"Large payment: {_money(amount)}",
                    "body": f"{name} on {d:%d %b}.",
                    "url": "/insights",
                }
            )
            continue
        if cfg["unusual"]["on"] and payee:
            hist = db.scalars(
                select(Posting.amount)
                .join(Txn)
                .join(Account, Account.id == Posting.account_id)
                .join(Payee, Payee.id == Txn.payee_id)
                .where(
                    Payee.name == payee,
                    Account.type == "EXPENSE",
                    Posting.amount > 0,
                    Txn.status == "POSTED",
                    Txn.id != tid,
                    Txn.txn_date >= today - timedelta(days=365),
                )
            ).all()
            if len(hist) >= 3:
                usual = sorted(hist)[len(hist) // 2]
                if amount >= usual * 3 and amount - usual >= 100:
                    out.append(
                        {
                            "kind": "spending",
                            "key": f"unusual:{tid}",
                            "title": f"Unusual: {_money(amount)} at {name}",
                            "body": f"Usually about {_money(usual)} there.",
                            "url": "/insights",
                        }
                    )
    return out


def _price_rises(db: Session, today: date) -> list[dict]:
    out = []
    for s in insights.subscriptions(db, today)["items"]:
        r = s["price_rise"]
        if s["status"] == "active" and r:
            out.append(
                {
                    "kind": "price",
                    "key": f"rise:{s['payee_id']}:{r['to']}",
                    "title": f"{s['payee']} went up {r['pct']}%",
                    "body": f"From {_money(r['from'])} to {_money(r['to'])}: "
                    f"about {_money((Decimal(r['to']) - Decimal(r['from'])) * 12)} more a year.",
                    "url": "/insights",
                }
            )
    return out


def _low_balance(db: Session, today: date, cfg: dict) -> list[dict]:
    out = []
    floor = Decimal(str(cfg["amount"]))
    balances = account_balances(db)
    week = today.isocalendar()
    for a in db.scalars(
        select(Account).where(
            Account.type == "ASSET",
            Account.subtype.in_(("CHECKING", "SAVINGS")),
            Account.currency == "MYR",
            ~Account.is_closed,
        )
    ):
        bal = balances[a.id].balance if a.id in balances else Decimal(0)
        if bal < floor:
            out.append(
                {
                    "kind": "balance",
                    "key": f"low:{a.id}:{week.year}-{week.week}",
                    "title": f"{a.name} is low: {_money(bal)}",
                    "body": f"Below your {_money(floor)} alert level.",
                    "url": f"/accounts/{a.id}",
                }
            )
    return out


def _system(db: Session, today: date) -> list[dict]:
    out = []
    b = system.backup_status()
    if b and not b.get("ok", True):
        out.append(
            {
                "kind": "system",
                "key": f"backup:{(b.get('problem') or '')[:40]}:{today.isocalendar().week}",
                "title": "Backups need attention",
                "body": b.get("problem") or "The last backup didn't finish.",
                "url": "/settings",
            }
        )
    p = prices.last_status(db)
    if p and p.get("result") in ("failed", "partial") and p.get("failed"):
        names = ", ".join(f["symbol"] for f in p["failed"][:5])
        out.append(
            {
                "kind": "system",
                "key": f"prices:{p.get('time', '')[:10]}:{p.get('result')}",
                "title": "Some prices couldn't be updated",
                "body": f"{names}. Check their quote symbols on the Investments page.",
                "url": "/investments",
            }
        )
    return out


def find(db: Session, now: datetime, since: datetime) -> list[dict]:
    cfg = settings(db)
    today = now.astimezone(MYT).date()
    found: list[dict] = []
    if cfg["bills"]["on"]:
        found += _bills(db, today, cfg["bills"])
    if cfg["budget"]["on"]:
        found += _budgets(db, today, cfg["budget"])
    if cfg["large"]["on"] or cfg["unusual"]["on"]:
        found += _spending(db, since, today, cfg)
    if cfg["price_rise"]["on"]:
        found += _price_rises(db, today)
    if cfg["low_balance"]["on"]:
        found += _low_balance(db, today, cfg["low_balance"])
    if cfg["system"]["on"]:
        found += _system(db, today)
    return found


# --------------------------------------------------------------------------- delivery


def vapid(db: Session) -> dict[str, str]:
    """This server's Web Push key pair, made the first time it is needed."""
    row = db.get(AppSetting, VAPID_KEY)
    if row is None:
        import base64

        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec

        key = ec.generate_private_key(ec.SECP256R1())
        private_pem = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode()
        public = key.public_key().public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
        )
        row = AppSetting(
            key=VAPID_KEY,
            value={
                "private_pem": private_pem,
                "public": base64.urlsafe_b64encode(public).rstrip(b"=").decode(),
            },
        )
        db.add(row)
        db.flush()
    return row.value


def _quiet(now: datetime, cfg: dict) -> bool:
    q = cfg.get("quiet") or {}
    if not q.get("from") or not q.get("to"):
        return False
    t = now.astimezone(MYT).strftime("%H:%M")
    a, b = q["from"], q["to"]
    return (a <= t or t < b) if a > b else (a <= t < b)


def send_push(sub: PushSubscription, payload: dict, keys: dict) -> None:
    from pywebpush import webpush

    webpush(
        subscription_info={"endpoint": sub.endpoint, "keys": sub.keys},
        data=json.dumps(payload),
        vapid_private_key=keys["private_pem"],
        vapid_claims={"sub": get_settings().alert_contact},
        ttl=24 * 3600,
        timeout=15,
    )


def send_email(subject: str, body: str) -> None:
    s = get_settings()
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = s.smtp_from or s.smtp_user or s.alert_email_to
    msg["To"] = s.alert_email_to
    msg.set_content(body)
    with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20) as smtp:
        if s.smtp_starttls:
            smtp.starttls()
        if s.smtp_user:
            smtp.login(s.smtp_user, s.smtp_password)
        smtp.send_message(msg)


push_sender: Callable[[PushSubscription, dict, dict], None] = send_push
email_sender: Callable[[str, str], None] = send_email


def deliver(db: Session, items: list[Notification], now: datetime, force: bool = False) -> None:
    if not items:
        return
    cfg = settings(db)
    if _quiet(now, cfg) and not force:
        return  # kept in the app; the next check outside quiet hours sends them
    if cfg["push"]:
        subs = list(db.scalars(select(PushSubscription)))
        keys = vapid(db) if subs else {}
        for n in items:
            sent, errors = 0, []
            for sub in subs:
                try:
                    push_sender(sub, {"title": n.title, "body": n.body, "url": n.url or "/"}, keys)
                    sub.last_ok = now
                    sent += 1
                except Exception as e:  # a device that unsubscribed: forget it
                    status = getattr(getattr(e, "response", None), "status_code", None)
                    if status in (404, 410):
                        db.delete(sub)
                    errors.append(str(e)[:200])
            n.delivery = {**(n.delivery or {}), "push": sent, "push_errors": errors or None}
    if cfg["email"] and email_configured():
        subject = items[0].title if len(items) == 1 else f"{len(items)} alerts from your finances"
        body = "\n\n".join(f"{n.title}\n{n.body}" for n in items)
        try:
            email_sender(subject, body)
            for n in items:
                n.delivery = {**(n.delivery or {}), "email": True}
        except Exception as e:
            log.warning("alert email failed: %s", e)
            for n in items:
                n.delivery = {**(n.delivery or {}), "email": str(e)[:200]}
    for n in items:
        n.delivery = {**(n.delivery or {}), "sent_at": now.isoformat(timespec="seconds")}
    db.flush()


def check(db: Session, now: datetime | None = None) -> list[Notification]:
    """Record what is new, and send what hasn't been sent yet. The caller commits."""
    now = now or datetime.now(UTC)
    state = db.get(AppSetting, "alerts_state")
    since = (
        datetime.fromisoformat(state.value["last_check"])
        if state and state.value.get("last_check")
        else now - timedelta(hours=24)
    )
    new = []
    for item in find(db, now, since):
        if db.scalar(select(Notification.id).where(Notification.key == item["key"])):
            continue
        n = Notification(**item)
        try:
            with db.begin_nested():
                db.add(n)
        except IntegrityError:
            continue
        new.append(n)
    # anything recorded during quiet hours goes out now (when no longer quiet)
    unsent = list(
        db.scalars(
            select(Notification).where(
                Notification.delivery.is_(None),
                Notification.created_at >= now - timedelta(days=7),
            )
        )
    )
    deliver(db, unsent, now)
    if state is None:
        db.add(AppSetting(key="alerts_state", value={"last_check": now.isoformat()}))
    else:
        state.value = {"last_check": now.isoformat()}
    db.flush()
    return new


def notification_out(n: Notification) -> dict[str, Any]:
    return {
        "id": n.id,
        "kind": n.kind,
        "title": n.title,
        "body": n.body,
        "url": n.url,
        "created_at": n.created_at.isoformat() if n.created_at else None,
        "read": n.read_at is not None,
    }


# --------------------------------------------------------------------------- the schedule


class AlertScheduler:
    def __init__(self, minutes: int, session_factory: Callable[[], Session]):
        self.minutes = minutes
        self.session_factory = session_factory
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._loop, name="alerts", daemon=True)

    def start(self) -> None:
        self.thread.start()

    def shutdown(self) -> None:
        self.stop.set()

    def _loop(self) -> None:
        if self.stop.wait(60):
            return
        while not self.stop.is_set():
            try:
                with self.session_factory() as db:
                    check(db)
                    db.commit()
            except Exception:
                log.exception("alert check failed")
            if self.stop.wait(self.minutes * 60):
                return
