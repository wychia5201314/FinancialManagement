"""Bank statement CSV import: map the columns once per bank, then review and commit.

Each row becomes a transaction in the chosen account, against a category picked by a
rule, the payee's usual category, or Uncategorised. Rows already in the ledger are
spotted (the same statement row imported before, or the same amount entered by hand
within a few days). A row that is the other side of a transfer already recorded from
another account's statement completes that transfer instead of adding a new one.
"""

import csv
import hashlib
import io
import re
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.importers.qif import decode
from app.models import Account, CsvProfile, ImportBatch, ImportRule, Payee, Posting, Txn
from app.models.ledger import CATEGORY_TYPES
from app.services import audit
from app.services.ledger import (
    LedgerError,
    all_accounts,
    check_open,
    full_names,
    get_account,
    system_account,
)

ZERO = Decimal(0)
MATCH_DAYS = 3
PREVIEW_ROWS = 12
MAX_ROWS = 5000


class CsvOptionsIn(BaseModel):
    delimiter: Literal[",", ";", "\t", "|"] = ","
    skip_rows: int = Field(default=0, ge=0, le=100)
    has_header: bool = True
    date_col: int | None = Field(default=None, ge=0)
    date_order: Literal["DMY", "MDY", "YMD"] = "DMY"
    description_cols: list[int] = Field(default_factory=list, max_length=5)
    amount_mode: Literal["single", "split"] = "single"
    amount_col: int | None = Field(default=None, ge=0)
    debit_col: int | None = Field(default=None, ge=0)
    credit_col: int | None = Field(default=None, ge=0)
    negate: bool = False
    reference_col: int | None = Field(default=None, ge=0)
    save_profile: str | None = Field(default=None, max_length=100)


class CsvRowChoice(BaseModel):
    include: bool | None = None
    payee: str | None = Field(default=None, max_length=200)
    account_id: int | None = None  # category, or another account for a transfer


class CsvCommitIn(BaseModel):
    rows: dict[str, CsvRowChoice] = Field(default_factory=dict)


# --------------------------------------------------------------------------- parsing helpers

_MONTHS = {
    m: i
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1
    )
}
_MONTHS.update({"mei": 5, "ogo": 8, "okt": 10, "dis": 12})  # Bahasa Malaysia
_NUMERIC_DATE = re.compile(r"^(\d{1,4})[/.\-](\d{1,2})[/.\-](\d{1,4})")
_NAMED_DATE = re.compile(r"^(\d{1,2})[\s\-/]?([A-Za-z]{3,9})[\s\-/,]*(\d{2,4})")


def parse_date(raw: str, order: str) -> date:
    text = raw.strip()
    m = _NAMED_DATE.match(text)
    if m:
        month = _MONTHS.get(m.group(2)[:3].lower())
        if month is None:
            raise ValueError(raw)
        year = int(m.group(3))
        return date(year + 2000 if year < 100 else year, month, int(m.group(1)))
    m = _NUMERIC_DATE.match(text)
    if not m:
        raise ValueError(raw)
    a, b, c = (int(x) for x in m.groups())
    if len(m.group(1)) == 4 or order == "YMD":
        y, mo, d = a, b, c
    elif order == "MDY":
        mo, d, y = a, b, c
    else:
        d, mo, y = a, b, c
    if y < 100:
        y += 2000
    return date(y, mo, d)


def parse_amount(raw: str | None) -> Decimal | None:
    if raw is None:
        return None
    text = raw.strip().upper().replace("MYR", "").replace("RM", "").replace(",", "")
    text = text.replace(" ", "")
    if not text:
        return None
    sign = 1
    if text.endswith("DR"):
        sign, text = -1, text[:-2]
    elif text.endswith("CR"):
        text = text[:-2]
    if text.startswith("(") and text.endswith(")"):
        sign, text = -sign, text[1:-1]
    if text.endswith("-"):
        sign, text = -sign, text[:-1]
    if text.startswith("+"):
        text = text[1:]
    if text in ("", "-"):
        return None
    try:
        value = Decimal(text)
    except InvalidOperation as e:
        raise ValueError(raw) from e
    if not value.is_finite():
        raise ValueError(raw)
    return (value * sign).quantize(Decimal("0.01"))


def _sniff_delimiter(text: str) -> str:
    sample = "\n".join(text.splitlines()[:40])
    try:
        return csv.Sniffer().sniff(sample, delimiters=",;\t|").delimiter
    except csv.Error:
        return ","


def _rows(text: str, delimiter: str) -> list[list[str]]:
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    return [[c.strip() for c in row] for row in reader if any(c.strip() for c in row)]


_HEADER_HINTS = {
    "date": (
        "date",
        "tarikh",
        "transaction date",
        "trans date",
        "posting date",
        "txn date",
        "value date",
        "post date",
    ),
    "description": (
        "description",
        "transaction description",
        "details",
        "particulars",
        "keterangan",
        "transaction details",
        "narrative",
        "description 1",
        "transaction",
        "merchant",
        "description/payee",
    ),
    "amount": (
        "amount",
        "amount (rm)",
        "amount(rm)",
        "jumlah",
        "transaction amount",
        "amount (myr)",
    ),
    "debit": (
        "debit",
        "withdrawal",
        "withdrawals",
        "debit amount",
        "dr",
        "money out",
        "debit (rm)",
        "withdrawal (rm)",
        "pengeluaran",
    ),
    "credit": (
        "credit",
        "deposit",
        "deposits",
        "credit amount",
        "cr",
        "money in",
        "credit (rm)",
        "deposit (rm)",
        "simpanan",
    ),
    "reference": (
        "reference",
        "ref",
        "ref no",
        "reference no",
        "cheque no",
        "cheque",
        "reference number",
        "description 2",
    ),
}


def guess_options(text: str, account: Account) -> CsvOptionsIn:
    delimiter = _sniff_delimiter(text)
    rows = _rows(text, delimiter)
    header_at = None
    for i, row in enumerate(rows[:30]):
        cells = [c.lower() for c in row]
        if any(c in _HEADER_HINTS["date"] for c in cells):
            header_at = i
            break
    opts = CsvOptionsIn(delimiter=delimiter, skip_rows=header_at or 0, has_header=True)
    if header_at is None:
        opts.has_header = False
        return opts
    cells = [c.lower() for c in rows[header_at]]

    def find(kind: str) -> int | None:
        for i, c in enumerate(cells):
            if c in _HEADER_HINTS[kind]:
                return i
        return None

    opts.date_col = find("date")
    desc = find("description")
    opts.description_cols = [desc] if desc is not None else []
    opts.amount_col = find("amount")
    opts.debit_col, opts.credit_col = find("debit"), find("credit")
    opts.reference_col = find("reference")
    if opts.amount_col is None and (opts.debit_col is not None or opts.credit_col is not None):
        opts.amount_mode = "split"
    # Date order: a first number above 12 means day-first; a second above 12, month-first.
    body = rows[header_at + 1 : header_at + 200]
    if opts.date_col is not None:
        firsts = seconds = 0
        for r in body:
            m = _NUMERIC_DATE.match(r[opts.date_col]) if opts.date_col < len(r) else None
            if m and len(m.group(1)) <= 2:
                firsts += int(m.group(1)) > 12
                seconds += int(m.group(2)) > 12
            elif m:
                opts.date_order = "YMD"
        if seconds and not firsts:
            opts.date_order = "MDY"
    # Card statements usually show purchases as positive numbers.
    if account.type == "LIABILITY" and opts.amount_mode == "single" and opts.amount_col is not None:
        values = []
        for r in body:
            try:
                v = parse_amount(r[opts.amount_col]) if opts.amount_col < len(r) else None
            except ValueError:
                v = None
            if v is not None:
                values.append(v)
        if values and sum(1 for v in values if v > 0) > len(values) / 2:
            opts.negate = True
    return opts


# --------------------------------------------------------------------------- rules


def rule_matches(rule: ImportRule, description: str) -> bool:
    d, v = description.lower(), rule.match_value.lower()
    if rule.match_op == "equals":
        return d == v
    if rule.match_op == "starts_with":
        return d.startswith(v)
    return v in d


def find_rule(rules: list[ImportRule], description: str) -> ImportRule | None:
    return next((r for r in rules if rule_matches(r, description)), None)


def load_rules(db: Session) -> list[ImportRule]:
    return list(db.scalars(select(ImportRule).order_by(ImportRule.priority, ImportRule.id)))


# --------------------------------------------------------------------------- staging


def _cell(row: list[str], col: int | None) -> str:
    return row[col] if col is not None and col < len(row) else ""


def _clean(text: str) -> str:
    return " ".join(text.split())


def parse_rows(text: str, o: CsvOptionsIn) -> tuple[list[dict[str, Any]], list[str]]:
    rows = _rows(text, o.delimiter)[o.skip_rows :]
    if o.has_header and rows:
        rows = rows[1:]
    out: list[dict[str, Any]] = []
    errors: list[str] = []
    if o.date_col is None:
        return [], ["Choose the date column."]
    if o.amount_mode == "single" and o.amount_col is None:
        return [], ["Choose the amount column."]
    if o.amount_mode == "split" and o.debit_col is None and o.credit_col is None:
        return [], ["Choose the debit and/or credit columns."]
    seen: Counter = Counter()
    for no, row in enumerate(rows[:MAX_ROWS], start=1):
        raw_date = _cell(row, o.date_col)
        try:
            when = parse_date(raw_date, o.date_order)
        except ValueError:
            # Statements often end with totals or notes; skip rows without a date.
            if any(ch.isdigit() for ch in raw_date):
                errors.append(f"Row {no}: {raw_date!r} is not a date; the row was skipped.")
            continue
        try:
            if o.amount_mode == "single":
                amount = parse_amount(_cell(row, o.amount_col))
            else:
                debit = parse_amount(_cell(row, o.debit_col)) or ZERO
                credit = parse_amount(_cell(row, o.credit_col)) or ZERO
                amount = abs(credit) - abs(debit)
        except ValueError as e:
            errors.append(f"Row {no}: {e.args[0]!r} is not an amount; the row was skipped.")
            continue
        if amount is None or amount == ZERO:
            continue
        if o.negate:
            amount = -amount
        description = (
            _clean(" ".join(_cell(row, c) for c in o.description_cols)) or "(no description)"
        )
        reference = _clean(_cell(row, o.reference_col))[:64] or None
        key = f"{when.isoformat()}|{amount}|{description.lower()}|{reference or ''}"
        seen[key] += 1
        out.append(
            {
                "row": no,
                "date": when,
                "amount": amount,
                "description": description,
                "reference": reference,
                "key": key,
                "occurrence": seen[key],
            }
        )
    if len(rows) > MAX_ROWS:
        errors.append(f"Only the first {MAX_ROWS} rows were read. Split the file.")
    return out, errors


def import_ref(account_id: int, key: str, occurrence: int) -> str:
    return hashlib.sha256(f"{account_id}|{key}|{occurrence}".encode()).hexdigest()[:40]


def _money_ids(db: Session) -> set[int]:
    return set(
        db.scalars(
            select(Account.id).where(Account.type.in_(("ASSET", "LIABILITY")), ~Account.is_closed)
        )
    )


def build_rows(db: Session, batch: ImportBatch) -> dict[str, Any]:
    o = CsvOptionsIn(
        **{k: v for k, v in batch.options.items() if k not in ("save_profile", "pdf", "pdf_notes")}
    )
    account = get_account(db, batch.account_id) if batch.account_id else None
    if account is None:
        raise LedgerError("The account for this statement no longer exists.", 409)
    parsed, errors = parse_rows(batch.raw_text, o)
    all_rows = _rows(batch.raw_text, o.delimiter)
    start = o.skip_rows
    header = all_rows[start] if o.has_header and len(all_rows) > start else None
    width = max((len(r) for r in all_rows[start : start + 50]), default=0)
    columns = [
        (header[i] if header and i < len(header) and header[i] else f"Column {i + 1}")
        for i in range(width)
    ]
    preview = all_rows[start + (1 if header else 0) : start + (1 if header else 0) + PREVIEW_ROWS]

    rows_out: list[dict[str, Any]] = []
    if parsed:
        rows_out = _match(db, account, parsed)
    counts = Counter(r["status"] for r in rows_out)
    return {
        "columns": columns,
        "preview": preview,
        "rows": rows_out,
        "counts": {
            "rows": len(rows_out),
            "new": counts["new"],
            "duplicate": counts["duplicate"],
            "transfer": counts["transfer"],
            "money_in": str(
                sum((Decimal(r["amount"]) for r in rows_out if Decimal(r["amount"]) > 0), ZERO)
            ),
            "money_out": str(
                sum((Decimal(r["amount"]) for r in rows_out if Decimal(r["amount"]) < 0), ZERO)
            ),
        },
        "first_date": min((r["date"] for r in rows_out), default=None),
        "last_date": max((r["date"] for r in rows_out), default=None),
        "warnings": (batch.options.get("pdf_notes") or []) + errors[:40],
    }


def _match(db: Session, account: Account, parsed: list[dict[str, Any]]) -> list[dict[str, Any]]:
    lo = min(r["date"] for r in parsed) - timedelta(days=MATCH_DAYS)
    hi = max(r["date"] for r in parsed) + timedelta(days=MATCH_DAYS)
    refs = {import_ref(account.id, r["key"], r["occurrence"]): r for r in parsed}
    known_refs = set(
        db.scalars(select(Txn.import_ref).where(Txn.import_ref.in_(refs), Txn.status == "POSTED"))
    )
    # Postings already in this account in the date range: possible hand-entered duplicates.
    own = list(
        db.execute(
            select(Posting.id, Txn.id, Txn.txn_date, Posting.amount, Txn.import_ref)
            .join(Txn, Txn.id == Posting.txn_id)
            .where(
                Posting.account_id == account.id,
                Txn.status == "POSTED",
                Txn.txn_date.between(lo, hi),
            )
        )
    )
    claimed: set[int] = set()
    # Transfers recorded from another account's statement, still waiting for this side:
    # a two-posting transaction whose other leg is in Uncategorised.
    uncat = {
        system_account(db, "UNCATEGORISED_EXPENSE").id,
        system_account(db, "UNCATEGORISED_INCOME").id,
    }
    money = _money_ids(db) - {account.id}
    candidates = list(
        db.scalars(
            select(Txn)
            .join(Posting, Posting.txn_id == Txn.id)
            .where(
                Txn.status == "POSTED",
                Txn.txn_date.between(lo, hi),
                Posting.account_id.in_(uncat),
            )
            .options(selectinload(Txn.postings))
        ).unique()
    )
    names = {a.id: a.name for a in all_accounts(db)}
    rules = load_rules(db)
    payees = {p.name.lower(): p for p in db.scalars(select(Payee))}
    uncat_exp, uncat_inc = (
        system_account(db, "UNCATEGORISED_EXPENSE").id,
        system_account(db, "UNCATEGORISED_INCOME").id,
    )

    out = []
    for r in sorted(parsed, key=lambda x: (x["date"], x["row"])):
        ref = import_ref(account.id, r["key"], r["occurrence"])
        status, match_txn, match_posting, note = "new", None, None, None
        if ref in known_refs:
            status, note = "duplicate", "Imported before from a statement."
        else:
            best = None
            for pid, tid, d, amt, iref in own:
                if pid in claimed or amt != r["amount"] or iref:
                    continue
                gap = abs((d - r["date"]).days)
                if gap <= MATCH_DAYS and (best is None or gap < best[0]):
                    best = (gap, pid, tid, d)
            if best:
                claimed.add(best[1])
                status, match_txn = "duplicate", best[2]
                note = f"Already in the register on {best[3]:%d/%m/%Y}."
        if status == "new":
            for t in candidates:
                if len(t.postings) != 2 or t.id in claimed:
                    continue
                mine = next((p for p in t.postings if p.account_id in uncat), None)
                other = next((p for p in t.postings if p.account_id in money), None)
                if mine is None or other is None:
                    continue
                # The other account's leg is the mirror of this row; the Uncategorised
                # leg (same sign as this row) becomes this account's posting.
                if other.amount != -r["amount"] or abs((t.txn_date - r["date"]).days) > MATCH_DAYS:
                    continue
                claimed.add(t.id)
                status, match_txn, match_posting = "transfer", t.id, mine.id
                note = f"Completes the transfer from {names.get(other.account_id)}."
                break
        rule = find_rule(rules, r["description"])
        payee = rule.set_payee if rule and rule.set_payee else r["description"][:200]
        category = rule.set_account_id if rule else None
        if category is None:
            known = payees.get(payee.lower())
            if known and known.default_account_id:
                category = known.default_account_id
        if category is None:
            category = uncat_exp if r["amount"] < 0 else uncat_inc
        out.append(
            {
                "row": r["row"],
                "date": r["date"].isoformat(),
                "amount": str(r["amount"]),
                "description": r["description"],
                "reference": r["reference"],
                "import_ref": ref,
                "status": status,
                "note": note,
                "include": status != "duplicate",
                "payee": payee,
                "account_id": category,
                "rule_id": rule.id if rule else None,
                "match_txn_id": match_txn,
                "match_posting_id": match_posting,
            }
        )
    return out


def stage(
    db: Session,
    filename: str,
    data: bytes,
    account_id: int,
    profile_id: int | None,
    user_id: int,
) -> ImportBatch:
    account = get_account(db, account_id)
    if account.type not in ("ASSET", "LIABILITY") or account.is_closed:
        raise LedgerError("Choose an open bank, card or other account for the statement.")
    text = decode(data)
    if profile_id is not None:
        profile = db.get(CsvProfile, profile_id)
        if profile is None:
            raise LedgerError("CSV profile not found.", 404)
        opts = CsvOptionsIn(**profile.options)
    else:
        opts = guess_options(text, account)
    batch = ImportBatch(
        kind="CSV",
        filename=filename[:255],
        raw_text=text,
        status="STAGED",
        account_id=account.id,
        options=opts.model_dump(exclude={"save_profile"}),
    )
    batch.staged = build_rows(db, batch)
    db.add(batch)
    db.flush()
    audit.record(
        db,
        "import.staged",
        user_id=user_id,
        entity="import_batch",
        entity_id=batch.id,
        after={"filename": batch.filename, "kind": "CSV", "account_id": account.id},
    )
    return batch


def stage_pdf(
    db: Session, filename: str, data: bytes, account_id: int, password: str, user_id: int
) -> ImportBatch:
    """A PDF statement, read into the same rows as a CSV statement."""
    from app.services import pdf_statement

    account = get_account(db, account_id)
    if account.type not in ("ASSET", "LIABILITY") or account.is_closed:
        raise LedgerError("Choose an open bank, card or other account for the statement.")
    if not data.startswith(b"%PDF"):
        raise LedgerError("This isn't a PDF file.")
    parsed = pdf_statement.parse(data, password, is_card=account.type == "LIABILITY")
    if not parsed["rows"]:
        raise LedgerError(
            "No transactions were found in this PDF. If it is a statement, export it as CSV "
            "from online banking instead, or send a sample (with the numbers changed) to have "
            "its layout added."
        )
    opts = CsvOptionsIn(
        delimiter=",",
        has_header=True,
        date_col=0,
        date_order="YMD",
        description_cols=[1],
        amount_mode="single",
        amount_col=2,
    )
    notes = list(parsed["warnings"])
    if parsed["check"] and parsed["check"]["agrees"]:
        c = parsed["check"]
        notes.insert(
            0,
            f"Checked: the rows agree with the statement's opening ({Decimal(c['opening']):,.2f}) "
            f"and closing ({Decimal(c['closing']):,.2f}) balance.",
        )
    batch = ImportBatch(
        kind="CSV",
        filename=filename[:255],
        raw_text=pdf_statement.to_csv(parsed["rows"]),
        status="STAGED",
        account_id=account.id,
        options={
            **opts.model_dump(exclude={"save_profile"}),
            "pdf": {"check": parsed["check"], "statement_date": parsed["statement_date"]},
            "pdf_notes": notes,
        },
    )
    batch.staged = build_rows(db, batch)
    db.add(batch)
    db.flush()
    audit.record(
        db,
        "import.staged",
        user_id=user_id,
        entity="import_batch",
        entity_id=batch.id,
        after={"filename": batch.filename, "kind": "PDF", "account_id": account.id},
    )
    return batch


def set_options(db: Session, batch_id: int, body: CsvOptionsIn) -> ImportBatch:
    batch = db.get(ImportBatch, batch_id)
    if batch is None or batch.kind != "CSV":
        raise LedgerError("Import not found.", 404)
    if batch.status != "STAGED":
        raise LedgerError("This import has already been committed.", 409)
    keep = {k: batch.options[k] for k in ("pdf", "pdf_notes") if k in batch.options}
    batch.options = {**body.model_dump(exclude={"save_profile"}), **keep}
    if body.save_profile:
        name = _clean(body.save_profile)
        profile = db.scalar(select(CsvProfile).where(func.lower(CsvProfile.name) == name.lower()))
        if profile is None:
            profile = CsvProfile(name=name, options=batch.options)
            db.add(profile)
        else:
            profile.options = batch.options
    batch.staged = build_rows(db, batch)
    return batch


# --------------------------------------------------------------------------- commit


def commit(db: Session, batch_id: int, body: CsvCommitIn, user_id: int) -> ImportBatch:
    batch = db.get(ImportBatch, batch_id)
    if batch is None or batch.kind != "CSV":
        raise LedgerError("Import not found.", 404)
    if batch.status != "STAGED":
        raise LedgerError("This import has already been committed.", 409)
    account = get_account(db, batch.account_id) if batch.account_id else None
    if account is None or account.is_closed:
        raise LedgerError("The statement's account is missing or closed.", 409)
    # Match again: the ledger may have changed since the file was uploaded.
    staged = build_rows(db, batch)

    def wanted(r: dict[str, Any]) -> bool:
        choice = body.rows.get(str(r["row"]))
        return r["include"] if choice is None or choice.include is None else choice.include

    check_open(db, *(date.fromisoformat(r["date"]) for r in staged["rows"] if wanted(r)))
    accounts = {a.id: a for a in all_accounts(db)}
    names = full_names(list(accounts.values()))
    payees = {p.name.lower(): p for p in db.scalars(select(Payee))}
    created = transfers = skipped = 0
    matched: list[dict[str, Any]] = []
    for r in staged["rows"]:
        choice = body.rows.get(str(r["row"])) or CsvRowChoice()
        include = r["include"] if choice.include is None else choice.include
        if not include:
            skipped += 1
            continue
        amount = Decimal(r["amount"])
        when = date.fromisoformat(r["date"])
        if r["status"] == "transfer" and choice.account_id is None:
            posting = db.get(Posting, r["match_posting_id"])
            if posting is not None:
                matched.append(
                    {
                        "posting_id": posting.id,
                        "old_account_id": posting.account_id,
                        "new_account_id": account.id,
                        "old_cleared": posting.cleared,
                    }
                )
                posting.account_id = account.id
                if posting.cleared == "U":
                    posting.cleared = "C"
                transfers += 1
                continue
        target_id = choice.account_id or r["account_id"]
        target = accounts.get(target_id)
        if target is None or target.id == account.id or target.system_code == "OPENING_BALANCE":
            raise LedgerError(f"Row {r['row']}: choose a category or another account.")
        if target.is_closed:
            raise LedgerError(f"Row {r['row']}: {names[target.id]!r} is closed.")
        payee_name = _clean(choice.payee or r["payee"] or "")[:200] or None
        payee = None
        if payee_name:
            payee = payees.get(payee_name.lower())
            if payee is None:
                payee = Payee(name=payee_name, import_batch_id=batch.id)
                db.add(payee)
                payees[payee_name.lower()] = payee
            if (
                payee.default_account_id is None
                and target.type in CATEGORY_TYPES
                and (target.system_code is None)
            ):
                payee.default_account_id = target.id
        memo = r["description"] if payee_name and payee_name != r["description"] else None
        db.add(
            Txn(
                txn_date=when,
                payee=payee,
                memo=memo,
                reference=r["reference"],
                status="POSTED",
                import_batch_id=batch.id,
                import_ref=r["import_ref"],
                postings=[
                    Posting(account_id=account.id, amount=amount, cleared="C"),
                    Posting(account_id=target.id, amount=-amount, cleared="U"),
                ],
            )
        )
        created += 1
    db.flush()
    batch.status = "COMMITTED"
    batch.committed_at = datetime.now(UTC)
    batch.staged = staged
    batch.result = {
        "transactions": created,
        "transfers_completed": transfers,
        "skipped": skipped,
        "matched": matched,
    }
    audit.record(
        db,
        "import.committed",
        user_id=user_id,
        entity="import_batch",
        entity_id=batch.id,
        after={"transactions": created, "transfers_completed": transfers, "skipped": skipped},
    )
    return batch
