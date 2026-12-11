"""Quicken (QIF) migration: stage a file for review, commit it, undo it, verify it.

The flow:
1. ``stage``: parse the file, pair up the two sides of every transfer, suggest how
   each Quicken account and category maps to this app, and summarise (counts,
   year-end balances, warnings). Nothing is written to the ledger.
2. The person reviews and changes the mapping (``set_options`` re-stages).
3. ``commit``: write everything in one database transaction, tagged with the batch id.
4. ``undo``: remove what the batch created, if the migration needs another go.
5. Verification: year-end balances from the app beside figures typed in from Quicken.

Quicken writes a transfer twice, once in each account's register. Here each
transfer becomes one transaction with two postings. When one side is part of a
split (e.g. a salary split with a line to [EPF]), the split side keeps it.
"""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.importers import qif
from app.models import Account, ImportBatch, Payee, Posting, SecurityPrice, Tag, Txn
from app.models.ledger import CATEGORY_TYPES, SUBTYPES, txn_tag
from app.services import audit
from app.services.ledger import (
    LedgerError,
    account_balances,
    all_accounts,
    check_open,
    full_names,
    system_account,
)

ZERO = Decimal(0)
MAX_WARNINGS = 60
FUZZY_TRANSFER_DAYS = 7


# --------------------------------------------------------------------------- normalising


@dataclass
class Line:
    """One leg of a Quicken transaction, seen from the register it was written in.

    ``amount`` is money into the register's account (Quicken's sign); the posting
    to the line's target is therefore ``-amount``.
    """

    kind: str  # "cat", "acct" (transfer), "obe" (opening balance), "uncat"
    target: str | None  # category path or account name
    amount: Decimal
    memo: str | None = None
    tag: str | None = None
    cleared: str = "U"  # for transfers: the other register's cleared flag
    paired: bool = False


@dataclass
class NTxn:
    account: str  # Quicken account name
    when: date
    amount: Decimal  # posting to the account itself
    cleared: str
    payee: str | None
    memo: str | None
    number: str | None
    lines: list[Line]
    order: int  # position in the file, for "first side owns the transfer"
    dropped: bool = False

    @property
    def is_split(self) -> bool:
        return len(self.lines) > 1


@dataclass
class Normalised:
    txns: list[NTxn]
    phantom_accounts: dict[str, str]  # transfer targets with no register here -> reason
    counts: Counter
    warnings: list[str]
    # Investment actions: (Quicken account, our action fields), in file order.
    inv: list[tuple[str, dict[str, Any]]] = field(default_factory=list)


# Quicken investment actions -> our action (None: cash only, handled as a transfer)
QUICKEN_ACTIONS = {
    "buy": "BUY",
    "sell": "SELL",
    "div": "DIV",
    "intinc": "INTEREST",
    "miscinc": "INTEREST",
    "cglong": "DIV",
    "cgmid": "DIV",
    "cgshort": "DIV",
    "reinvdiv": "REINVEST",
    "reinvint": "REINVEST",
    "reinvlg": "REINVEST",
    "reinvmd": "REINVEST",
    "reinvsh": "REINVEST",
    "shrsin": "SHARES_IN",
    "shrsout": "SHARES_OUT",
    "stksplit": "SPLIT",
    "miscexp": "FEE",
    "margint": "FEE",
    "xin": None,
    "xout": None,
    "contrib": None,
    "withdrw": None,
    "cash": None,
}
CAPITAL_GAIN_ACTIONS = {"cglong", "cgmid", "cgshort"}


def _inv_action(rec: qif.QifInvTxn) -> tuple[dict[str, Any] | None, Decimal, str | None]:
    """A Quicken investment line -> (our action fields or None, cash moved in from another
    account (+) or out to it (-), that account's name)."""
    raw = rec.action.strip().lower()
    is_x = raw.endswith("x") and raw[:-1] in QUICKEN_ACTIONS
    key = raw[:-1] if is_x else raw
    if key not in QUICKEN_ACTIONS:
        raise ValueError(rec.action)
    target, _, _ = qif.split_category(rec.transfer)
    amount = rec.transfer_amount if rec.transfer_amount is not None else (rec.amount or ZERO)
    if key in ("xin", "xout", "contrib", "withdrw"):
        sign = 1 if key in ("xin", "contrib") else -1
        return None, sign * abs(amount), target
    if key == "cash":
        return None, rec.amount or ZERO, None
    action = QUICKEN_ACTIONS[key]
    if action not in ("DIV", "INTEREST", "FEE") and not rec.security:
        raise ValueError(rec.action)  # units with no security named: can't place them
    qty, price = rec.quantity, rec.price
    data: dict[str, Any] = {
        "action": action,
        "security": rec.security,
        "memo": rec.memo,
        "quantity": None,
        "price": None,
        "fees": ZERO,
        "amount": None,
        "ratio": None,
        "capital_gain": key in CAPITAL_GAIN_ACTIONS,
    }
    total = rec.amount
    if action in ("BUY", "SELL", "REINVEST"):
        data.update(quantity=qty, price=price, fees=rec.commission, amount=total)
        if price is None and qty and total is not None:
            data["price"] = (total / qty).quantize(Decimal("0.000001"))
    elif action == "SHARES_IN":
        if not total:
            data.update(action="BONUS", quantity=qty)  # free units: a bonus issue
        else:
            data.update(quantity=qty, amount=total)
    elif action == "SHARES_OUT":
        data.update(quantity=qty)
    elif action == "SPLIT":
        data.update(ratio=(qty or Decimal(10)) / 10)  # Quicken writes new-per-old x 10
    else:  # DIV, INTEREST, FEE
        data.update(amount=abs(total or ZERO))
    cash_in = ZERO
    if is_x and target:
        # The money came from (BuyX, MiscExpX) or went to (SellX, DivX...) another account.
        cash_in = abs(amount) if action in ("BUY", "FEE") else -abs(amount)
    return data, cash_in, target if is_x else None


def _warn(warnings: list[str], text: str) -> None:
    warnings.append(text)


def normalise(qf: qif.QifFile) -> Normalised:
    counts: Counter = Counter()
    warnings: list[str] = list(qf.warnings)
    # Investment accounts with a register in the file take part in transfer pairing too.
    cash = {n for n, a in qf.accounts.items() if not a.is_investment or a.inv_txns}
    phantom: dict[str, str] = {}
    txns: list[NTxn] = []
    order = 0

    for acc in qf.accounts.values():
        if acc.is_investment:
            continue
        for t in acc.txns:
            assert t.when is not None  # noqa: S101 - parse() sets dates unless it reported a conflict
            if t.amount == ZERO and all(s.amount == ZERO for s in t.splits):
                counts["voids_skipped"] += 1
                continue
            raw_lines = (
                [(s.category, s.amount, s.memo) for s in t.splits]
                if t.splits
                else [(t.category, t.amount, None)]
            )
            lines: list[Line] = []
            for raw, amount, memo in raw_lines:
                if amount == ZERO:
                    continue
                name, tag, is_transfer = qif.split_category(raw)
                if name == "--Split--":
                    name = None
                if is_transfer and name == acc.name:
                    lines.append(Line("obe", None, amount, memo, tag))
                elif is_transfer and name:
                    lines.append(Line("acct", name, amount, memo, tag))
                    if name not in cash:
                        known = qf.accounts.get(name)
                        phantom[name] = (
                            "investment" if known and known.is_investment else "not in file"
                        )
                elif name:
                    lines.append(Line("cat", name, amount, memo, tag))
                else:
                    lines.append(Line("uncat", None, amount, memo, tag))
                    counts["uncategorised"] += 1
            diff = t.amount - sum((ln.amount for ln in lines), ZERO)
            if diff != ZERO:
                lines.append(Line("uncat", None, diff, "Split difference", None))
                counts["splits_fixed"] += 1
                _warn(
                    warnings,
                    f"{acc.name}, {t.when:%d/%m/%Y} {t.payee or ''}: the split lines add up to "
                    f"{t.amount - diff:,.2f}, not {t.amount:,.2f}. "
                    f"The difference of {diff:,.2f} was put in Uncategorised.",
                )
            txns.append(
                NTxn(
                    account=acc.name,
                    when=t.when,
                    amount=t.amount,
                    cleared=t.cleared,
                    payee=t.payee,
                    memo=t.memo,
                    number=t.number,
                    lines=lines,
                    order=order,
                )
            )
            order += 1

    inv: list[tuple[str, dict[str, Any]]] = []
    for acc in qf.accounts.values():
        for rec in acc.inv_txns:
            assert rec.when is not None  # noqa: S101 - parse() sets dates unless it reported a conflict
            try:
                data, moved, target = _inv_action(rec)
            except ValueError:
                counts["investment_skipped"] += 1
                _warn(
                    warnings,
                    f"{acc.name}, {rec.when:%d/%m/%Y}: Quicken action {rec.action!r} is not "
                    "imported; check this holding.",
                )
                continue
            if data is not None:
                data["trade_date"] = rec.when
                inv.append((acc.name, data))
                counts["investment_actions"] += 1
            if moved != ZERO and target != acc.name:
                kind = "acct" if target else "uncat"
                txns.append(
                    NTxn(
                        account=acc.name,
                        when=rec.when,
                        amount=moved,
                        cleared=rec.cleared,
                        payee=rec.payee or ("Transfer" if target else "Cash adjustment"),
                        memo=rec.memo,
                        number=None,
                        lines=[Line(kind, target, moved, None, None)],
                        order=order,
                    )
                )
                order += 1
                if target and target not in cash:
                    known = qf.accounts.get(target)
                    phantom[target] = (
                        "investment" if known and known.is_investment else "not in file"
                    )

    _pair_transfers(txns, cash, counts, warnings)
    for name, reason in phantom.items():
        if reason == "investment":
            _warn(
                warnings,
                f"{name!r} is an investment account with no register in this file; the "
                "transfers in and out of it are kept. Export it from Quicken to bring its "
                "holdings.",
            )
        else:
            _warn(
                warnings,
                f"Transfers go to {name!r}, which has no register in this file. "
                "It will be created as an account so the other side balances.",
            )
    return Normalised([t for t in txns if not t.dropped], phantom, counts, warnings, inv)


def _pair_transfers(txns: list[NTxn], cash: set[str], counts: Counter, warnings: list) -> None:
    """Find the two registers' copies of each transfer, keep one, drop the other."""
    index: dict[tuple, list[tuple[NTxn, Line]]] = defaultdict(list)
    loose: dict[tuple, list[tuple[NTxn, Line]]] = defaultdict(list)
    for t in txns:
        for ln in t.lines:
            if ln.kind == "acct" and ln.target in cash:
                index[(t.account, ln.target, t.when, ln.amount)].append((t, ln))
                loose[(t.account, ln.target, ln.amount)].append((t, ln))

    def take(candidates: list[tuple[NTxn, Line]], when: date | None) -> tuple | None:
        best = None
        for t, ln in candidates:
            if ln.paired:
                continue
            gap = abs((t.when - when).days) if when else 0
            if gap <= FUZZY_TRANSFER_DAYS and (best is None or gap < best[0]):
                best = (gap, t, ln)
                if gap == 0:
                    break
        return best[1:] if best else None

    def settle(a: NTxn, la: Line, b: NTxn, lb: Line) -> None:
        la.paired = lb.paired = True
        # The split side owns the transfer; between two simple ones, the first in the file.
        if b.is_split and not a.is_split or a.is_split == b.is_split and b.order < a.order:
            a, la, b, lb = b, lb, a, la
        la.cleared = b.cleared
        if a.payee is None and b.payee:
            a.payee = b.payee
        b.lines.remove(lb)
        b.amount -= lb.amount
        if not b.lines:
            b.dropped = True
        counts["transfers_matched"] += 1

    # Exact date first, then the nearest date within a week for the rest.
    for exact in (True, False):
        for t in txns:
            for ln in list(t.lines):
                if ln.kind != "acct" or ln.paired or ln.target not in cash:
                    continue
                if exact:
                    found = take(index.get((ln.target, t.account, t.when, -ln.amount), []), None)
                else:
                    found = take(loose.get((ln.target, t.account, -ln.amount), []), t.when)
                if found:
                    settle(t, ln, found[0], found[1])

    for t in txns:
        if t.dropped:
            continue
        for ln in t.lines:
            if ln.kind == "acct" and ln.target in cash and not ln.paired:
                counts["transfers_unmatched"] += 1
                _warn(
                    warnings,
                    f"{t.account}, {t.when:%d/%m/%Y}: transfer of {abs(ln.amount):,.2f} "
                    f"{'to' if ln.amount < 0 else 'from'} {ln.target!r} has no matching entry "
                    f"in {ln.target!r}. It is imported once; check {ln.target!r}'s balance.",
                )
            elif ln.kind == "acct" and ln.target not in cash:
                counts["investment_transfers"] += 1


def postings_by_account(n: Normalised) -> dict[str, list[tuple[date, Decimal]]]:
    """Every movement in each Quicken account (its own entries and transfers into it)."""
    out: dict[str, list[tuple[date, Decimal]]] = defaultdict(list)
    for t in n.txns:
        if t.amount != ZERO:
            out[t.account].append((t.when, t.amount))
        for ln in t.lines:
            if ln.kind == "acct" and ln.target:
                out[ln.target].append((t.when, -ln.amount))
    return out


def year_end_balances(moves: list[tuple[date, Decimal]], years: list[int]) -> dict[str, str]:
    out: dict[str, str] = {}
    for y in years:
        cutoff = date(y, 12, 31)
        out[cutoff.isoformat()] = str(sum((a for d, a in moves if d <= cutoff), ZERO))
    return out


# --------------------------------------------------------------------------- suggestions

_ACCOUNT_RULES: list[tuple[str, str, str]] = [
    # (regex on the lower-case name, type, subtype). First match wins.
    (r"\b(epf|kwsp)\b", "ASSET", "EPF"),
    (r"\b(asb|asb2|asnb|amanah saham)\b", "ASSET", "ASB"),
    (r"tabung haji|\bth\b|\blth\b", "ASSET", "TABUNG_HAJI"),
    (r"\bprs\b|private retirement", "ASSET", "PRS"),
    (r"\bsspn\b", "ASSET", "SSPN"),
    (
        r"touch ?'?n ?go|\btng\b|grab ?pay|\bboost\b|shopee ?pay|e-?wallet|bigpay",
        "ASSET",
        "EWALLET",
    ),
    (r"\bfd\b|fixed deposit|\bft?d\b|time deposit", "ASSET", "FIXED_DEPOSIT"),
    (r"\bcurrent\b|\bchecking\b|\bchequing\b|\bca\b", "ASSET", "CHECKING"),
    (r"saving|\bsa\b", "ASSET", "SAVINGS"),
]
_LIABILITY_RULES: list[tuple[str, str]] = [
    (r"mortgage|housing|home loan|home financing|property loan", "MORTGAGE"),
    (r"hire purchase|\bhp\b|car|auto|vehicle|motor", "HIRE_PURCHASE"),
    (r"ptptn|study|education|student", "STUDY_LOAN"),
]


def suggest_account(name: str, qtype: str) -> tuple[str, str]:
    n = name.lower()
    if qtype == "CCard":
        return "LIABILITY", "CREDIT_CARD"
    if qtype == "Oth L":
        for pattern, subtype in _LIABILITY_RULES:
            if re.search(pattern, n):
                return "LIABILITY", subtype
        return "LIABILITY", "LOAN"
    if qtype in qif.INVESTMENT_TYPES:
        return "ASSET", "INVESTMENT"
    for pattern, type_, subtype in _ACCOUNT_RULES:
        if re.search(pattern, n):
            return type_, subtype
    if qtype == "Cash":
        return "ASSET", "CASH"
    if qtype == "Oth A":
        if re.search(r"house|condo|apartment|property|land", n):
            return "ASSET", "PROPERTY"
        if re.search(r"\bcar\b|vehicle|motor", n):
            return "ASSET", "VEHICLE"
        return "ASSET", "OTHER_ASSET"
    return "ASSET", "SAVINGS"


# Quicken's own default category names, and where they belong in this app's list.
QUICKEN_ALIASES: dict[str, str] = {
    "interest inc": "Interest",
    "div income": "Dividends",
    "gift received": "Gifts Received",
    "other inc": "Other Income",
    "dining": "Food : Dining Out",
    "auto": "Transport",
    "auto:fuel": "Transport : Fuel",
    "auto:gas": "Transport : Fuel",
    "auto:service": "Transport : Car Service & Repairs",
    "auto:insurance": "Transport : Car Insurance",
    "auto:toll": "Transport : Tolls",
    "auto:parking": "Transport : Parking",
    "auto:road tax": "Transport : Road Tax",
    "auto:registration": "Transport : Road Tax",
    "telephone": "Utilities : Mobile Phone",
    "utilities:telephone": "Utilities : Mobile Phone",
    "utilities:gas & electric": "Utilities : Electricity",
    "utilities:cable tv": "Lifestyle : Subscriptions",
    "insurance:life": "Insurance : Life Insurance",
    "insurance:medical": "Health : Medical Insurance",
    "insurance:health": "Health : Medical Insurance",
    "insurance:home": "Housing : Home Insurance",
    "insurance:auto": "Transport : Car Insurance",
    "medical": "Health : Medical",
    "medical:doctor": "Health : Medical",
    "medical:dental": "Health : Dental",
    "medical:prescriptions": "Health : Pharmacy",
    "tax": "Taxes",
    "tax:pcb": "Taxes : Income Tax (PCB)",
    "tax:income tax": "Taxes : Income Tax (PCB)",
    "tax:socso": "Taxes : SOCSO & EIS",
    "bank charge": "Financial : Bank Fees",
    "bank charges": "Financial : Bank Fees",
    "charity": "Giving",
    "charity:zakat": "Giving : Zakat",
    "vacation": "Lifestyle : Travel",
    "vacation:travel": "Lifestyle : Travel",
    "vacation:lodging": "Lifestyle : Travel",
    "travel": "Lifestyle : Travel",
    "interest exp": "Financial : Interest Paid",
    "home repair": "Housing : Home Repairs",
    "housing": "Housing",
    "mortgage int": "Housing : Mortgage Interest",
    "childcare": "Family : Childcare",
    "recreation": "Lifestyle : Hobbies",
    "subscriptions": "Lifestyle : Subscriptions",
    "gifts": "Giving : Gifts Given",
    "gifts given": "Giving : Gifts Given",
    "groceries": "Food : Groceries",
    "clothing": "Personal : Clothing",
    "personal care": "Personal : Personal Care",
    "entertainment": "Lifestyle : Entertainment",
    "education": "Education",
    "education:tuition": "Education : Course Fees",
    "education:books": "Education : Books",
    "fitness": "Personal : Sports & Fitness",
    "rent": "Housing : Rent",
    "parents": "Family : Parents Support",
}


def _category_kind(qf: qif.QifFile, path: str, usage: Decimal) -> str:
    known = qf.categories.get(path)
    if known and known.kind:
        return known.kind
    for other, cat in qf.categories.items():  # a parent's kind is the next best thing
        if path.startswith(other + ":") and cat.kind:
            return cat.kind
    return "INCOME" if usage > 0 else "EXPENSE"


def _used_categories(n: Normalised) -> dict[str, tuple[int, Decimal]]:
    """Category path -> (times used, total money in)."""
    used: dict[str, list] = {}
    for t in n.txns:
        for ln in t.lines:
            if ln.kind == "cat" and ln.target:
                entry = used.setdefault(ln.target, [0, ZERO])
                entry[0] += 1
                entry[1] += ln.amount
    out: dict[str, tuple[int, Decimal]] = {k: (v[0], v[1]) for k, v in used.items()}
    for path in list(out):  # parents are needed to build the tree
        parts = path.split(":")
        for i in range(1, len(parts)):
            out.setdefault(":".join(parts[:i]), (0, ZERO))
    return out


def suggest_options(db: Session, qf: qif.QifFile, n: Normalised) -> dict[str, Any]:
    accounts = all_accounts(db)
    names = full_names(accounts)
    money_accounts = {
        a.name.lower(): a
        for a in accounts
        if a.type in ("ASSET", "LIABILITY") and not a.system_code
    }
    cats = [a for a in accounts if a.type in CATEGORY_TYPES]
    by_full = {names[a.id].lower(): a for a in cats}
    by_leaf: dict[str, list[Account]] = defaultdict(list)
    for a in cats:
        by_leaf[a.name.lower()].append(a)

    acc_opts: dict[str, dict[str, Any]] = {}
    for name, qtype in _all_account_names(qf, n):
        existing = money_accounts.get(name.lower())
        type_, subtype = suggest_account(name, qtype)
        acc_opts[name] = {
            "action": "existing" if existing else "create",
            "account_id": existing.id if existing else None,
            "type": existing.type if existing else type_,
            "subtype": existing.subtype if existing else subtype,
        }

    cat_opts: dict[str, dict[str, Any]] = {}
    for path, (_count, usage) in sorted(_used_categories(n).items()):
        kind = _category_kind(qf, path, usage)
        spaced = " : ".join(p.strip() for p in path.split(":")).lower()
        leaf = path.split(":")[-1].strip().lower()
        match = by_full.get(spaced)
        if match is None and path.lower() in QUICKEN_ALIASES:
            match = by_full.get(QUICKEN_ALIASES[path.lower()].lower())
        if match is None:
            same_kind = [a for a in by_leaf.get(leaf, []) if a.type == kind]
            if len(same_kind) == 1:
                match = same_kind[0]
        if match is not None and match.type != kind:
            match = None
        cat_opts[path] = {
            "action": "existing" if match else "create",
            "account_id": match.id if match else None,
            "type": kind,
        }
    return {
        # None: follow what the file shows. Set once the person confirms or overrides it.
        "date_order": None,
        "accounts": acc_opts,
        "categories": cat_opts,
        "skip_duplicates": True,
    }


def _all_account_names(qf: qif.QifFile, n: Normalised) -> list[tuple[str, str]]:
    seen: dict[str, str] = {}
    for name, acc in qf.accounts.items():
        if (not acc.is_investment and acc.txns) or acc.inv_txns:
            seen[name] = acc.qtype
    for name, reason in n.phantom_accounts.items():
        if name not in seen:
            seen[name] = "Invst" if reason == "investment" else "Oth A"
    return list(seen.items())


# --------------------------------------------------------------------------- staging


def _parse(batch: ImportBatch) -> qif.QifFile:
    return qif.parse(batch.raw_text, (batch.options or {}).get("date_order"))


def _duplicates(
    db: Session, n: Normalised, opts: dict[str, Any]
) -> tuple[set[int], dict[str, int]]:
    """Transactions already in the ledger (same account, date and amount)."""
    existing_ids = {
        name: o["account_id"]
        for name, o in opts["accounts"].items()
        if o.get("action") == "existing" and o.get("account_id")
    }
    if not existing_ids:
        return set(), {}
    rows = db.execute(
        select(Posting.account_id, Txn.txn_date, Posting.amount)
        .join(Txn, Txn.id == Posting.txn_id)
        .where(Posting.account_id.in_(set(existing_ids.values())), Txn.status == "POSTED")
    )
    have = Counter((a, d, amt.quantize(Decimal("0.01"))) for a, d, amt in rows)
    dup: set[int] = set()
    per_account: Counter = Counter()
    for i, t in enumerate(n.txns):
        legs = [(t.account, t.amount)] + [
            (ln.target, -ln.amount) for ln in t.lines if ln.kind == "acct" and ln.target
        ]
        for name, amount in legs:
            aid = existing_ids.get(name)
            key = (aid, t.when, amount)
            if aid and amount != ZERO and have[key] > 0:
                have[key] -= 1
                dup.add(i)
                per_account[name] += 1
                break
    return dup, dict(per_account)


def _transient_inv(n: Normalised, name: str) -> tuple[list[Any], dict[str, int]]:
    """The account's investment actions as unsaved InvTxn objects (for previews)."""
    from app.models import InvTxn

    sec_ids: dict[str, int] = {}
    out = []
    for i, (acct, d) in enumerate(n.inv, start=1):
        if acct != name:
            continue
        sid = None
        if d.get("security"):
            sid = sec_ids.setdefault(d["security"], len(sec_ids) + 1)
        out.append(
            InvTxn(
                id=i,
                security_id=sid,
                action=d["action"],
                trade_date=d["trade_date"],
                quantity=d["quantity"],
                price=d["price"],
                fees=d["fees"] or ZERO,
                amount=d["amount"],
                ratio=d["ratio"],
            )
        )
    return out, sec_ids


def preview_investments(
    n: Normalised, name: str, method: str, moves: list[tuple[date, Decimal]], years: list[int]
) -> dict[str, Any]:
    """Book balance (cash + cost) at each year end, and the holdings at the end."""
    from app.services import invest

    txns, sec_ids = _transient_inv(n, name)
    names = {v: k for k, v in sec_ids.items()}
    _, effects = invest.run(txns, method)

    def book(cutoff: date) -> tuple[Decimal, dict[int, Any]]:
        pos, _ = invest.run(txns, method, cutoff)
        cash = sum((a for d, a in moves if d <= cutoff), ZERO) + sum(
            (effects[t.id].cash for t in txns if t.trade_date <= cutoff), ZERO
        )
        return cash, pos

    year_ends = {}
    for y in years:
        cash, pos = book(date(y, 12, 31))
        year_ends[f"{y}-12-31"] = str(cash + sum((p.cost for p in pos.values()), ZERO))
    last = max([t.trade_date for t in txns] + [d for d, _ in moves] or [date.today()])
    cash, pos = book(last)
    return {
        "year_ends": year_ends,
        "cash": str(cash),
        "holdings": [
            {"security": names[sid], "units": invest._u(p.units), "cost": str(p.cost)}
            for sid, p in sorted(pos.items(), key=lambda kv: names[kv[0]])
            if p.units > 0
        ],
        "ending_balance": str(cash + sum((p.cost for p in pos.values()), ZERO)),
    }


def build_summary(db: Session, batch: ImportBatch) -> dict[str, Any]:
    qf = _parse(batch)
    if qf.date_order_conflict:
        return {
            "date_order": qf.date_order,
            "date_order_detected": False,
            "date_order_conflict": True,
            "accounts": [],
            "categories": [],
            "counts": {},
            "warnings": qf.warnings,
        }
    n = normalise(qf)
    opts = batch.options
    dups, dup_counts = _duplicates(db, n, opts)
    skip = opts.get("skip_duplicates", True)
    moves = postings_by_account(n)
    all_dates = [t.when for t in n.txns]
    years = list(range(min(all_dates).year, max(all_dates).year + 1)) if all_dates else []

    accounts_out = []
    for name, qtype in _all_account_names(qf, n):
        mv = moves.get(name, [])
        src = qf.accounts.get(name)
        dates = [d for d, _ in mv] + [t.when for t in (src.inv_txns if src else []) if t.when]
        row = {
            "qif_name": name,
            "qif_type": qtype,
            "description": src.description if src else None,
            "in_file": bool(src and (not src.is_investment or src.inv_txns)),
            "txn_count": (len(src.txns) + len(src.inv_txns)) if src else 0,
            "first_date": min(dates).isoformat() if dates else None,
            "last_date": max(dates).isoformat() if dates else None,
            "ending_balance": str(sum((a for _, a in mv), ZERO)),
            "year_ends": year_end_balances(mv, years),
            "duplicates": dup_counts.get(name, 0),
            "holdings": None,
        }
        if src and src.inv_txns:
            method = (opts["accounts"].get(name) or {}).get("cost_method", "AVERAGE")
            try:
                preview = preview_investments(n, name, method, mv, years)
            except LedgerError as e:
                n.warnings.append(f"{name}: {e}")
            else:
                row.update(
                    year_ends=preview["year_ends"],
                    ending_balance=preview["ending_balance"],
                    holdings=preview["holdings"],
                    cash=preview["cash"],
                    cost_method=method,
                )
        accounts_out.append(row)

    usage = _used_categories(n)
    categories_out = [
        {"path": path, "count": count, "total": str(total)}
        for path, (count, total) in sorted(usage.items())
    ]
    # A few dates that show the order: day above 12 first, then any others.
    raws = list(dict.fromkeys(t.date_raw for a in qf.accounts.values() for t in a.txns))
    telling = [r for r in raws if any(int(x) > 12 for x in re.findall(r"\d+", r)[:2])]
    samples = (telling[:: max(1, len(telling) // 3)] or raws[:3])[:3]
    to_import = len(n.txns) - (len(dups) if skip else 0)
    warnings = n.warnings
    if len(warnings) > MAX_WARNINGS:
        warnings = warnings[:MAX_WARNINGS] + [
            f"... and {len(n.warnings) - MAX_WARNINGS} more like these."
        ]
    payees = {t.payee.lower() for t in n.txns if t.payee}
    known = {
        p.lower() for p in db.scalars(select(Payee.name).where(func.lower(Payee.name).in_(payees)))
    }
    return {
        "date_order": qf.date_order,
        "date_order_detected": qf.date_order_detected,
        "date_order_conflict": False,
        "date_samples": samples,
        "first_date": min(all_dates).isoformat() if all_dates else None,
        "last_date": max(all_dates).isoformat() if all_dates else None,
        "accounts": accounts_out,
        "categories": categories_out,
        "classes": qf.classes,
        "skipped_sections": qf.skipped,
        "counts": {
            "transactions": to_import,
            "duplicates": len(dups),
            "transfers_matched": n.counts["transfers_matched"],
            "transfers_unmatched": n.counts["transfers_unmatched"],
            "investment_transfers": n.counts["investment_transfers"],
            "voids_skipped": n.counts["voids_skipped"],
            "splits_fixed": n.counts["splits_fixed"],
            "uncategorised": n.counts["uncategorised"],
            "new_payees": len(payees - known),
            "investment_actions": n.counts["investment_actions"],
            "investment_skipped": n.counts["investment_skipped"],
            "securities": len({d["security"] for _, d in n.inv if d.get("security")}),
            "prices": len(qf.prices),
        },
        "warnings": warnings,
    }


def stage(db: Session, filename: str, data: bytes, user_id: int) -> ImportBatch:
    text = qif.decode(data)
    try:
        qf = qif.parse(text)
    except qif.QifError as e:
        raise LedgerError(str(e)) from e
    if not any(a.txns or a.inv_txns for a in qf.accounts.values()):
        raise LedgerError("The file has no bank, cash, card or other-account transactions.")
    batch = ImportBatch(kind="QIF", filename=filename[:255], raw_text=text, status="STAGED")
    if qf.date_order_conflict:
        batch.options = {"date_order": None, "accounts": {}, "categories": {}}
    else:
        n = normalise(qf)
        if not n.txns and not n.inv:
            raise LedgerError("The file has no transactions this app can import.")
        batch.options = suggest_options(db, qf, n)
    batch.staged = build_summary(db, batch)
    db.add(batch)
    db.flush()
    audit.record(
        db,
        "import.staged",
        user_id=user_id,
        entity="import_batch",
        entity_id=batch.id,
        after={"filename": batch.filename, "kind": "QIF"},
    )
    return batch


def get_batch(db: Session, batch_id: int) -> ImportBatch:
    batch = db.get(ImportBatch, batch_id)
    if batch is None:
        raise LedgerError("Import not found.", 404)
    return batch


def _check_options(db: Session, opts: dict[str, Any]) -> None:
    accounts = {a.id: a for a in all_accounts(db)}
    for name, o in opts.get("accounts", {}).items():
        action = o.get("action")
        if action not in ("create", "existing", "skip"):
            raise LedgerError(f"{name}: choose create, existing or skip.")
        if action == "existing":
            a = accounts.get(o.get("account_id"))
            if a is None or a.type not in ("ASSET", "LIABILITY") or a.system_code:
                raise LedgerError(f"{name}: choose one of your accounts to import into.")
        if o.get("cost_method") not in (None, "AVERAGE", "FIFO"):
            raise LedgerError(f"{name}: the cost method is AVERAGE or FIFO.")
        if action == "create":
            type_, subtype = o.get("type"), o.get("subtype")
            if type_ not in ("ASSET", "LIABILITY") or subtype not in SUBTYPES[type_]:
                raise LedgerError(f"{name}: choose a valid account type.")
    for path, o in opts.get("categories", {}).items():
        action = o.get("action")
        if action not in ("create", "existing"):
            raise LedgerError(f"{path}: choose create or an existing category.")
        if action == "existing":
            a = accounts.get(o.get("account_id"))
            if a is None or a.type not in CATEGORY_TYPES:
                raise LedgerError(f"{path}: choose an existing category.")
        elif o.get("type") not in CATEGORY_TYPES:
            raise LedgerError(f"{path}: a new category is either income or expense.")


def set_options(db: Session, batch_id: int, changes: dict[str, Any]) -> ImportBatch:
    batch = get_batch(db, batch_id)
    if batch.status != "STAGED":
        raise LedgerError("This import has already been committed.", 409)
    opts = dict(batch.options or {})
    order_changed = "date_order" in changes and changes["date_order"] != opts.get("date_order")
    if "date_order" in changes:
        if changes["date_order"] not in ("DMY", "MDY"):
            raise LedgerError("Date order is DMY or MDY.")
        opts["date_order"] = changes["date_order"]
    if order_changed:
        # Dates change, so the transfer pairing and the suggestions start afresh,
        # keeping any choices already made for names that still exist.
        try:
            qf = qif.parse(batch.raw_text, opts["date_order"])
        except qif.QifError as e:
            raise LedgerError(str(e)) from e
        fresh = suggest_options(db, qf, normalise(qf))
        for key in ("accounts", "categories"):
            for name, o in (opts.get(key) or {}).items():
                if name in fresh[key]:
                    fresh[key][name] = o
        fresh["skip_duplicates"] = opts.get("skip_duplicates", True)
        fresh["date_order"] = opts["date_order"]
        opts = fresh
    for key in ("accounts", "categories"):
        if key in changes:
            merged = dict(opts.get(key) or {})
            for name, o in changes[key].items():
                if name not in merged:
                    raise LedgerError(f"{name!r} is not in this file.")
                merged[name] = {**merged[name], **o}
            opts[key] = merged
    if "skip_duplicates" in changes:
        opts["skip_duplicates"] = bool(changes["skip_duplicates"])
    _check_options(db, opts)
    batch.options = opts
    batch.staged = build_summary(db, batch)
    return batch


# --------------------------------------------------------------------------- commit


class _Names:
    """Sibling names already taken (accounts and categories share one namespace)."""

    def __init__(self, db: Session):
        self.taken = {(a.parent_id or 0, a.name.lower()) for a in db.scalars(select(Account))}
        self.children: dict[tuple[int, str], int] = {
            (a.parent_id or 0, a.name.lower()): a.id for a in db.scalars(select(Account))
        }

    def free(self, parent_id: int | None, name: str) -> str:
        name = name[:100]
        candidate, i = name, 2
        while (parent_id or 0, candidate.lower()) in self.taken:
            suffix = " (Quicken)" if i == 2 else f" (Quicken {i})"
            candidate = name[: 100 - len(suffix)] + suffix
            i += 1
        self.taken.add((parent_id or 0, candidate.lower()))
        return candidate


def commit(db: Session, batch_id: int, user_id: int) -> ImportBatch:
    batch = get_batch(db, batch_id)
    if batch.status != "STAGED":
        raise LedgerError("This import has already been committed.", 409)
    opts = batch.options
    qf = _parse(batch)
    if qf.date_order_conflict:
        raise LedgerError("Choose the date order first.")
    n = normalise(qf)
    _check_options(db, opts)
    dups, _ = _duplicates(db, n, opts)
    skip_dups = opts.get("skip_duplicates", True)
    check_open(db, *(t.when for t in n.txns), *(d["trade_date"] for _, d in n.inv))
    names = _Names(db)
    obe = system_account(db, "OPENING_BALANCE")
    uncat_exp = system_account(db, "UNCATEGORISED_EXPENSE")
    uncat_inc = system_account(db, "UNCATEGORISED_INCOME")

    # Accounts.
    account_ids: dict[str, int | None] = {}
    created_accounts = 0
    for name, qtype in _all_account_names(qf, n):
        o = opts["accounts"].get(name) or {"action": "create"}
        if o["action"] == "skip":
            account_ids[name] = None
        elif o["action"] == "existing":
            account_ids[name] = o["account_id"]
        else:
            type_, subtype = (
                (o["type"], o["subtype"]) if o.get("type") else suggest_account(name, qtype)
            )
            src = qf.accounts.get(name)
            acc = Account(
                name=names.free(None, name),
                type=type_,
                subtype=subtype,
                currency="MYR",
                note=(src.description if src else None) or "Imported from Quicken",
                import_batch_id=batch.id,
                cost_method=o.get("cost_method") or "AVERAGE",
            )
            db.add(acc)
            db.flush()
            account_ids[name] = acc.id
            created_accounts += 1

    # Categories, parents before children.
    cat_ids: dict[str, int] = {}
    cat_types: dict[int, str] = {a.id: a.type for a in all_accounts(db) if a.type in CATEGORY_TYPES}
    created_categories = 0
    for path in sorted(opts["categories"], key=lambda p: p.count(":")):
        o = opts["categories"][path]
        if o["action"] == "existing":
            cat_ids[path] = o["account_id"]
            continue
        parent_path, _, leaf = path.rpartition(":")
        parent_id = cat_ids.get(parent_path) if parent_path else None
        type_ = cat_types.get(parent_id, o.get("type", "EXPENSE")) if parent_id else o["type"]
        leaf = leaf.strip() or path
        same = names.children.get((parent_id or 0, leaf.lower()))
        if same and cat_types.get(same) == type_:
            cat_ids[path] = same  # e.g. Auto -> Transport, and Transport already has Fuel
            continue
        acc = Account(
            name=names.free(parent_id, leaf),
            type=type_,
            subtype="CATEGORY",
            parent_id=parent_id,
            currency="MYR",
            import_batch_id=batch.id,
        )
        db.add(acc)
        db.flush()
        names.children[(parent_id or 0, acc.name.lower())] = acc.id
        cat_ids[path] = acc.id
        cat_types[acc.id] = type_
        created_categories += 1

    payees = {p.name.lower(): p for p in db.scalars(select(Payee))}
    tags = {t.name.lower(): t for t in db.scalars(select(Tag))}
    new_payees = 0
    payee_usage: dict[int, Counter] = defaultdict(Counter)

    def payee_for(name: str | None) -> Payee | None:
        nonlocal new_payees
        if not name:
            return None
        name = " ".join(name.split())[:200]
        p = payees.get(name.lower())
        if p is None:
            p = Payee(name=name, import_batch_id=batch.id)
            db.add(p)
            payees[name.lower()] = p
            new_payees += 1
        return p

    def tag_for(name: str) -> Tag:
        name = " ".join(name.split())[:64]
        t = tags.get(name.lower())
        if t is None:
            t = Tag(name=name)
            db.add(t)
            tags[name.lower()] = t
        return t

    def uncategorised(posting_amount: Decimal) -> int:
        return uncat_exp.id if posting_amount > 0 else uncat_inc.id

    imported = skipped_dups = skipped_accounts = unbalanced = 0
    for i, t in enumerate(n.txns):
        if skip_dups and i in dups:
            skipped_dups += 1
            continue
        own = account_ids.get(t.account)
        if own is None:
            skipped_accounts += 1
            continue
        postings: list[Posting] = []
        if t.amount != ZERO:
            postings.append(Posting(account_id=own, amount=t.amount, cleared=t.cleared))
        line_tags: list[str] = []
        for ln in t.lines:
            amount = -ln.amount
            if ln.kind == "cat":
                target = cat_ids.get(ln.target or "") or uncategorised(amount)
            elif ln.kind == "obe":
                target = obe.id
            elif ln.kind == "acct":
                target = account_ids.get(ln.target or "") or uncategorised(amount)
            else:
                target = uncategorised(amount)
            cleared = ln.cleared if ln.kind == "acct" else "U"
            postings.append(
                Posting(account_id=target, amount=amount, memo=ln.memo, cleared=cleared)
            )
            if ln.tag:
                line_tags.append(ln.tag)
        if len(postings) < 2 or sum((p.amount for p in postings), ZERO) != ZERO:
            unbalanced += 1  # pragma: no cover - normalise() always balances the lines
            continue
        payee = payee_for(t.payee)
        memo = t.memo
        if len(t.lines) == 1 and t.lines[0].memo and not memo:
            memo = t.lines[0].memo
        txn = Txn(
            txn_date=t.when,
            payee=payee,
            memo=memo,
            reference=(t.number or None) and t.number[:64],
            status="POSTED",
            import_batch_id=batch.id,
            postings=postings,
            tags=[tag_for(x) for x in dict.fromkeys(line_tags)],
        )
        db.add(txn)
        imported += 1
        cats = [ln for ln in t.lines if ln.kind == "cat"]
        if payee is not None and len(cats) == 1 and cats[0].target in cat_ids:
            payee_usage[id(payee)][cat_ids[cats[0].target]] += 1
        if imported % 2000 == 0:
            db.flush()
    db.flush()

    # Each new payee's usual category is the one it was used with most.
    for p in payees.values():
        if p.import_batch_id == batch.id and p.default_account_id is None:
            usage = payee_usage.get(id(p))
            if usage:
                p.default_account_id = usage.most_common(1)[0][0]

    inv_result = _commit_investments(db, batch, qf, n, account_ids, opts)

    batch.status = "COMMITTED"
    batch.committed_at = datetime.now(UTC)
    batch.result = {
        **inv_result,
        "transactions": imported,
        "duplicates_skipped": skipped_dups,
        "skipped_account_txns": skipped_accounts,
        "accounts_created": created_accounts,
        "categories_created": created_categories,
        "payees_created": new_payees,
        "account_ids": {k: v for k, v in account_ids.items() if v is not None},
    }
    db.flush()
    audit.record(
        db,
        "import.committed",
        user_id=user_id,
        entity="import_batch",
        entity_id=batch.id,
        after={k: v for k, v in batch.result.items() if k != "account_ids"},
    )
    return batch


SECURITY_KINDS = {
    "stock": "SHARE",
    "mutual fund": "UNIT_TRUST",
    "etf": "ETF",
    "bond": "BOND",
    "reit": "REIT",
    "cd": "OTHER",
    "option": "OTHER",
}


def _commit_investments(
    db: Session,
    batch: ImportBatch,
    qf: qif.QifFile,
    n: Normalised,
    account_ids: dict[str, int | None],
    opts: dict[str, Any],
) -> dict[str, Any]:
    """Securities, prices and investment actions; then the ledger entries they imply."""
    from app.models import InvTxn, Security
    from app.services import invest

    wanted = [(a, d) for a, d in n.inv if account_ids.get(a)]
    if not wanted and not qf.prices:
        return {}
    by_symbol = {s.symbol.upper(): s for s in db.scalars(select(Security))}
    by_name = {s.name.lower(): s for s in by_symbol.values()}
    created: list[int] = []

    def security(name: str, currency: str) -> Security:
        info = qf.securities.get(name)
        symbol = (info.symbol if info and info.symbol else name).upper().replace(" ", "")[:32]
        sec = by_symbol.get(symbol) or by_name.get(name.lower())
        if sec is None:
            kind = SECURITY_KINDS.get(((info.kind if info else "") or "").lower(), "OTHER")
            sec = Security(
                symbol=symbol,
                name=name[:200],
                kind=kind,
                currency=currency,
                lot_size=100 if kind == "SHARE" else 1,
                note="Imported from Quicken",
            )
            db.add(sec)
            db.flush()
            created.append(sec.id)
            by_symbol[symbol] = sec
            by_name[name.lower()] = sec
        return sec

    gains = system_account(db, "REALISED_GAINS").id
    touched: set[int] = set()
    for acct_name, d in wanted:
        aid = account_ids[acct_name]
        acc = db.get(Account, aid)
        if acc.type != "ASSET" or acc.subtype not in invest.INVESTMENT_SUBTYPES:
            raise LedgerError(
                f"{acct_name!r} has investment transactions: import it into an investment "
                "account (create new, or choose an existing investment account)."
            )
        sec = security(d["security"], acc.currency) if d.get("security") else None
        db.add(
            InvTxn(
                account_id=aid,
                security_id=sec.id if sec else None,
                action=d["action"],
                trade_date=d["trade_date"],
                quantity=d["quantity"],
                price=d["price"],
                fees=d["fees"] or ZERO,
                amount=d["amount"],
                ratio=d["ratio"],
                category_id=gains if d.get("capital_gain") else None,
                memo=d["memo"],
                import_batch_id=batch.id,
            )
        )
        touched.add(aid)
    db.flush()
    for aid in touched:
        try:
            invest.recompute_account(db, aid)
        except LedgerError as e:
            name = next(k for k, v in account_ids.items() if v == aid)
            raise LedgerError(f"{name}: {e}") from e
    prices = []
    for sym, price, _raw, when in qf.prices:
        sec = by_symbol.get(sym.upper().replace(" ", "")) or by_name.get(sym.lower())
        if sec is None or when is None:
            continue
        prices.append((sec.id, when, price))
    existing = (
        set(db.execute(select(SecurityPrice.security_id, SecurityPrice.price_date)).all())
        if prices
        else set()
    )
    fresh = list({(s, w): (s, w, p) for s, w, p in prices if (s, w) not in existing}.values())
    if fresh:
        invest.set_prices(db, fresh)
    return {
        "investment_actions": len(wanted),
        "securities_created": len(created),
        "security_ids": created,
        "prices_imported": len(fresh),
    }


# --------------------------------------------------------------------------- undo


def undo(db: Session, batch_id: int, user_id: int) -> ImportBatch:
    batch = get_batch(db, batch_id)
    if batch.status != "COMMITTED":
        raise LedgerError("Only a committed import can be undone.", 409)
    from app.services.invest import delete_batch_inv_txns

    inv_removed = delete_batch_inv_txns(db, batch.id)
    txn_ids = select(Txn.id).where(Txn.import_batch_id == batch.id)
    db.execute(delete(txn_tag).where(txn_tag.c.txn_id.in_(txn_ids)))
    db.execute(delete(Posting).where(Posting.txn_id.in_(txn_ids)))
    removed = db.execute(delete(Txn).where(Txn.import_batch_id == batch.id)).rowcount

    restored = 0
    for change in (batch.result or {}).get("matched", []):
        posting = db.get(Posting, change["posting_id"])
        if posting is not None and posting.account_id == change["new_account_id"]:
            posting.account_id = change["old_account_id"]
            posting.cleared = change.get("old_cleared", posting.cleared)
            restored += 1
    db.flush()

    # What the import created and nothing else now uses. Children before parents.
    created = list(db.scalars(select(Account).where(Account.import_batch_id == batch.id)))
    used = set(db.scalars(select(Posting.account_id).distinct()))
    removed_accounts = 0
    progress = True
    while progress:
        progress = False
        parents = set(db.scalars(select(Account.parent_id).where(Account.parent_id.is_not(None))))
        for acc in list(created):
            if acc.id in used or acc.id in parents:
                continue
            db.execute(
                update(Payee)
                .where(Payee.default_account_id == acc.id)
                .values(default_account_id=None)
            )
            db.delete(acc)
            db.flush()
            created.remove(acc)
            removed_accounts += 1
            progress = True
    kept_accounts = len(created)
    from app.models import InvTxn, Security

    removed_securities = 0
    for sid in (batch.result or {}).get("security_ids", []):
        sec = db.get(Security, sid)
        if sec is not None and not db.scalar(select(func.count()).where(InvTxn.security_id == sid)):
            db.delete(sec)
            removed_securities += 1
    removed_payees = db.execute(
        delete(Payee).where(
            Payee.import_batch_id == batch.id,
            ~select(Txn.id).where(Txn.payee_id == Payee.id).exists(),
        )
    ).rowcount
    db.execute(
        delete(Tag).where(~select(txn_tag.c.tag_id).where(txn_tag.c.tag_id == Tag.id).exists())
    )

    batch.status = "UNDONE"
    batch.undone_at = datetime.now(UTC)
    batch.result = {
        **(batch.result or {}),
        "undo": {
            "transactions_removed": removed,
            "transactions_restored": restored,
            "accounts_removed": removed_accounts,
            "accounts_kept": kept_accounts,
            "payees_removed": removed_payees,
            "investment_actions_removed": inv_removed,
            "securities_removed": removed_securities,
        },
    }
    audit.record(
        db,
        "import.undone",
        user_id=user_id,
        entity="import_batch",
        entity_id=batch.id,
        after=batch.result["undo"],
    )
    return batch


def discard(db: Session, batch_id: int, user_id: int) -> None:
    batch = get_batch(db, batch_id)
    if batch.status == "COMMITTED":
        raise LedgerError("Undo the import first.", 409)
    audit.record(
        db,
        "import.discarded",
        user_id=user_id,
        entity="import_batch",
        entity_id=batch.id,
        before={"filename": batch.filename, "status": batch.status},
    )
    db.delete(batch)


# --------------------------------------------------------------------------- verification


def verification(db: Session, batch_id: int) -> dict[str, Any]:
    """Year-end balances: what the file says, what the app now holds, what Quicken shows."""
    batch = get_batch(db, batch_id)
    if batch.status != "COMMITTED":
        raise LedgerError("Verification is for a committed import.", 409)
    ids: dict[str, int] = (batch.result or {}).get("account_ids", {})
    entered: dict[str, dict[str, str]] = (batch.verification or {}).get("quicken", {})
    summary = {a["qif_name"]: a for a in (batch.staged or {}).get("accounts", [])}
    accounts = {a.id: a for a in all_accounts(db)}
    rows = []
    year_ends = sorted({d for a in summary.values() for d in a.get("year_ends", {})})
    cache: dict[str, dict[int, Any]] = {}
    for when in year_ends:
        cache[when] = account_balances(db, as_of=date.fromisoformat(when))
    for name, aid in ids.items():
        if name not in summary or aid not in accounts:
            continue
        years = []
        for when in year_ends:
            bal = cache[when].get(aid)
            app_balance = (bal.balance if bal else ZERO).quantize(Decimal("0.01"))
            q = entered.get(name, {}).get(when)
            years.append(
                {
                    "date": when,
                    "app": str(app_balance),
                    "file": summary[name]["year_ends"].get(when),
                    "quicken": q,
                    "difference": str(app_balance - Decimal(q)) if q not in (None, "") else None,
                }
            )
        rows.append(
            {
                "qif_name": name,
                "account_id": aid,
                "account_name": accounts[aid].name,
                "type": accounts[aid].type,
                "years": years,
            }
        )
    return {"batch_id": batch.id, "accounts": rows}


def set_verification(
    db: Session, batch_id: int, quicken: dict[str, dict[str, str | None]], user_id: int
) -> dict[str, Any]:
    batch = get_batch(db, batch_id)
    if batch.status != "COMMITTED":
        raise LedgerError("Verification is for a committed import.", 409)
    current = dict((batch.verification or {}).get("quicken", {}))
    for name, years in quicken.items():
        row = dict(current.get(name, {}))
        for when, value in years.items():
            try:
                date.fromisoformat(when)
            except ValueError as e:
                raise LedgerError(f"{when!r} is not a date.") from e
            if value in (None, ""):
                row.pop(when, None)
                continue
            try:
                amount = Decimal(str(value).replace(",", "").replace("RM", "").strip())
            except InvalidOperation as e:
                raise LedgerError(f"{value!r} is not an amount.") from e
            if not amount.is_finite() or amount != amount.quantize(Decimal("0.01")):
                raise LedgerError(f"{value!r} is not an amount in ringgit and sen.")
            row[when] = str(amount)
        current[name] = row
    batch.verification = {"quicken": current}
    audit.record(db, "import.verified", user_id=user_id, entity="import_batch", entity_id=batch.id)
    return verification(db, batch_id)
