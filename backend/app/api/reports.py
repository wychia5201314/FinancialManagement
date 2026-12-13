"""Reports and the LHDN tax-relief summary. Add ``format=csv`` to download any report."""

from datetime import date
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import current_user
from app.db import get_db
from app.models import User
from app.schemas.ledger import MoneyIn
from app.services import reports, tax
from app.services.budget import month_start
from app.services.reports import indent, to_csv

router = APIRouter(prefix="/api", tags=["reports"])

MONTH = r"^\d{4}-(0[1-9]|1[0-2])$"
Format = Literal["json", "csv"]


def _today() -> date:
    return date.today()


def csv_response(name: str, header: list[str], rows: list[list]) -> Response:
    return Response(
        content=to_csv(header, rows),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}.csv"'},
    )


@router.get("/reports/net-worth")
def net_worth(
    date_from: date = Query(alias="from"),
    date_to: date = Query(alias="to"),
    interval: Literal["month", "quarter", "year"] = "month",
    format: Format = "json",
    db: Session = Depends(get_db),
    _user: User = Depends(current_user),
):
    r = reports.net_worth(db, date_from, date_to, interval)
    if format == "csv":
        header = ["Account", "Type"] + [c["date"] for c in r["columns"]]
        rows = [[x["name"], x["subtype"], *x["values"]] for x in r["rows"]]
        rows += [
            ["Total assets", "", *r["assets"]],
            ["Total liabilities", "", *r["liabilities"]],
            ["Net worth", "", *r["net_worth"]],
        ]
        return csv_response(f"net-worth-{date_from}-{date_to}", header, rows)
    return r


@router.get("/reports/income-expense")
def income_expense(
    date_from: date = Query(alias="from"),
    date_to: date = Query(alias="to"),
    interval: Literal["month", "quarter", "year", "total"] = "month",
    tag_id: int | None = None,
    format: Format = "json",
    db: Session = Depends(get_db),
    _user: User = Depends(current_user),
):
    r = reports.income_expense(db, date_from, date_to, interval, tag_id)
    if format == "csv":
        header = ["Category"] + [c["label"] for c in r["columns"]] + ["Total"]
        rows = [[indent(x["name"], x["depth"]), *x["values"], x["total"]] for x in r["rows"]]
        rows += [
            ["Total income", *r["income"]],
            ["Total spending", *r["expense"]],
            ["Net (income less spending)", *r["net"]],
        ]
        return csv_response(f"income-expense-{date_from}-{date_to}", header, rows)
    return r


@router.get("/reports/cash-flow")
def cash_flow(
    date_from: date = Query(alias="from"),
    date_to: date = Query(alias="to"),
    format: Format = "json",
    db: Session = Depends(get_db),
    _user: User = Depends(current_user),
):
    r = reports.cash_flow(db, date_from, date_to)
    if format == "csv":
        keys = ["opening", "money_in", "money_out", "transfers_in", "transfers_out", "closing"]
        header = [
            "Account",
            "Opening",
            "Income in",
            "Spending out",
            "Transfers in",
            "Transfers out",
            "Closing",
        ]
        rows = [[x["name"], *(x[k] for k in keys)] for x in r["rows"]]
        rows.append(["Total", *(r["totals"][k] for k in keys)])
        return csv_response(f"cash-flow-{date_from}-{date_to}", header, rows)
    return r


@router.get("/reports/budget-vs-actual")
def budget_vs_actual(
    month_from: str = Query(alias="from", pattern=MONTH),
    month_to: str = Query(alias="to", pattern=MONTH),
    format: Format = "json",
    db: Session = Depends(get_db),
    _user: User = Depends(current_user),
):
    r = reports.budget_vs_actual(db, month_start(month_from), month_start(month_to))
    if format == "csv":
        header = ["Category", "Budget", "Actual", "Variance (favourable +)", "Variance %"]
        rows = [
            [
                indent(x["name"], x["depth"]),
                x["budget"],
                x["actual"],
                x["variance"],
                x["variance_pct"],
            ]
            for x in r["rows"]
        ]
        return csv_response(f"budget-vs-actual-{month_from}-{month_to}", header, rows)
    return r


@router.get("/reports/by-payee")
def by_payee(
    date_from: date = Query(alias="from"),
    date_to: date = Query(alias="to"),
    group: Literal["payee", "tag"] = "payee",
    format: Format = "json",
    db: Session = Depends(get_db),
    _user: User = Depends(current_user),
):
    r = reports.by_payee_or_tag(db, date_from, date_to, group)
    if format == "csv":
        header = [group.title(), "Spent", "Received", "Transactions"]
        rows = [[x["name"], x["spent"], x["earned"], x["count"]] for x in r["rows"]]
        return csv_response(f"by-{group}-{date_from}-{date_to}", header, rows)
    return r


@router.get("/reports/ratios")
def ratios(
    year: int = Query(ge=1990, le=2100),
    db: Session = Depends(get_db),
    _user: User = Depends(current_user),
):
    return reports.ratios(db, year, _today())


# ----------------------------------------------------------------------- tax reliefs


class ReliefPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    cap: MoneyIn | None = None
    note: str | None = Field(default=None, max_length=1000)


class ReliefIn(BaseModel):
    code: str = Field(min_length=2, max_length=32, pattern=r"^[A-Za-z0-9_ ]+$")
    name: str = Field(min_length=1, max_length=200)
    cap: MoneyIn | None = None
    parent_code: str | None = None
    note: str | None = Field(default=None, max_length=1000)


class MappingIn(BaseModel):
    kind: Literal["category", "tag", "account"]
    source_id: int
    relief_code: str | None


class ClaimIn(BaseModel):
    relief_code: str
    amount: MoneyIn
    note: str | None = Field(default=None, max_length=500)


@router.get("/tax/years")
def tax_years(db: Session = Depends(get_db), _user: User = Depends(current_user)):
    return tax.years(db)


@router.get("/tax/mappings")
def tax_mappings(db: Session = Depends(get_db), _user: User = Depends(current_user)):
    return tax.mappings(db)


@router.put("/tax/mappings")
def set_tax_mapping(
    body: MappingIn, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    tax.set_mapping(db, body.kind, body.source_id, body.relief_code, user.id)
    db.commit()
    return tax.mappings(db)


@router.post("/tax/{ya}/copy-from/{source}", status_code=201)
def copy_year(
    ya: int, source: int, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    n = tax.copy_year(db, source, ya, user.id)
    db.commit()
    return {"copied": n}


@router.patch("/tax/{ya}/reliefs/{code}")
def update_relief(
    ya: int,
    code: str,
    body: ReliefPatch,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    tax.update_relief(db, ya, code, body.model_dump(exclude_unset=True), user.id)
    db.commit()
    return tax.report(db, ya)


@router.post("/tax/{ya}/reliefs", status_code=201)
def add_relief(
    ya: int, body: ReliefIn, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    tax.add_relief(db, ya, body.model_dump(), user.id)
    db.commit()
    return tax.report(db, ya)


@router.post("/tax/{ya}/claims", status_code=201)
def add_claim(
    ya: int, body: ClaimIn, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    tax.add_claim(db, ya, body.relief_code, Decimal(body.amount), body.note, user.id)
    db.commit()
    return tax.report(db, ya)


@router.delete("/tax/claims/{claim_id}", status_code=204)
def delete_claim(claim_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    tax.delete_claim(db, claim_id, user.id)
    db.commit()
    return Response(status_code=204)


@router.get("/tax/{ya}/receipts.zip")
def tax_receipts_zip(ya: int, db: Session = Depends(get_db), _user: User = Depends(current_user)):
    from fastapi.responses import StreamingResponse

    f, _ = tax.receipts_zip(db, ya)
    return StreamingResponse(
        f,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="tax-receipts-ya{ya}.zip"'},
    )


@router.get("/tax/{ya}/report")
def tax_report(
    ya: int,
    format: Format = "json",
    db: Session = Depends(get_db),
    _user: User = Depends(current_user),
):
    r = tax.report(db, ya)
    if format == "csv":
        header = [
            "Relief",
            "Date",
            "Payee",
            "Category / account",
            "Memo",
            "Reference",
            "Amount",
            "Cap",
            "Claimed",
            "Claimable",
        ]
        rows = []
        for x in r["reliefs"]:
            rows.append([x["name"], "", "", "", "", "", "", x["cap"], x["claimed"], x["claimable"]])
            for rc in x["receipts"]:
                rows.append(
                    [
                        "",
                        rc["date"],
                        rc["payee"],
                        rc["category"],
                        rc["memo"],
                        rc["reference"],
                        rc["amount"],
                        "",
                        "",
                        "",
                    ]
                )
            for c in r["claims"]:
                if c["relief_code"] == x["code"]:
                    rows.append(
                        ["", "", "Entered by hand", "", c["note"], "", c["amount"], "", "", ""]
                    )
        rows.append(["Total reliefs", "", "", "", "", "", "", "", "", r["total_claimable"]])
        return csv_response(f"tax-reliefs-ya{ya}", header, rows)
    return r
