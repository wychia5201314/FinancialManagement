"""LHDN tax reliefs for a year of assessment (YA = the calendar year of the income).

What counts towards a relief, in order of precedence:
1. a transaction with a tag linked to a relief: its spending counts to that relief;
2. otherwise spending in a category linked to a relief (a link on a parent category
   covers its subcategories unless one has its own link);
3. deposits into an account linked to a relief, and into any PRS or SSPN account
   (SSPN counts deposits less withdrawals, as LHDN does);
4. amounts entered by hand (e.g. EPF from the EA form, each child's relief).
Refunds in a linked category reduce the claim. Sub-limits (e.g. dental within medical)
are capped first, then the parent relief's cap applies to the total.
"""

from collections import defaultdict
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models import Account, Posting, Tag, TaxClaim, TaxRelief, TaxReliefMap, Txn, txn_tag
from app.models.ledger import CATEGORY_TYPES
from app.services import audit
from app.services.budget import _s
from app.services.ledger import LedgerError, full_names, get_account

ZERO = Decimal(0)
SUBTYPE_RELIEF = {"PRS": "PRS", "SSPN": "SSPN"}
NET_DEPOSIT_CODES = {"SSPN"}


def years(db: Session) -> list[int]:
    return list(db.scalars(select(TaxRelief.ya).distinct().order_by(TaxRelief.ya.desc())))


def reliefs(db: Session, ya: int) -> list[TaxRelief]:
    return list(
        db.scalars(
            select(TaxRelief).where(TaxRelief.ya == ya).order_by(TaxRelief.sort_order, TaxRelief.id)
        )
    )


def _relief(db: Session, ya: int, code: str) -> TaxRelief:
    r = db.scalar(select(TaxRelief).where(TaxRelief.ya == ya, TaxRelief.code == code))
    if r is None:
        raise LedgerError(f"YA {ya} has no relief {code}.", 404)
    return r


def copy_year(db: Session, source: int, target: int, user_id: int) -> int:
    """Start a new YA's table from an earlier one; then edit what the Budget changed."""
    if db.scalar(select(func.count()).where(TaxRelief.ya == target)):
        raise LedgerError(f"YA {target} already has a relief table.", 409)
    src = reliefs(db, source)
    if not src:
        raise LedgerError(f"YA {source} has no relief table to copy.", 404)
    for r in src:
        db.add(
            TaxRelief(
                ya=target,
                code=r.code,
                name=r.name,
                cap=r.cap,
                parent_code=r.parent_code,
                kind=r.kind,
                note=f"Copied from YA {source}: check against LHDN for YA {target}.",
                sort_order=r.sort_order,
            )
        )
    db.flush()
    audit.record(db, "tax.year_copied", user_id=user_id, after={"from": source, "to": target})
    return len(src)


def update_relief(
    db: Session, ya: int, code: str, fields: dict[str, Any], user_id: int
) -> TaxRelief:
    r = _relief(db, ya, code)
    before = {"name": r.name, "cap": str(r.cap) if r.cap is not None else None, "note": r.note}
    for k in ("name", "cap", "note"):
        if k in fields:
            setattr(r, k, fields[k])
    db.flush()
    audit.record(
        db,
        "tax.relief_updated",
        user_id=user_id,
        entity="tax_relief",
        entity_id=r.id,
        before=before,
        after={"name": r.name, "cap": str(r.cap) if r.cap is not None else None, "note": r.note},
    )
    return r


def add_relief(db: Session, ya: int, data: dict[str, Any], user_id: int) -> TaxRelief:
    code = data["code"].strip().upper().replace(" ", "_")
    if db.scalar(select(TaxRelief.id).where(TaxRelief.ya == ya, TaxRelief.code == code)):
        raise LedgerError(f"YA {ya} already has {code}.", 409)
    if data.get("parent_code"):
        _relief(db, ya, data["parent_code"])
    order = db.scalar(select(func.max(TaxRelief.sort_order)).where(TaxRelief.ya == ya)) or 0
    r = TaxRelief(
        ya=ya,
        code=code,
        name=data["name"],
        cap=data.get("cap"),
        parent_code=data.get("parent_code"),
        kind="CLAIM",
        note=data.get("note"),
        sort_order=order + 1,
    )
    db.add(r)
    db.flush()
    audit.record(
        db,
        "tax.relief_added",
        user_id=user_id,
        entity="tax_relief",
        entity_id=r.id,
        after={"ya": ya, "code": code},
    )
    return r


# --------------------------------------------------------------------------- links


def mappings(db: Session) -> list[dict[str, Any]]:
    accounts = {a.id: a for a in db.scalars(select(Account))}
    names = full_names(list(accounts.values()))
    tags = {t.id: t.name for t in db.scalars(select(Tag))}
    out = []
    for m in db.scalars(select(TaxReliefMap).order_by(TaxReliefMap.relief_code)):
        if m.category_id:
            kind, sid, label = "category", m.category_id, names.get(m.category_id)
        elif m.tag_id:
            kind, sid, label = "tag", m.tag_id, tags.get(m.tag_id)
        else:
            kind, sid, label = "account", m.account_id, names.get(m.account_id)
        out.append(
            {
                "id": m.id,
                "relief_code": m.relief_code,
                "kind": kind,
                "source_id": sid,
                "label": label,
            }
        )
    return out


def set_mapping(db: Session, kind: str, source_id: int, code: str | None, user_id: int) -> None:
    col = {
        "category": TaxReliefMap.category_id,
        "tag": TaxReliefMap.tag_id,
        "account": TaxReliefMap.account_id,
    }.get(kind)
    if col is None:
        raise LedgerError("Link a category, a tag or an account.")
    if kind == "category":
        if get_account(db, source_id).type not in CATEGORY_TYPES:
            raise LedgerError("Choose a category.")
    elif kind == "account":
        if get_account(db, source_id).type != "ASSET":
            raise LedgerError("Choose an asset account (e.g. PRS, SSPN).")
    elif db.get(Tag, source_id) is None:
        raise LedgerError("Tag not found.", 404)
    if code is not None and not db.scalar(select(TaxRelief.id).where(TaxRelief.code == code)):
        raise LedgerError(f"Unknown relief {code}.")
    existing = db.scalar(select(TaxReliefMap).where(col == source_id))
    if code is None:
        if existing is not None:
            db.delete(existing)
    elif existing is None:
        db.add(TaxReliefMap(relief_code=code, **{f"{kind}_id": source_id}))
    else:
        existing.relief_code = code
    db.flush()
    audit.record(
        db,
        "tax.mapping_set",
        user_id=user_id,
        after={"kind": kind, "id": source_id, "relief": code},
    )


# --------------------------------------------------------------------------- the report


def _category_relief(db: Session) -> dict[int, str]:
    """Every category's relief code, following links down to subcategories."""
    cats = list(db.scalars(select(Account).where(Account.type.in_(CATEGORY_TYPES))))
    direct = {
        m.category_id: m.relief_code
        for m in db.scalars(select(TaxReliefMap).where(TaxReliefMap.category_id.is_not(None)))
    }
    by_id = {c.id: c for c in cats}
    out: dict[int, str] = {}
    for c in cats:
        node: Account | None = c
        while node is not None:
            if node.id in direct:
                out[c.id] = direct[node.id]
                break
            node = by_id.get(node.parent_id) if node.parent_id else None
    return out


def report(db: Session, ya: int) -> dict[str, Any]:
    table = reliefs(db, ya)
    if not table:
        raise LedgerError(f"There is no relief table for YA {ya} yet.", 404)
    first, last = date(ya, 1, 1), date(ya, 12, 31)
    cat_relief = _category_relief(db)
    tag_relief = {
        m.tag_id: m.relief_code
        for m in db.scalars(select(TaxReliefMap).where(TaxReliefMap.tag_id.is_not(None)))
    }
    accounts = {a.id: a for a in db.scalars(select(Account))}
    names = full_names(list(accounts.values()))
    acc_relief = {
        m.account_id: m.relief_code
        for m in db.scalars(select(TaxReliefMap).where(TaxReliefMap.account_id.is_not(None)))
    }
    for a in accounts.values():
        if a.type == "ASSET" and a.subtype in SUBTYPE_RELIEF and a.id not in acc_relief:
            acc_relief[a.id] = SUBTYPE_RELIEF[a.subtype]

    receipts: dict[str, list[dict[str, Any]]] = defaultdict(list)
    from_spending: dict[str, Decimal] = defaultdict(lambda: ZERO)
    from_accounts: dict[str, Decimal] = defaultdict(lambda: ZERO)

    txns = db.scalars(
        select(Txn)
        .where(Txn.status == "POSTED", Txn.txn_date.between(first, last))
        .where(
            Txn.id.in_(
                select(Posting.txn_id).where(
                    Posting.account_id.in_(set(cat_relief) | set(acc_relief))
                )
            )
            | Txn.id.in_(
                select(txn_tag.c.txn_id).where(txn_tag.c.tag_id.in_(set(tag_relief) or {-1}))
            )
        )
        .options(selectinload(Txn.postings), selectinload(Txn.tags), selectinload(Txn.payee))
        .order_by(Txn.txn_date, Txn.id)
    )
    for t in txns:
        tagged = next((tag_relief[tg.id] for tg in t.tags if tg.id in tag_relief), None)
        is_transfer = all(accounts[p.account_id].type in ("ASSET", "LIABILITY") for p in t.postings)
        for p in t.postings:
            acc = accounts[p.account_id]
            code = None
            amount = ZERO
            if acc.type == "EXPENSE":
                code = tagged or cat_relief.get(acc.id)
                amount = p.amount
            elif p.account_id in acc_relief and is_transfer:
                code = acc_relief[p.account_id]
                amount = p.amount
                if code not in NET_DEPOSIT_CODES and amount < 0:
                    continue  # a PRS withdrawal does not reduce the relief
            if code is None or amount == ZERO:
                continue
            if acc.type == "EXPENSE":
                from_spending[code] += amount
            else:
                from_accounts[code] += amount
            receipts[code].append(
                {
                    "txn_id": t.id,
                    "date": t.txn_date.isoformat(),
                    "payee": t.payee.name if t.payee else None,
                    "category": names.get(acc.id),
                    "memo": p.memo or t.memo,
                    "reference": t.reference,
                    "amount": _s(amount),
                }
            )

    # Which of these transactions have a receipt attached (LHDN asks for them for 7 years).
    from app.services.receipts import counts as receipt_counts

    attached = receipt_counts(db, list({rc["txn_id"] for rs in receipts.values() for rc in rs}))
    for rs in receipts.values():
        for rc in rs:
            rc["attachments"] = attached.get(rc["txn_id"], 0)

    claims = list(db.scalars(select(TaxClaim).where(TaxClaim.ya == ya).order_by(TaxClaim.id)))
    manual: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for c in claims:
        manual[c.relief_code] += c.amount

    rows: dict[str, dict[str, Any]] = {}
    for r in table:
        spent = from_spending[r.code]
        deposits = max(from_accounts[r.code], ZERO)
        claimed = max(spent, ZERO) + deposits + manual[r.code]
        if r.kind == "AUTO":
            claimed = r.cap or ZERO
        rows[r.code] = {
            "code": r.code,
            "name": r.name,
            "cap": _s(r.cap) if r.cap is not None else None,
            "parent_code": r.parent_code,
            "kind": r.kind,
            "note": r.note,
            "from_spending": _s(max(spent, ZERO)),
            "from_accounts": _s(deposits),
            "manual": _s(manual[r.code]),
            "claimed": claimed,
            "claimable": ZERO,
            "receipts": receipts.get(r.code, []),
            "with_receipt": sum(1 for rc in receipts.get(r.code, []) if rc["attachments"]),
            "missing_receipts": sum(1 for rc in receipts.get(r.code, []) if not rc["attachments"]),
        }
    # Sub-limits first, then parents (claimed includes children's capped amounts).
    for r in table:
        if r.parent_code and r.parent_code in rows:
            row = rows[r.code]
            row["claimable"] = min(row["claimed"], r.cap) if r.cap is not None else row["claimed"]
            rows[r.parent_code]["claimed"] += row["claimable"]
    total = ZERO
    for r in table:
        if r.parent_code:
            continue
        row = rows[r.code]
        row["claimable"] = min(row["claimed"], r.cap) if r.cap is not None else row["claimed"]
        total += row["claimable"]
    out_rows = []
    for r in table:
        row = rows[r.code]
        cap = r.cap
        out_rows.append(
            {
                **row,
                "claimed": _s(row["claimed"]),
                "claimable": _s(row["claimable"]),
                "unused": _s(max(cap - row["claimable"], ZERO)) if cap is not None else None,
                "over_cap": _s(max(row["claimed"] - cap, ZERO)) if cap is not None else None,
            }
        )
    all_rows = {rc["txn_id"]: rc for rs in receipts.values() for rc in rs}
    return {
        "ya": ya,
        "reliefs": out_rows,
        "total_claimable": _s(total),
        "evidence": {
            "transactions": len(all_rows),
            "with_receipt": sum(1 for rc in all_rows.values() if rc["attachments"]),
            "missing": sum(1 for rc in all_rows.values() if not rc["attachments"]),
        },
        "claims": [
            {"id": c.id, "relief_code": c.relief_code, "amount": _s(c.amount), "note": c.note}
            for c in claims
        ],
    }


def add_claim(
    db: Session, ya: int, code: str, amount: Decimal, note: str | None, user_id: int
) -> TaxClaim:
    _relief(db, ya, code)
    if amount == ZERO:
        raise LedgerError("Enter an amount.")
    c = TaxClaim(ya=ya, relief_code=code, amount=amount, note=note)
    db.add(c)
    db.flush()
    audit.record(
        db,
        "tax.claim_added",
        user_id=user_id,
        entity="tax_claim",
        entity_id=c.id,
        after={"ya": ya, "relief": code, "amount": str(amount), "note": note},
    )
    return c


def delete_claim(db: Session, claim_id: int, user_id: int) -> None:
    c = db.get(TaxClaim, claim_id)
    if c is None:
        raise LedgerError("Claim not found.", 404)
    audit.record(
        db,
        "tax.claim_deleted",
        user_id=user_id,
        entity="tax_claim",
        entity_id=c.id,
        before={"ya": c.ya, "relief": c.relief_code, "amount": str(c.amount)},
    )
    db.delete(c)


# --------------------------------------------------------------------------- receipts pack

EXT = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "application/pdf": "pdf"}


def _safe(name: str) -> str:
    keep = "".join(c if c.isalnum() or c in " .,&()-" else " " for c in name)
    return " ".join(keep.split())[:60] or "receipt"


def receipts_zip(db: Session, ya: int) -> tuple[Any, int]:
    """All receipts behind a year's reliefs, one folder per relief, with a summary.

    Returns a file (positioned at the start) and how many receipts are in it."""
    import csv
    import io
    import tempfile
    import zipfile

    from app.models import Attachment

    r = report(db, ya)
    out = tempfile.SpooledTemporaryFile(max_size=50 * 1024 * 1024)  # noqa: SIM115 - returned open
    n = 0
    summary = io.StringIO()
    w = csv.writer(summary)
    w.writerow(["Relief", "Claimable", "Date", "Payee", "Category / account", "Amount", "Receipt"])
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for i, row in enumerate(r["reliefs"], start=1):
            folder = f"{i:02d} {_safe(row['name'])}"
            w.writerow([row["name"], row["claimable"], "", "", "", "", ""])
            for rc in row["receipts"]:
                files = []
                if rc["attachments"]:
                    for a in db.scalars(
                        select(Attachment)
                        .where(Attachment.txn_id == rc["txn_id"])
                        .order_by(Attachment.id)
                    ):
                        base = f"{rc['date']} {_safe(rc['payee'] or 'receipt')} RM{rc['amount']}"
                        suffix = f" ({len(files) + 1})" if files else ""
                        path = f"{folder}/{base}{suffix}.{EXT.get(a.content_type, 'bin')}"
                        z.writestr(path, a.data, compress_type=zipfile.ZIP_STORED)
                        files.append(path)
                        n += 1
                w.writerow(
                    [
                        "",
                        "",
                        rc["date"],
                        rc["payee"],
                        rc["category"],
                        rc["amount"],
                        "; ".join(files) or "MISSING",
                    ]
                )
            for c in r["claims"]:
                if c["relief_code"] == row["code"]:
                    w.writerow(["", "", "", "Entered by hand", c["note"], c["amount"], ""])
        w.writerow(["Total reliefs", r["total_claimable"], "", "", "", "", ""])
        z.writestr("summary.csv", "﻿" + summary.getvalue())
        ev = r["evidence"]
        z.writestr(
            "README.txt",
            f"Tax reliefs for year of assessment {ya}\r\n\r\n"
            f"Total reliefs: RM {r['total_claimable']}\r\n"
            f"Transactions counted: {ev['transactions']}; with a receipt: {ev['with_receipt']}; "
            f"without: {ev['missing']}.\r\n\r\n"
            "One folder per relief. summary.csv lists every transaction and its receipt file\r\n"
            "('MISSING' where none is attached). LHDN can ask for receipts for 7 years after\r\n"
            "the year of assessment: keep this file with your records.\r\n",
        )
    out.seek(0)
    return out, n
