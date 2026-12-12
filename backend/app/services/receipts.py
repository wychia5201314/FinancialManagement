"""Receipts: store a photo or PDF, read its text, and find the merchant, date and total.

Text is read on the server with Tesseract (English and Malay), so receipts never leave
it. PDF e-receipts (Grab, Shopee, TNB, utility bills) already carry their text, which
is read directly. The reading is a suggestion that is always shown for checking.
"""

import hashlib
import io
import logging
import re
import shutil
import subprocess
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Account, Attachment, Payee, Posting, Txn
from app.services import audit
from app.services.ledger import LedgerError, get_txn

log = logging.getLogger(__name__)

MAX_BYTES = 10 * 1024 * 1024
MAGIC = {
    b"\xff\xd8\xff": "image/jpeg",
    b"\x89PNG\r\n\x1a\n": "image/png",
    b"%PDF-": "application/pdf",
}
OCR_TIMEOUT = 45

# Words that label the amount to pay, best first. Amounts next to other "total"
# words (subtotal, total qty, total savings) are not the total.
TOTAL_WORDS = [
    r"grand\s*total",
    r"total\s*amount\s*(?:due|payable)?",
    r"amount\s*(?:due|payable)",
    r"nett?\s*total",
    r"total\s*(?:incl|inclusive|termasuk)\w*\.?\s*(?:of\s*)?(?:sst|gst|tax|cukai)?",
    r"total\s*\(?rm\)?",
    r"jumlah\s*(?:besar|bayaran|keseluruhan)?",
    r"total",
]
NOT_TOTAL = re.compile(
    r"\b(?:qty|quantity|items?|item\(s\)|savings?|discount|tax|sst|gst|service\s*charge"
    r"|rounding|change|baki|tunai|cash|tendered|paid|points?|excl\w*|before)\b",
    re.I,
)
AMOUNT = re.compile(r"(?<![\d.])(?:RM\s*)?(\d{1,3}(?:,\d{3})+|\d+)[.,](\d{2})(?!\d)")
MONTHS = {
    m: i + 1
    for i, names in enumerate(
        [
            ("jan",),
            ("feb", "peb"),
            ("mar", "mac"),
            ("apr",),
            ("may", "mei"),
            ("jun",),
            ("jul", "julai"),
            ("aug", "ogo", "ogos"),
            ("sep", "sept"),
            ("oct", "okt"),
            ("nov",),
            ("dec", "dis"),
        ]
    )
    for m in names
}
DATE_PATTERNS = [
    # 31/12/2026, 31-12-26, 31.12.2026 (day first, as in Malaysia)
    re.compile(r"(?<!\d)(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{4}|\d{2})(?!\d)"),
    # 2026-12-31
    re.compile(r"(?<!\d)(\d{4})-(\d{1,2})-(\d{1,2})(?!\d)"),
    # 31 Dec 2026, 31-Dec-26, 31 Disember 2026
    re.compile(r"(?<!\d)(\d{1,2})[\s\-]*([A-Za-z]{3,9})[\s\-,]*(\d{4}|\d{2})(?!\d)"),
]
COMPANY_NOISE = re.compile(
    r"\(\s*\d[\d\-A-Z]*\s*\)|\b(?:sdn\.?\s*bhd\.?|bhd\.?|berhad|enterprise|plt|co\.?\s*no\.?.*)$",
    re.I,
)


# --------------------------------------------------------------------------- reading


def sniff(data: bytes) -> str:
    for magic, kind in MAGIC.items():
        if data.startswith(magic):
            return kind
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    raise LedgerError("Only photos (JPEG, PNG, WebP) and PDF files can be attached.")


def ocr_available() -> bool:
    return shutil.which("tesseract") is not None


def ocr_image(data: bytes, psm: int = 6) -> str:
    if not ocr_available():
        raise LedgerError("Reading receipts needs Tesseract, which isn't installed on the server.")
    langs = "eng+msa" if _has_lang("msa") else "eng"
    try:
        r = subprocess.run(  # noqa: S603 - fixed arguments, data on stdin
            ["tesseract", "stdin", "stdout", "-l", langs, "--psm", str(psm)],  # noqa: S607
            input=data,
            capture_output=True,
            timeout=OCR_TIMEOUT,
            check=False,
        )
    except subprocess.TimeoutExpired:
        raise LedgerError("Reading the receipt took too long.") from None
    if r.returncode != 0:
        log.warning("tesseract failed: %s", r.stderr[-500:])
        raise LedgerError("The receipt's text couldn't be read.")
    return r.stdout.decode("utf-8", "replace")


_langs: set[str] | None = None


def _has_lang(code: str) -> bool:
    global _langs
    if _langs is None:
        try:
            out = subprocess.run(  # noqa: S603
                ["tesseract", "--list-langs"],  # noqa: S607
                capture_output=True,
                timeout=10,
                check=False,
            ).stdout.decode()
            _langs = set(out.split()[1:]) if out else set()
        except (OSError, subprocess.TimeoutExpired):
            _langs = set()
    return code in _langs


def pdf_text(data: bytes, password: str = "") -> str:
    from pdfminer.high_level import extract_text
    from pdfminer.pdfdocument import PDFPasswordIncorrect

    try:
        return extract_text(io.BytesIO(data), password=password, maxpages=20)
    except PDFPasswordIncorrect:
        raise LedgerError("This PDF needs a password.", 422) from None
    except Exception as e:  # pdfminer raises many kinds of errors on odd files
        raise LedgerError(f"The PDF couldn't be read ({type(e).__name__}).") from None


def read_text(data: bytes, kind: str) -> str:
    return pdf_text(data) if kind == "application/pdf" else ocr_image(data)


# --------------------------------------------------------------------------- parsing


def _amount(m: re.Match) -> Decimal:
    return Decimal(m.group(1).replace(",", "") + "." + m.group(2))


def find_total(lines: list[str]) -> Decimal | None:
    for word in TOTAL_WORDS:
        pat = re.compile(word, re.I)
        for i, line in enumerate(lines):
            m = pat.search(line)
            if not m:
                continue
            before, rest = line[: m.start()], line[: m.start()] + line[m.end() :]
            if re.search(r"sub\s*-?\s*$", before, re.I) or NOT_TOTAL.search(rest):
                continue
            # the amount is on the same line, or alone on the next one
            for candidate in (line, lines[i + 1] if i + 1 < len(lines) else ""):
                amounts = list(AMOUNT.finditer(candidate))
                if amounts:
                    return _amount(amounts[-1])
    # No label: the largest amount shown with RM.
    rm = [_amount(m) for line in lines for m in AMOUNT.finditer(line) if "RM" in line.upper()]
    return max(rm) if rm else None


def _year(y: str) -> int:
    n = int(y)
    return n + 2000 if n < 100 else n


def find_date(text: str, today: date) -> date | None:
    found: list[date] = []
    for i, pat in enumerate(DATE_PATTERNS):
        for m in pat.finditer(text):
            try:
                if i == 0:
                    d = date(_year(m[3]), int(m[2]), int(m[1]))
                elif i == 1:
                    d = date(int(m[1]), int(m[2]), int(m[3]))
                else:
                    month = MONTHS.get(m[2][:3].lower()) or MONTHS.get(m[2].lower())
                    if not month:
                        continue
                    d = date(_year(m[3]), month, int(m[1]))
            except ValueError:
                continue
            if today - timedelta(days=3650) <= d <= today + timedelta(days=1):
                found.append(d)
    return found[0] if found else None


def find_merchant(lines: list[str], payees: list[str]) -> tuple[str | None, str | None]:
    """The merchant: a known payee named on the receipt, else its first proper line."""
    upper = "\n".join(lines).upper()
    known = sorted(
        (p for p in payees if len(p) >= 3 and re.search(rf"\b{re.escape(p.upper())}\b", upper)),
        key=len,
        reverse=True,
    )
    if known:
        return known[0], known[0]
    for line in lines[:8]:
        letters = sum(c.isalpha() for c in line)
        if letters < 3 or letters < len(line) * 0.5:
            continue
        if re.search(r"tel|fax|www|http|@|invoice|receipt|resit|gst|sst|reg\b|no\.", line, re.I):
            continue
        name = COMPANY_NOISE.sub("", line).strip(" .,-*")
        if len(name) >= 3:
            return name.title() if name.isupper() else name, None
    return None, None


def parse_receipt(text: str, today: date, payees: list[str] | None = None) -> dict[str, Any]:
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in text.splitlines()]
    lines = [ln for ln in lines if ln]
    total = find_total(lines)
    when = find_date(text, today)
    merchant, payee = find_merchant(lines, payees or [])
    return {
        "merchant": merchant,
        "payee": payee,  # set when the merchant is an existing payee
        "date": when.isoformat() if when else None,
        "total": str(total) if total is not None else None,
    }


# --------------------------------------------------------------------------- storage


def attachment_out(a: Attachment) -> dict[str, Any]:
    return {
        "id": a.id,
        "txn_id": a.txn_id,
        "filename": a.filename,
        "content_type": a.content_type,
        "size": a.size,
        "created_at": a.created_at.isoformat() if a.created_at else None,
        "fields": a.ocr_fields,
        "has_text": bool(a.ocr_text),
    }


def _payee_names(db: Session) -> list[str]:
    return list(db.scalars(select(Payee.name)))


def suggest(db: Session, fields: dict[str, Any]) -> dict[str, Any]:
    """Add the payee's usual category to what was read."""
    out = dict(fields)
    if fields.get("payee"):
        p = db.scalar(select(Payee).where(func.lower(Payee.name) == fields["payee"].lower()))
        if p and p.default_account_id:
            out["category_id"] = p.default_account_id
    return out


def run_ocr(db: Session, a: Attachment, today: date) -> None:
    payees = _payee_names(db)
    try:
        text = read_text(a.data, a.content_type)
        fields = parse_receipt(text, today, payees)
        if a.content_type != "application/pdf" and not (fields["total"] and fields["date"]):
            # Receipts as one block of text read best (psm 6); a layout with columns
            # sometimes needs the other mode (psm 4). Keep what each one found.
            other = ocr_image(a.data, psm=4)
            more = parse_receipt(other, today, payees)
            fields = {k: fields[k] or more[k] for k in fields}
            text = f"{text}\n\n{other}"
    except LedgerError as e:
        a.ocr_text, a.ocr_fields = None, {"error": str(e)}
        return
    a.ocr_text = text[:20000]
    a.ocr_fields = suggest(db, fields)


def add(
    db: Session,
    data: bytes,
    filename: str,
    user_id: int,
    today: date,
    txn_id: int | None = None,
    read: bool = True,
) -> Attachment:
    if not data:
        raise LedgerError("The file is empty.")
    if len(data) > MAX_BYTES:
        raise LedgerError("Files can be up to 10 MB.", 413)
    kind = sniff(data)
    if txn_id is not None:
        get_txn(db, txn_id)
    a = Attachment(
        txn_id=txn_id,
        filename=(filename or "receipt").strip()[:200] or "receipt",
        content_type=kind,
        size=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        data=data,
    )
    db.add(a)
    if read:
        run_ocr(db, a, today)
    db.flush()
    audit.record(
        db,
        "attachment.added",
        user_id=user_id,
        entity="attachment",
        entity_id=a.id,
        after={"txn_id": txn_id, "filename": a.filename, "size": a.size},
    )
    return a


def get(db: Session, attachment_id: int) -> Attachment:
    a = db.get(Attachment, attachment_id)
    if a is None:
        raise LedgerError("Attachment not found.", 404)
    return a


def link(db: Session, a: Attachment, txn_id: int | None, user_id: int) -> Attachment:
    if txn_id is not None:
        get_txn(db, txn_id)
    a.txn_id = txn_id
    audit.record(
        db,
        "attachment.linked",
        user_id=user_id,
        entity="attachment",
        entity_id=a.id,
        after={"txn_id": txn_id},
    )
    db.flush()
    return a


def remove(db: Session, a: Attachment, user_id: int) -> None:
    audit.record(
        db,
        "attachment.deleted",
        user_id=user_id,
        entity="attachment",
        entity_id=a.id,
        before={"txn_id": a.txn_id, "filename": a.filename},
    )
    db.delete(a)


def counts(db: Session, txn_ids: list[int]) -> dict[int, int]:
    if not txn_ids:
        return {}
    return dict(
        db.execute(
            select(Attachment.txn_id, func.count())
            .where(Attachment.txn_id.in_(txn_ids))
            .group_by(Attachment.txn_id)
        ).all()
    )


def matches(db: Session, a: Attachment, days: int = 4) -> list[dict[str, Any]]:
    """Transactions this receipt may belong to: same total, within a few days."""
    f = a.ocr_fields or {}
    try:
        total = Decimal(f["total"]) if f.get("total") else None
    except InvalidOperation:
        total = None
    if total is None:
        return []
    on = date.fromisoformat(f["date"]) if f.get("date") else a.created_at.date()
    money = select(Account.id).where(Account.type.in_(("ASSET", "LIABILITY")))
    rows = db.execute(
        select(Txn, Posting.account_id)
        .join(Posting)
        .where(
            Posting.account_id.in_(money),
            Posting.amount == -total,
            Txn.status == "POSTED",
            Txn.txn_date.between(on - timedelta(days=days), on + timedelta(days=days)),
        )
        .order_by(func.abs(Txn.txn_date - on))
        .limit(10)
    ).all()
    names = {x.id: x.name for x in db.scalars(select(Account))}
    return [
        {
            "txn_id": t.id,
            "date": t.txn_date.isoformat(),
            "payee": t.payee.name if t.payee else None,
            "account": names.get(acc),
            "amount": str(-total),
        }
        for t, acc in rows
    ]
