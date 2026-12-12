"""PDF bank and card statements: turn the transaction lines into rows to import.

Malaysian banks send statements as PDFs (often protected with a password such as your
IC number or date of birth). This reads the text with its layout, finds the lines that
start with a date and end with amounts, and works out whether each is money in or out:

- from a sign the bank prints: ``1,000.00+`` / ``50.00-``, ``CR`` / ``DR``, ``(50.00)``;
- else from the running balance printed beside it (the change from the line before);
- else from which column the amount sits in (withdrawal or deposit), learnt from the
  lines where the balance settled it;
- else, for a card, a plain amount is a charge; for a bank account, it is flagged.

Dates without a year (``02 DEC``, ``02/12``) take it from the statement date. When the
statement shows its opening and closing balance, the rows are checked against them.

The result is a small CSV (date, description, amount, balance) that goes through the
same review, duplicate check, rules and undo as a CSV statement. Neither the PDF nor
its password is kept.
"""

import io
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any

from app.services.ledger import LedgerError

ZERO = Decimal(0)

MONTHS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6, "jul": 7, "aug": 8,
    "sep": 9, "oct": 10, "nov": 11, "dec": 12,
    "peb": 2, "mac": 3, "mei": 5, "ogo": 8, "okt": 10, "dis": 12,
}  # fmt: skip

# A date at the start of a line: 01/12/2026, 01/12/26, 01/12, 01 DEC 2026, 01DEC, 01-Dec-26
LEAD_DATE = re.compile(
    r"^\s*(?P<d>\d{1,2})(?:(?P<sep>[/\-.])(?P<m>\d{1,2})(?:(?P=sep)(?P<y>\d{2,4}))?"
    r"|[\s\-]?(?P<mon>[A-Za-z]{3})[A-Za-z]*(?:[\s,]+(?P<y2>\d{4})|-(?P<y3>\d{2}))?)(?![\d/])"
)
MONEY = re.compile(
    r"(?<![\w.,/])(?P<neg>-|\()?\s?(?:RM\s?)?(?P<num>\d{1,3}(?:,\d{3})*|\d+)\.(?P<dec>\d{2})"
    r"(?P<close>\))?\s?(?P<sign>[+-](?![\d])|CR\b|DR\b|Cr\b|Dr\b)?"
)
OPENING = re.compile(
    r"beginning\s+balance|opening\s+balance|balance\s+(?:b/?f|brought\s+forward|from\s+previous)"
    r"|previous\s+(?:statement\s+)?balance|baki\s+(?:mula|awal|dibawa)|balance\s+as\s+at",
    re.I,
)
CLOSING = re.compile(
    r"ending\s+balance|closing\s+balance|balance\s+c/?f|new\s+balance|baki\s+(?:akhir|penutup)"
    r"|total\s+(?:outstanding\s+)?balance|current\s+balance",
    re.I,
)
STATEMENT_DATE = re.compile(
    r"(?:statement\s+date|tarikh\s+penyata|date\s+of\s+statement|statement\s+period.*?to)"
    r"\s*[:\-]?\s*(\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}|\d{1,2}\s+[A-Za-z]{3,9}\s+\d{2,4})",
    re.I,
)
SKIP_LINE = re.compile(
    r"page\s+\d|muka\s+surat|total\s+(?:debit|credit|withdrawal|deposit)|jumlah"
    r"|minimum\s+payment|payment\s+due|bayaran\s+minimum",
    re.I,
)
COL_GAP = "   "  # how a wide gap between words (a column break) is kept


@dataclass
class Line:
    text: str
    amounts: list[tuple[Decimal, str | None, float]]  # value, printed sign, x position
    page: int


@dataclass
class Row:
    when: date
    description: str
    amount: Decimal | None  # signed: money in is positive
    balance: Decimal | None
    raw: list[tuple[Decimal, str | None, float]]
    sure: bool = False
    notes: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- the text


def read_lines(data: bytes, password: str = "") -> list[tuple[str, list[tuple[str, float]], int]]:
    """Each printed line: its text, and its words with their x position."""
    from pdfminer.high_level import extract_pages
    from pdfminer.layout import LAParams, LTChar, LTTextContainer
    from pdfminer.pdfdocument import PDFPasswordIncorrect

    out = []
    try:
        pages = extract_pages(io.BytesIO(data), password=password, laparams=LAParams())
        for pno, page in enumerate(pages, start=1):
            chars = _chars(page, LTChar, LTTextContainer)
            rows: dict[int, list] = {}
            for c in chars:
                if not c.get_text().strip():
                    continue
                key = round(c.y0 / 3)
                rows.setdefault(key, []).append(c)
            for key in sorted(rows, reverse=True):
                cs = sorted(rows[key], key=lambda c: c.x0)
                words: list[tuple[str, float]] = []
                text, word, wx, last = "", "", 0.0, None
                for c in cs:
                    w = max(c.width, 1.0)
                    gap = c.x0 - last.x1 if last is not None else 0
                    if last is not None and gap > w * 0.25:
                        words.append((word, wx))
                        text += word + (COL_GAP if gap > w * 1.8 else " ")
                        word = ""
                    if not word:
                        wx = c.x0
                    word += c.get_text()
                    last = c
                if word:
                    words.append((word, wx))
                    text += word
                out.append((text.strip(), words, pno))
    except PDFPasswordIncorrect:
        raise LedgerError(
            "This statement is protected with a password. Enter it (it isn't saved).", 422
        ) from None
    except LedgerError:
        raise
    except Exception as e:
        raise LedgerError(f"The PDF couldn't be read ({type(e).__name__}).") from None
    if not any(t for t, _, _ in out):
        raise LedgerError(
            "This PDF has no text to read (a scanned image?). Ask the bank for an e-statement."
        )
    return out


def _chars(page, char_type, container_type) -> list:
    out: list = []
    stack = [el for el in page if isinstance(el, container_type)]
    while stack:
        obj = stack.pop()
        if isinstance(obj, char_type):
            out.append(obj)
        elif hasattr(obj, "__iter__"):
            stack.extend(obj)
    return out


def _money(text: str, words: list[tuple[str, float]]) -> list[tuple[Decimal, str | None, float]]:
    found = []
    for m in MONEY.finditer(text):
        v = Decimal(m["num"].replace(",", "") + "." + m["dec"])
        sign = m["sign"].upper() if m["sign"] else None
        if m["neg"] == "-" or (m["neg"] == "(" and m["close"]):
            sign = "-"
        token = m["num"]
        x = next((wx for w, wx in words if token in w), 0.0)
        found.append((v, sign, x))
    return found


def _year(y: str) -> int:
    n = int(y)
    return n + 2000 if n < 100 else n


def statement_date(text: str) -> date | None:
    m = STATEMENT_DATE.search(text)
    if not m:
        return None
    s = m[1]
    parts = re.split(r"[/\-.\s]+", s.strip())
    try:
        if parts[1].isdigit():
            return date(_year(parts[2]), int(parts[1]), int(parts[0]))
        return date(_year(parts[2]), MONTHS[parts[1][:3].lower()], int(parts[0]))
    except (KeyError, ValueError, IndexError):
        return None


def lead_date(text: str, stmt: date | None) -> tuple[date, str] | None:
    m = LEAD_DATE.match(text)
    if not m:
        return None
    try:
        day = int(m["d"])
        if m["mon"]:
            month = MONTHS.get(m["mon"].lower())
            if not month:
                return None
            y = m["y2"] or m["y3"]
        else:
            month, y = int(m["m"]), m["y"]
        if y:
            year = _year(y)
        elif stmt:
            year = stmt.year if month <= stmt.month else stmt.year - 1
        else:
            return None
        return date(year, month, day), text[m.end() :]
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- the rows


def parse(data: bytes, password: str, is_card: bool) -> dict[str, Any]:
    lines = read_lines(data, password)
    full = "\n".join(t for t, _, _ in lines)
    stmt = statement_date(full)
    opening = closing = None
    rows: list[Row] = []
    for text, words, _pno in lines:
        if not text:
            continue
        amounts = _money(text, words)
        if OPENING.search(text) and amounts and opening is None:
            v, s, _ = amounts[-1]
            opening = -v if s in ("-", "DR") and not is_card else v
            continue
        if CLOSING.search(text) and amounts:
            v, s, _ = amounts[-1]
            closing = -v if s in ("-", "DR") and not is_card else v
            continue
        dated = lead_date(text, stmt)
        if dated:
            when, rest = dated
            # A second date (posting date on card statements) is not part of the text.
            second = lead_date(rest.strip(), stmt)
            if second:
                rest = second[1]
            if not amounts:
                # The amounts may be on the next line; keep the text for now.
                rows.append(Row(when, _desc(rest), None, None, []))
                continue
            rows.append(Row(when, _desc(rest), None, None, amounts))
        elif rows and not SKIP_LINE.search(text):
            last = rows[-1]
            if not last.raw and amounts:
                last.raw = amounts
                last.description = (last.description + " " + _desc(text)).strip()
            elif not amounts and len(last.description) < 160 and len(text) < 80:
                last.description = (last.description + " " + _desc(text)).strip()
    rows = [r for r in rows if r.raw]
    warnings = _signs(rows, opening, is_card)
    total = sum((r.amount for r in rows if r.amount is not None), ZERO)
    check = None
    if opening is not None and closing is not None:
        # A card statement's balances are amounts owed; money in reduces what is owed.
        expected = (opening - closing) if is_card else (closing - opening)
        check = {
            "opening": str(opening),
            "closing": str(closing),
            "rows_total": str(total),
            "agrees": total == expected,
        }
        if total != expected:
            warnings.insert(
                0,
                f"The rows add up to {total:,.2f}, but the statement's balances moved by "
                f"{expected:,.2f}: check the rows marked as guessed, or lines that weren't read.",
            )
    return {
        "rows": rows,
        "statement_date": stmt.isoformat() if stmt else None,
        "check": check,
        "warnings": warnings,
    }


def _desc(s: str) -> str:
    s = MONEY.sub("", s)
    return re.sub(r"\s{2,}", " ", s).strip(" -:")


def _signs(rows: list[Row], opening: Decimal | None, is_card: bool) -> list[str]:
    warnings: list[str] = []
    prev = opening
    # 1. printed signs and running balances
    for r in rows:
        vals = r.raw
        if is_card:
            # Card statements show no running balance; a foreign amount may come first.
            amt_v, amt_s, amt_x = vals[-1]
        else:
            amt_v, amt_s, amt_x = vals[0] if len(vals) >= 2 else vals[-1]
            if len(vals) >= 2:
                bal = vals[-1][0]
                r.balance = -bal if vals[-1][1] in ("-", "DR") else bal
        if amt_s in ("+", "CR"):
            r.amount, r.sure = amt_v, True
        elif amt_s in ("-", "DR"):
            r.amount, r.sure = -amt_v, True
        elif r.balance is not None and prev is not None:
            delta = (r.balance - prev) if not is_card else (prev - r.balance)
            if abs(delta) == amt_v:
                r.amount, r.sure = delta, True
        if is_card and r.amount is None and amt_s is None:
            r.amount, r.sure = -amt_v, True  # a plain amount on a card statement is a charge
        r.raw = [(amt_v, amt_s, amt_x)]
        if r.balance is not None:
            prev = r.balance
    # 2. columns: the x position of withdrawals and deposits, learnt from settled rows
    outs = [r.raw[0][2] for r in rows if r.sure and r.amount is not None and r.amount < 0]
    ins = [r.raw[0][2] for r in rows if r.sure and r.amount is not None and r.amount > 0]
    if outs and ins:
        out_x, in_x = sum(outs) / len(outs), sum(ins) / len(ins)
        if abs(out_x - in_x) > 20:
            for r in rows:
                if r.amount is None:
                    x = r.raw[0][2]
                    r.amount = -r.raw[0][0] if abs(x - out_x) < abs(x - in_x) else r.raw[0][0]
    # 3. what is left is a guess
    guessed = 0
    for r in rows:
        if r.amount is None:
            r.amount = -r.raw[0][0]
            r.notes.append("guessed")
            guessed += 1
    if guessed:
        warnings.append(
            f"{guessed} row(s) had no sign or balance to show money in or out; they were "
            "taken as money out. Check them in the list below."
        )
    return warnings


def to_csv(rows: list[Row]) -> str:
    out = io.StringIO()
    import csv

    w = csv.writer(out)
    w.writerow(["Date", "Description", "Amount", "Balance", "Note"])
    for r in rows:
        w.writerow(
            [
                r.when.isoformat(),
                r.description or "(no description)",
                f"{r.amount:.2f}",
                f"{r.balance:.2f}" if r.balance is not None else "",
                ", ".join(r.notes),
            ]
        )
    return out.getvalue()
