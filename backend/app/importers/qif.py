"""Read a Quicken Interchange Format (QIF) export, as written by Quicken for Windows.

This module only parses text into plain data; it touches no database. The
matching of transfers, mapping to this app's accounts and categories, and the
commit live in ``app.services.qif_import``.

What a full "export all accounts" file from Quicken for Windows looks like::

    !Option:AutoSwitch
    !Account                 <- list of all accounts
    NMaybank Savings
    TBank
    ^
    !Clear:AutoSwitch
    !Type:Cat                <- category list (E = expense, I = income)
    NFood:Groceries
    E
    ^
    !Type:Class              <- classes, which become tags here
    NBusiness
    ^
    !Option:AutoSwitch
    !Account                 <- names the account the next block belongs to
    NMaybank Savings
    TBank
    ^
    !Type:Bank
    D1/31'16                 <- date (month/day'year in the US format)
    T-1,234.56               <- amount, from the account's point of view
    CX                       <- cleared: blank, * or c (cleared), X or R (reconciled)
    N1001                    <- cheque number or reference
    PTesco                   <- payee
    MWeekly shop             <- memo
    LFood:Groceries/Family   <- category[/class], or [Other Account] for a transfer
    SFood:Groceries          <- split line: category or [account]
    Eapples                  <- split memo
    $-34.56                  <- split amount
    ^
"""

import contextlib
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

ZERO = Decimal(0)

# Register types this app imports now. Investment accounts come in Phase 5.
CASH_TYPES = {"Bank", "Cash", "CCard", "Oth A", "Oth L"}
INVESTMENT_TYPES = {"Invst", "Port", "401(k)/403(b)", "Mutual"}

# Sections that hold no transactions this app imports (yet). They are counted, then skipped.
SKIPPED_SECTIONS = {
    "Memorized": "Memorized payees",
    "Invoice": "Invoices",
    "Bill": "Scheduled bills",
    "Budget": "Budgets",
    "Template": "Templates",
}


class QifError(ValueError):
    """The file cannot be read as QIF. The message is safe to show the user."""


@dataclass
class QifSplit:
    category: str | None  # raw: "Food:Groceries/Class" or "[Account]" or None
    memo: str | None
    amount: Decimal


@dataclass
class QifTxn:
    line: int
    date_raw: str
    amount: Decimal
    cleared: str  # U, C or R
    number: str | None
    payee: str | None
    memo: str | None
    category: str | None
    splits: list[QifSplit] = field(default_factory=list)
    when: date | None = None  # filled in once the date order is known


@dataclass
class QifInvTxn:
    """One line of an investment register (!Type:Invst)."""

    line: int
    date_raw: str
    action: str  # Quicken's N field: Buy, BuyX, Sell, Div, ReinvDiv, XIn, StkSplit...
    security: str | None  # Y: security name
    price: Decimal | None  # I
    quantity: Decimal | None  # Q (for StkSplit: new per old x 10)
    amount: Decimal | None  # T
    commission: Decimal  # O
    memo: str | None  # M
    cleared: str
    transfer: str | None  # L: [Account] for the X actions
    transfer_amount: Decimal | None  # $
    payee: str | None  # P
    when: date | None = None


@dataclass
class QifSecurity:
    name: str
    symbol: str | None
    kind: str | None  # Stock, Mutual Fund, Bond, ETF...


@dataclass
class QifAccount:
    name: str
    qtype: str  # Bank, Cash, CCard, Oth A, Oth L, Invst...
    description: str | None = None
    credit_limit: Decimal | None = None
    txns: list[QifTxn] = field(default_factory=list)
    inv_txns: list[QifInvTxn] = field(default_factory=list)

    @property
    def is_investment(self) -> bool:
        return self.qtype in INVESTMENT_TYPES


@dataclass
class QifCategory:
    name: str
    kind: str | None  # "INCOME", "EXPENSE" or None when the file does not say
    description: str | None = None


@dataclass
class QifFile:
    accounts: dict[str, QifAccount]  # by name, in file order
    categories: dict[str, QifCategory]  # by full path, e.g. "Food:Groceries"
    classes: list[str]
    skipped: dict[str, int]  # section label -> records skipped
    warnings: list[str]
    date_order: str  # "DMY" or "MDY"
    date_order_detected: bool  # False when every date fits both orders
    date_order_conflict: bool = False  # True when the file has dates of both kinds
    securities: dict[str, QifSecurity] = field(default_factory=dict)  # by name
    # (security symbol or name, price, date)
    prices: list[tuple[str, Decimal, str, date | None]] = field(default_factory=list)

    def txn_count(self) -> int:
        return sum(len(a.txns) for a in self.accounts.values())


# ------------------------------------------------------------------ low-level helpers


def decode(data: bytes) -> str:
    """Quicken writes the Windows code page; newer files may be UTF-8."""
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")  # pragma: no cover - latin-1 decodes any byte


_AMOUNT_JUNK = re.compile(r"[,\s]|RM", re.IGNORECASE)


def parse_amount(raw: str) -> Decimal:
    text = _AMOUNT_JUNK.sub("", raw.strip())
    if text in ("", "-", "+"):
        return ZERO
    try:
        value = Decimal(text)
    except InvalidOperation as e:
        raise QifError(f"{raw!r} is not an amount.") from e
    if not value.is_finite():
        raise QifError(f"{raw!r} is not an amount.")
    return value


def cleared_state(raw: str) -> str:
    raw = raw.strip()
    if raw in ("*", "c", "C"):
        return "C"
    if raw in ("X", "x", "R", "r"):
        return "R"
    return "U"


# Quicken date forms: 1/31'16  1/ 5'16  01/31/2016  1/31/99  31/1'16  31.01.2016  2016-01-31
_DATE = re.compile(r"^\s*(\d{1,2})\s*[/.\-]\s*(\d{1,2})\s*(['/.\-])\s*(\d{1,4})\s*$")
_ISO_DATE = re.compile(r"^\s*(\d{4})-(\d{1,2})-(\d{1,2})\s*$")


def _split_date(raw: str) -> tuple[int, int, int] | None:
    """Return (first, second, year) for day/month forms, or None for an ISO date."""
    if _ISO_DATE.match(raw):
        return None
    m = _DATE.match(raw)
    if not m:
        raise QifError(f"{raw!r} is not a date Quicken writes.")
    a, b, sep, y = int(m.group(1)), int(m.group(2)), m.group(3), m.group(4)
    year = int(y)
    if len(y) <= 2:
        # Quicken writes an apostrophe for years from 2000 and a slash before that.
        year += 2000 if sep == "'" or year < 50 else 1900
    return a, b, year


def parse_date(raw: str, order: str) -> date:
    iso = _ISO_DATE.match(raw)
    if iso:
        return date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3)))
    parts = _split_date(raw)
    assert parts is not None  # noqa: S101 - _split_date returns None only for ISO dates
    a, b, year = parts
    month, day = (a, b) if order == "MDY" else (b, a)
    try:
        return date(year, month, day)
    except ValueError as e:
        raise QifError(f"{raw!r} is not a valid date when read as {order}.") from e


def detect_date_order(raws: list[str]) -> tuple[str, bool, bool]:
    """Work out whether dates are month-first (US Quicken) or day-first.

    Returns (order, detected, conflict). ``detected`` is False when every date
    reads both ways (no day above 12 anywhere); then the order that keeps each
    register closest to date order wins, and the person is asked to confirm.
    """
    day_first = month_first = False
    pairs: list[tuple[int, int, int]] = []
    for raw in raws:
        parts = _split_date(raw)
        if parts is None:
            continue
        a, b, year = parts
        pairs.append(parts)
        if a > 12:
            day_first = True
        if b > 12:
            month_first = True
    if day_first and month_first:
        return "DMY", True, True
    if day_first:
        return "DMY", True, False
    if month_first:
        return "MDY", True, False

    def disorder(order: str) -> int:
        seq = [(y, a, b) if order == "MDY" else (y, b, a) for a, b, y in pairs]
        return sum(1 for x, y in zip(seq, seq[1:], strict=False) if y < x)

    # Registers are mostly in date order, so the right reading has fewer steps backwards.
    # On a tie, Quicken for Windows' own default (US, month first) wins.
    return ("DMY" if disorder("DMY") < disorder("MDY") else "MDY"), False, False


def split_category(raw: str | None) -> tuple[str | None, str | None, bool]:
    """'Food:Groceries/Family' -> ('Food:Groceries', 'Family', False);
    '[Maybank]/Trip' -> ('Maybank', 'Trip', True). Empty -> (None, None, False)."""
    if raw is None:
        return None, None, False
    raw = raw.strip()
    if not raw:
        return None, None, False
    if raw.startswith("["):
        end = raw.find("]")
        if end > 0:
            name = raw[1:end].strip()
            rest = raw[end + 1 :]
            cls = rest[1:].strip() if rest.startswith("/") else None
            return name or None, cls or None, True
    cat, _, cls = raw.partition("/")
    return cat.strip() or None, cls.strip() or None, False


# ------------------------------------------------------------------ the parser


def _records(lines: list[str], start: int):
    """Yield (first_line_no, [(code, value), ...]) for each ^-terminated record."""
    rec: list[tuple[str, str]] = []
    first = start
    for offset, line in enumerate(lines):
        if not line.strip():
            continue
        if line.startswith("^"):
            yield first, rec
            rec = []
            continue
        if not rec:
            first = start + offset
        rec.append((line[0], line[1:].rstrip("\r\n")))
    if rec:
        yield first, rec


def _sections(text: str):
    """Split the file into (header, first_line_no, lines) blocks on '!' lines."""
    header: str | None = None
    body: list[str] = []
    start = 1
    for no, line in enumerate(text.splitlines(), start=1):
        if line.startswith("!"):
            if header is not None or any(x.strip() for x in body):
                yield header, start, body
            header = line.strip()
            body = []
            start = no + 1
        else:
            body.append(line)
    if header is not None or any(x.strip() for x in body):
        yield header, start, body


def _txn(first: int, rec: list[tuple[str, str]]) -> QifTxn:
    txn = QifTxn(
        line=first,
        date_raw="",
        amount=ZERO,
        cleared="U",
        number=None,
        payee=None,
        memo=None,
        category=None,
    )
    have_t = False
    split: QifSplit | None = None
    for code, value in rec:
        value_s = value.strip()
        if code == "D":
            txn.date_raw = value_s
        elif code == "T":
            txn.amount = parse_amount(value_s)
            have_t = True
        elif code == "U" and not have_t:
            txn.amount = parse_amount(value_s)
        elif code == "C":
            txn.cleared = cleared_state(value_s)
        elif code == "N":
            txn.number = value_s or None
        elif code == "P":
            txn.payee = value_s or None
        elif code == "M":
            txn.memo = value_s or None
        elif code == "L":
            txn.category = value_s or None
        elif code == "S":
            split = QifSplit(category=value_s or None, memo=None, amount=ZERO)
            txn.splits.append(split)
        elif code == "E":
            if split is None:  # a memo before any S line: start an uncategorised split
                split = QifSplit(category=None, memo=None, amount=ZERO)
                txn.splits.append(split)
            split.memo = value_s or None
        elif code == "$":
            if split is None:
                split = QifSplit(category=None, memo=None, amount=ZERO)
                txn.splits.append(split)
            split.amount = parse_amount(value_s)
        # A (address), F (reimbursable), % (split percent), K, X... are not needed.
    if not txn.date_raw:
        raise QifError(f"Line {first}: transaction without a date (D line).")
    return txn


def _inv_txn(first: int, rec: list[tuple[str, str]]) -> QifInvTxn:
    t = QifInvTxn(first, "", "", None, None, None, None, ZERO, None, "U", None, None, None)
    for code, value in rec:
        v = value.strip()
        if code == "D":
            t.date_raw = v
        elif code == "N":
            t.action = v
        elif code == "Y":
            t.security = v or None
        elif code == "I":
            t.price = parse_amount(v) if v else None
        elif code == "Q":
            t.quantity = parse_amount(v) if v else None
        elif code == "T" or (code == "U" and t.amount is None):
            t.amount = parse_amount(v) if v else None
        elif code == "O":
            t.commission = parse_amount(v) if v else ZERO
        elif code == "M":
            t.memo = v or None
        elif code == "P":
            t.payee = v or None
        elif code == "C":
            t.cleared = cleared_state(v)
        elif code == "L":
            t.transfer = v or None
        elif code == "$":
            t.transfer_amount = parse_amount(v) if v else None
    if not t.date_raw:
        raise QifError(f"Line {first}: investment transaction without a date (D line).")
    return t


def _price_lines(body: list[str]) -> list[tuple[str, Decimal, str]]:
    """!Type:Prices records: "SYMBOL",9.10," 3/28'17" (one per record)."""
    import csv

    out = []
    for line in body:
        line = line.strip()
        if not line or line.startswith("^"):
            continue
        row = next(csv.reader([line]))
        if len(row) >= 3 and row[0].strip():
            try:
                out.append((row[0].strip(), parse_amount(row[1]), row[2].strip()))
            except QifError:
                continue
    return out


def parse(text: str, date_order: str | None = None) -> QifFile:
    """Parse QIF text. ``date_order`` ("DMY"/"MDY") overrides detection."""
    accounts: dict[str, QifAccount] = {}
    categories: dict[str, QifCategory] = {}
    classes: list[str] = []
    securities: dict[str, QifSecurity] = {}
    price_rows: list[tuple[str, Decimal, str]] = []
    skipped: dict[str, int] = {}
    warnings: list[str] = []
    current: QifAccount | None = None
    seen_header = False

    for header, start, body in _sections(text):
        if header is None:
            if any(x.strip() for x in body):
                raise QifError("This is not a QIF file: it does not start with a ! header line.")
            continue
        seen_header = True
        h = header[1:].strip()
        key = h.lower()

        if key.startswith("option:") or key.startswith("clear:"):
            continue

        if key == "account":
            for _first, rec in _records(body, start):
                fields = {code: value.strip() for code, value in rec}
                name = fields.get("N")
                if not name:
                    continue
                qtype = fields.get("T", "Bank")
                acc = accounts.get(name)
                if acc is None:
                    acc = QifAccount(name=name, qtype=qtype, description=fields.get("D") or None)
                    if fields.get("L"):
                        with contextlib.suppress(QifError):
                            acc.credit_limit = parse_amount(fields["L"])
                    accounts[name] = acc
                # In the account list this ends on the last account, but the list is never
                # followed directly by a register; before a register it names that register.
                current = acc
            continue

        if not key.startswith("type:"):
            warnings.append(f"Line {start - 1}: unknown section {header!r} was skipped.")
            continue
        qtype = h[5:].strip()

        if qtype.lower() == "cat":
            for _first, rec in _records(body, start):
                fields: dict[str, str] = {}
                kind = None
                for code, value in rec:
                    if code == "I":
                        kind = "INCOME"
                    elif code == "E":
                        kind = "EXPENSE"
                    else:
                        fields[code] = value.strip()
                if fields.get("N"):
                    categories[fields["N"]] = QifCategory(
                        name=fields["N"], kind=kind, description=fields.get("D") or None
                    )
            continue

        if qtype.lower() == "class":
            for _first, rec in _records(body, start):
                for code, value in rec:
                    if code == "N" and value.strip() and value.strip() not in classes:
                        classes.append(value.strip())
            continue

        if qtype.lower() == "security":
            for _first, rec in _records(body, start):
                f = {code: value.strip() for code, value in rec}
                if f.get("N"):
                    securities[f["N"]] = QifSecurity(f["N"], f.get("S") or None, f.get("T") or None)
            continue

        if qtype.lower() == "prices":
            price_rows.extend(_price_lines(body))
            continue

        if qtype.lower() == "invst":
            if current is None:
                current = accounts.setdefault("Investments", QifAccount("Investments", "Invst"))
            if not current.is_investment:
                current.qtype = "Invst"
            for first, rec in _records(body, start):
                current.inv_txns.append(_inv_txn(first, rec))
            continue

        skip_label = next(
            (label for k, label in SKIPPED_SECTIONS.items() if k.lower() == qtype.lower()), None
        )
        if skip_label or qtype not in CASH_TYPES:
            count = sum(1 for _ in _records(body, start))
            label = skip_label or f"{qtype} records"
            skipped[label] = skipped.get(label, 0) + count
            continue

        # A register of a cash-type account.
        if current is None:
            # A single-account export has no !Account header: name it after the type.
            name = {"Bank": "Bank", "Cash": "Cash", "CCard": "Credit Card"}.get(qtype, qtype)
            current = accounts.setdefault(name, QifAccount(name=name, qtype=qtype))
            warnings.append(
                f"The file does not name its account, so it was called {name!r}. "
                "You can map it to an existing account on the next screen."
            )
        if current.qtype != qtype and current.qtype in CASH_TYPES:
            current.qtype = qtype
        for first, rec in _records(body, start):
            current.txns.append(_txn(first, rec))

    if not seen_header:
        raise QifError("This is not a QIF file: it has no ! header lines.")

    raws = [t.date_raw for a in accounts.values() for t in a.txns]
    raws += [t.date_raw for a in accounts.values() for t in a.inv_txns]
    if date_order in ("DMY", "MDY"):
        order, detected, conflict = date_order, True, False
    else:
        order, detected, conflict = detect_date_order(raws)
    if conflict:
        warnings.append(
            "Some dates only make sense day-first and others only month-first. "
            "Check the date setting in Quicken and export again."
        )
    else:
        for acc in accounts.values():
            for t in acc.txns:
                t.when = parse_date(t.date_raw, order)
            for it in acc.inv_txns:
                it.when = parse_date(it.date_raw, order)

    prices = []
    for sym, price, raw in price_rows:
        try:
            prices.append((sym, price, raw, None if conflict else parse_date(raw, order)))
        except QifError:
            warnings.append(f"A price for {sym} has an unreadable date {raw!r}; skipped.")
    return QifFile(
        securities=securities,
        prices=prices,
        accounts=accounts,
        categories=categories,
        classes=classes,
        skipped=skipped,
        warnings=warnings,
        date_order=order,
        date_order_detected=detected,
        date_order_conflict=conflict,
    )
