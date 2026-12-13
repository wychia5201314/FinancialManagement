"""Commute: SimplyGo / EZ-Link card trips, read from screenshots of the app's history.

SimplyGo has no export or public interface, so the history screens are read with the
same on-server OCR as receipts. A history screen is a list grouped by day; each entry
has the mode (Bus 190, MRT, LRT), the stops, a time and the fare, and top-ups show as
money added. The reader is deliberately tolerant of layout: it finds day headings,
entries (a mode or top-up word, or a fare), and in each entry the fare, time and route.

What was read is shown for checking before anything is recorded. Fares go into the
card's account (in SGD, at the day's exchange rate) as one transaction a day (or one
per trip); top-ups are transfers from the account you top up from. Every trip is
fingerprinted, so uploading the same screen again records nothing twice.
"""

import hashlib
import re
from collections import defaultdict
from datetime import date, time, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Account, CommuteTrip, Posting, Txn
from app.models.control import AppSetting
from app.schemas.ledger import PostingIn, TxnIn
from app.services import receipts
from app.services.invest import fx_rate
from app.services.ledger import LedgerError, account_balances, create_txn, full_names

KEY = "commute"
CENT = Decimal("0.01")
MONTHS = {
    m: i
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1
    )
}
DATE_RE = re.compile(
    r"(?:(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*,?\s+)?(\d{1,2})\s+([A-Za-z]{3,9})\.?,?\s*(\d{4})?",
    re.I,
)
NUM_DATE_RE = re.compile(r"(?<!\d)(\d{1,2})/(\d{1,2})/(\d{2,4})(?!\d)")
RELATIVE_RE = re.compile(r"^\s*(today|yesterday)\b", re.I)
MONEY_RE = re.compile(r"([+-])?\s?(?:S\$|SGD\s?|\$)\s?(\d{1,4}(?:,\d{3})*\.\d{2})")
TIME_RE = re.compile(r"(?<!\d)(\d{1,2})[:.](\d{2})\s*([AaPp]\.?[Mm]\.?)?(?!\d)")
MODE_RE = re.compile(r"\b(bus\s*(?:service\s*)?[0-9]{1,3}[a-z]?|bus|mrt|lrt|train|rail)\b", re.I)
TOPUP_RE = re.compile(r"top[\s-]?up|reload|add(?:ed)?\s+value|auto[\s-]?top", re.I)
BALANCE_RE = re.compile(r"(?:card\s+)?balance|stored\s+value", re.I)
ROUTE_RE = re.compile(r"\s(?:>|→|->|–|—| to |\bto\b)\s|[>→]")


def settings(db: Session) -> dict[str, Any]:
    row = db.get(AppSetting, KEY)
    return {
        "card_account_id": None,
        "fare_category_id": None,
        "topup_account_id": None,
        "group": "day",
        **(row.value if row else {}),
    }


def save_settings(db: Session, data: dict[str, Any]) -> dict[str, Any]:
    card = db.get(Account, data["card_account_id"]) if data.get("card_account_id") else None
    if card is None or card.type != "ASSET":
        raise LedgerError("Choose the account for your SimplyGo card.")
    cat = db.get(Account, data["fare_category_id"]) if data.get("fare_category_id") else None
    if cat is None or cat.type != "EXPENSE":
        raise LedgerError("Choose the expense category for fares.")
    if data.get("topup_account_id"):
        top = db.get(Account, data["topup_account_id"])
        if top is None or top.type not in ("ASSET", "LIABILITY") or top.id == card.id:
            raise LedgerError("Choose the bank or card account you top up from.")
    row = db.get(AppSetting, KEY)
    if row is None:
        db.add(AppSetting(key=KEY, value=data))
    else:
        row.value = data
    db.flush()
    return settings(db)


# --------------------------------------------------------------------------- reading


def _parse_date(line: str, today: date) -> date | None:
    m = RELATIVE_RE.match(line)
    if m:
        return today if m[1].lower() == "today" else today - timedelta(days=1)
    m = NUM_DATE_RE.search(line)
    if m:
        y = int(m[3]) + (2000 if len(m[3]) == 2 else 0)
        try:
            return date(y, int(m[2]), int(m[1]))
        except ValueError:
            return None
    m = DATE_RE.search(line)
    if m:
        month = MONTHS.get(m[2][:3].lower())
        if not month:
            return None
        year = int(m[3]) if m[3] else today.year
        try:
            d = date(year, month, int(m[1]))
        except ValueError:
            return None
        if not m[3] and d > today:  # "28 Dec" seen in January
            d = date(year - 1, month, int(m[1]))
        return d
    return None


def _time(text: str) -> time | None:
    m = TIME_RE.search(MONEY_RE.sub(" ", text))  # "$1.28" is a fare, not a time
    if not m:
        return None
    h, mi, ap = int(m[1]), int(m[2]), (m[3] or "").lower().replace(".", "")
    if ap == "pm" and h < 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    return time(h, mi) if h < 24 and mi < 60 else None


def _is_heading(line: str) -> bool:
    """A day heading: a date and little else (no fare on the line)."""
    return not MONEY_RE.search(line) and not MODE_RE.search(line) and len(line) < 40


def parse_text(text: str, today: date) -> dict[str, Any]:
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln]
    entries: list[dict[str, Any]] = []
    balance = None
    current: date | None = None
    block: list[str] = []

    def close() -> None:
        nonlocal block
        if block:
            entries.append({"date": current, "lines": block})
        block = []

    for ln in lines:
        if BALANCE_RE.search(ln) and MONEY_RE.search(ln):
            close()
            balance = Decimal(MONEY_RE.search(ln)[2].replace(",", ""))
            continue
        d = _parse_date(ln, today)
        if d and _is_heading(ln):
            close()
            current = d
            continue
        starts = MODE_RE.search(ln) or TOPUP_RE.search(ln)
        has_money = bool(MONEY_RE.search(ln))
        if starts and block and any(MONEY_RE.search(b) for b in block):
            close()
        block.append(ln)
        if has_money and not starts and len(block) > 1 and MODE_RE.search(block[0]) is None:
            # a layout without mode words: each fare ends an entry
            close()
    close()

    trips = []
    for e in entries:
        joined = " ".join(e["lines"])
        money = MONEY_RE.search(joined)
        if not money or e["date"] is None:
            continue
        amount = Decimal(money[2].replace(",", ""))
        topup = bool(TOPUP_RE.search(joined)) or money[1] == "+"
        mode_m = MODE_RE.search(joined)
        mode = None
        if mode_m and not topup:
            mode = re.sub(r"\s+", " ", mode_m[1]).strip()
            mode = mode.upper() if mode.lower() in ("mrt", "lrt") else mode.title()
            mode = re.sub(r"(?i)bus service", "Bus", mode)
        route = None
        for ln in e["lines"]:
            body = TIME_RE.sub("", MONEY_RE.sub("", ln)).strip(" ,-")
            if ROUTE_RE.search(f" {body} ") and len(body) > 4:
                route = re.sub(r"\s*(?:->|→)\s*", " > ", body)
                route = re.sub(r"(?i)^(bus\s*\d+[a-z]?|mrt|lrt)\s*", "", route).strip()
                break
        trips.append(
            {
                "kind": "TOPUP" if topup else "FARE",
                "date": e["date"].isoformat(),
                "time": t.strftime("%H:%M") if (t := _time(joined)) else None,
                "mode": mode,
                "route": route,
                "amount": str(amount.quantize(CENT)),
            }
        )
    return {"trips": trips, "balance": str(balance) if balance is not None else None}


def trip_ref(t: dict[str, Any]) -> str:
    key = "|".join(
        str(t.get(k) or "").lower() for k in ("kind", "date", "time", "mode", "route", "amount")
    )
    return hashlib.sha256(f"simplygo|{key}".encode()).hexdigest()[:40]


def read_screens(db: Session, images: list[tuple[str, bytes]], today: date) -> dict[str, Any]:
    trips: list[dict[str, Any]] = []
    balance = None
    problems = []
    for name, data in images:
        kind = receipts.sniff(data)
        if kind == "application/pdf":
            problems.append(f"{name}: send screenshots (images), not PDFs.")
            continue
        text = receipts.ocr_image(data, psm=4)
        found = parse_text(text, today)
        if not found["trips"]:
            found = parse_text(receipts.ocr_image(data, psm=6), today)
        if not found["trips"]:
            problems.append(f"{name}: no trips found. Is it the SimplyGo history screen?")
        trips += found["trips"]
        balance = found["balance"] or balance
    # the same trip on two overlapping screenshots counts once
    seen: set[str] = set()
    unique = []
    for t in trips:
        t["ref"] = trip_ref(t)
        if t["ref"] in seen:
            continue
        seen.add(t["ref"])
        unique.append(t)
    known = set(
        db.scalars(select(CommuteTrip.ref).where(CommuteTrip.ref.in_([t["ref"] for t in unique])))
    )
    for t in unique:
        t["recorded"] = t["ref"] in known
    unique.sort(key=lambda t: (t["date"], t["time"] or ""))
    s = settings(db)
    ledger_balance = None
    if s["card_account_id"]:
        b = account_balances(db).get(s["card_account_id"])
        ledger_balance = str(b.native.quantize(CENT)) if b else "0.00"
    return {
        "trips": unique,
        "balance": balance,
        "ledger_balance": ledger_balance,
        "problems": problems,
    }


# --------------------------------------------------------------------------- recording


def _posting(db: Session, account: Account, native: Decimal, on: date) -> PostingIn:
    if account.currency == "MYR":
        return PostingIn(account_id=account.id, amount=native)
    rate = fx_rate(db, account.currency, on)
    if rate is None:
        raise LedgerError(
            f"There is no {account.currency} exchange rate for {on:%d %b %Y}. Press Update now "
            "on the Investments page, or add the rate under Exchange rates."
        )
    return PostingIn(account_id=account.id, amount=(native * rate).quantize(CENT), fx_amount=native)


def record(db: Session, trips: list[dict[str, Any]], user_id: int) -> dict[str, Any]:
    s = settings(db)
    card = db.get(Account, s["card_account_id"]) if s["card_account_id"] else None
    cat = db.get(Account, s["fare_category_id"]) if s["fare_category_id"] else None
    if card is None or cat is None:
        raise LedgerError("Set up the SimplyGo card account and fare category first.")
    top_from = db.get(Account, s["topup_account_id"]) if s["topup_account_id"] else None
    new = [
        t
        for t in trips
        if not db.scalar(select(CommuteTrip.id).where(CommuteTrip.ref == trip_ref(t)))
    ]
    fares = [t for t in new if t["kind"] == "FARE"]
    topups = [t for t in new if t["kind"] == "TOPUP"]
    if topups and top_from is None:
        raise LedgerError("Choose the account you top up from, to record the top-ups.")
    groups: dict[Any, list[dict]] = defaultdict(list)
    for t in fares:
        groups[t["date"] if s["group"] == "day" else trip_ref(t)].append(t)
    created = 0
    for items in groups.values():
        on = date.fromisoformat(items[0]["date"])
        total = sum((Decimal(t["amount"]) for t in items), Decimal(0))
        card_p = _posting(db, card, -total, on)
        detail = "; ".join(
            " ".join(x for x in (t.get("time"), t.get("mode"), t.get("route")) if x) or "trip"
            for t in items
        )
        txn = create_txn(
            db,
            TxnIn(
                date=on,
                payee="SimplyGo",
                memo=f"{len(items)} trip{'s' if len(items) > 1 else ''}: {detail}"[:1000],
                postings=[card_p, PostingIn(account_id=cat.id, amount=-card_p.amount)],
            ),
            user_id,
        )
        _keep(db, txn.id, items)
        created += 1
    for t in topups:
        on = date.fromisoformat(t["date"])
        amt = Decimal(t["amount"])
        card_p = _posting(db, card, amt, on)
        if top_from.currency == card.currency and top_from.currency != "MYR":
            src = _posting(db, top_from, -amt, on)
        elif top_from.currency == "MYR":
            src = PostingIn(account_id=top_from.id, amount=-card_p.amount)
        else:
            raise LedgerError("Top up from a ringgit account or one in the card's currency.")
        txn = create_txn(
            db,
            TxnIn(date=on, payee="SimplyGo top-up", memo=t.get("time"), postings=[src, card_p]),
            user_id,
        )
        _keep(db, txn.id, [t])
        created += 1
    db.flush()
    return {
        "fares": len(fares),
        "topups": len(topups),
        "transactions": created,
        "skipped": len(trips) - len(new),
    }


def _keep(db: Session, txn_id: int, items: list[dict]) -> None:
    for t in items:
        db.add(
            CommuteTrip(
                txn_id=txn_id,
                kind=t["kind"],
                trip_date=date.fromisoformat(t["date"]),
                trip_time=time.fromisoformat(t["time"]) if t.get("time") else None,
                mode=(t.get("mode") or None),
                route=(t.get("route") or None),
                amount=Decimal(t["amount"]),
                ref=trip_ref(t),
            )
        )


# --------------------------------------------------------------------------- the report


def report(db: Session, today: date, months: int = 6) -> dict[str, Any]:
    s = settings(db)
    card = db.get(Account, s["card_account_id"]) if s["card_account_id"] else None
    first = date(today.year, today.month, 1)
    for _ in range(months - 1):
        first = date(first.year - (first.month == 1), (first.month - 2) % 12 + 1, 1)
    fares = list(
        db.scalars(
            select(CommuteTrip)
            .join(Txn, Txn.id == CommuteTrip.txn_id)
            .where(
                CommuteTrip.kind == "FARE",
                CommuteTrip.trip_date >= first,
                Txn.status == "POSTED",
            )
            .order_by(CommuteTrip.trip_date, CommuteTrip.trip_time)
        )
    )
    # ringgit per trip, from the transaction it was recorded in
    myr_per_txn = dict(
        db.execute(
            select(Posting.txn_id, func.sum(Posting.amount))
            .join(Account, Account.id == Posting.account_id)
            .where(Posting.txn_id.in_({t.txn_id for t in fares} or {-1}), Account.type == "EXPENSE")
            .group_by(Posting.txn_id)
        ).all()
    )
    native_per_txn: dict[int, Decimal] = defaultdict(Decimal)
    for t in fares:
        native_per_txn[t.txn_id] += t.amount
    by_month: dict[str, dict[str, Any]] = {}
    m = first
    while m <= today:
        by_month[m.strftime("%Y-%m")] = {
            "month": m.strftime("%Y-%m"),
            "trips": 0,
            "cost": Decimal(0),
            "myr": Decimal(0),
        }
        m = date(m.year + (m.month == 12), m.month % 12 + 1, 1)
    modes: dict[str, dict] = defaultdict(lambda: {"trips": 0, "cost": Decimal(0)})
    routes: dict[str, dict] = defaultdict(lambda: {"trips": 0, "cost": Decimal(0)})
    weekdays = [
        {"day": d, "trips": 0, "cost": Decimal(0)}
        for d in ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
    ]
    for t in fares:
        share = (
            Decimal(myr_per_txn.get(t.txn_id, 0)) * t.amount / native_per_txn[t.txn_id]
            if native_per_txn[t.txn_id]
            else Decimal(0)
        )
        row = by_month[t.trip_date.strftime("%Y-%m")]
        row["trips"] += 1
        row["cost"] += t.amount
        row["myr"] += share
        mode = (
            (t.mode or "Other").split(" ")[0]
            if t.mode and t.mode.startswith("Bus")
            else (t.mode or "Other")
        )
        modes[mode]["trips"] += 1
        modes[mode]["cost"] += t.amount
        if t.route:
            routes[t.route]["trips"] += 1
            routes[t.route]["cost"] += t.amount
        w = weekdays[t.trip_date.weekday()]
        w["trips"] += 1
        w["cost"] += t.amount

    def money(d: dict) -> dict:
        return {k: (str(v.quantize(CENT)) if isinstance(v, Decimal) else v) for k, v in d.items()}

    this = by_month[today.strftime("%Y-%m")]
    total_trips = sum(r["trips"] for r in by_month.values())
    total_cost = sum((r["cost"] for r in by_month.values()), Decimal(0))
    balance = None
    if card:
        b = account_balances(db).get(card.id)
        balance = str(b.native.quantize(CENT)) if b else "0.00"
    recent = list(
        db.scalars(
            select(CommuteTrip)
            .order_by(CommuteTrip.trip_date.desc(), CommuteTrip.id.desc())
            .limit(15)
        )
    )
    names = full_names(list(db.scalars(select(Account))))
    return {
        "settings": s,
        "card": {
            "id": card.id,
            "name": names.get(card.id),
            "currency": card.currency,
            "balance": balance,
        }
        if card
        else None,
        "this_month": money(this),
        "average_fare": str((total_cost / total_trips).quantize(CENT)) if total_trips else None,
        "months": [money(r) for r in by_month.values()],
        "modes": [
            money({"mode": k, **v}) for k, v in sorted(modes.items(), key=lambda x: -x[1]["trips"])
        ],
        "routes": [
            money({"route": k, **v})
            for k, v in sorted(routes.items(), key=lambda x: -x[1]["trips"])[:8]
        ],
        "weekdays": [money(w) for w in weekdays],
        "recent": [
            {
                "kind": t.kind,
                "date": t.trip_date.isoformat(),
                "time": t.trip_time.strftime("%H:%M") if t.trip_time else None,
                "mode": t.mode,
                "route": t.route,
                "amount": str(t.amount),
            }
            for t in recent
        ],
        "last_trip": recent[0].trip_date.isoformat() if recent else None,
    }
