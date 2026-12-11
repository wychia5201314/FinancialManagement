import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.importers import qif
from app.models import Account, AuditLog, InvTxn, Payee, Security, Txn
from app.services import qif_import
from tests.helpers import enrol, make_user

FIXTURES = Path(__file__).parent / "fixtures"
SAMPLE = FIXTURES / "sample_quicken_10y.qif"
EXPECTED = json.loads((FIXTURES / "sample_quicken_10y.expected.json").read_text())
INVESTMENTS = json.loads((FIXTURES / "sample_quicken_10y.investments.json").read_text())


@pytest.fixture
def api(client, db):
    make_user(db)
    enrol(client, db)
    return client


def upload(api, text: str | bytes, name="export.qif"):
    data = text.encode("cp1252") if isinstance(text, str) else text
    return api.post("/api/imports/qif", files={"file": (name, data, "application/octet-stream")})


def balances_on(api, when: str) -> dict[str, str]:
    """Account name -> balance on a date, via the dashboard summary of that month."""
    r = api.get("/api/summary", params={"month": when[:7]})
    return {a["name"]: a["balance"] for a in r.json()["accounts"]}


# ------------------------------------------------------------------ the parser

HEADER = "!Account\nNMaybank\nTBank\n^\n!Type:Bank\n"


def test_parser_reads_quicken_for_windows_fields():
    f = qif.parse(
        HEADER
        + "D1/31'16\nU-1,234.56\nT-1,234.56\nCX\nN1001\nPTesco\nMWeekly\n"
        + "LFood:Groceries/Family\n^\n"
        + "D2/ 1'16\nT50.00\nC*\nPRefund\nL[CIMB]\n^\n"
        + "D12/31/99\nT10\nPOld\n^\n"
    )
    acc = f.accounts["Maybank"]
    a, b, c = acc.txns
    assert f.date_order == "MDY" and f.date_order_detected
    assert a.when == date(2016, 1, 31) and a.amount == Decimal("-1234.56") and a.cleared == "R"
    assert (a.number, a.payee, a.memo) == ("1001", "Tesco", "Weekly")
    assert qif.split_category(a.category) == ("Food:Groceries", "Family", False)
    assert b.when == date(2016, 2, 1) and b.cleared == "C"
    assert qif.split_category(b.category) == ("CIMB", None, True)
    assert c.when == date(1999, 12, 31) and c.cleared == "U"


def test_parser_reads_splits():
    f = qif.parse(
        HEADER
        + "D3/25'20\nT6000.00\nPACME\nL--Split--\nSSalary\nEBasic\n$8000.00\n"
        + "S[EPF]\n$-880.00\nSTax:PCB\n$-1120.00\n^\n"
    )
    t = f.accounts["Maybank"].txns[0]
    assert [(s.category, s.amount, s.memo) for s in t.splits] == [
        ("Salary", Decimal("8000.00"), "Basic"),
        ("[EPF]", Decimal("-880.00"), None),
        ("Tax:PCB", Decimal("-1120.00"), None),
    ]


def test_day_first_dates_are_detected():
    f = qif.parse(HEADER + "D25/12'20\nT1\n^\nD3/1'21\nT1\n^\n")
    assert f.date_order == "DMY" and f.date_order_detected
    assert [t.when for t in f.accounts["Maybank"].txns] == [date(2020, 12, 25), date(2021, 1, 3)]


def test_ambiguous_dates_follow_register_order_and_ask():
    # Every day is 12 or under; read day-first the register runs in date order.
    f = qif.parse(HEADER + "D1/2'21\nT1\n^\nD5/2'21\nT1\n^\nD2/3'21\nT1\n^\n")
    assert f.date_order == "DMY" and not f.date_order_detected
    assert qif.parse(HEADER + "D1/2'21\nT1\n^\n", "MDY").accounts["Maybank"].txns[0].when == date(
        2021, 1, 2
    )


def test_conflicting_dates_are_reported():
    f = qif.parse(HEADER + "D25/1'21\nT1\n^\nD1/25'21\nT1\n^\n")
    assert f.date_order_conflict


def test_not_a_qif_file():
    with pytest.raises(qif.QifError):
        qif.parse("Date,Amount\n1/1/2020,5\n")
    with pytest.raises(qif.QifError):
        qif.parse(HEADER + "D99/99'21\nT1\n^\n", "DMY")


def test_cp1252_text_is_decoded():
    raw = "Kopi & roti — 2 pax".encode("cp1252")
    assert qif.decode(raw) == "Kopi & roti — 2 pax"
    assert qif.decode("﻿Kopi".encode()) == "Kopi"


# ------------------------------------------------------------------ transfers

TWO_ACCOUNTS = """!Option:AutoSwitch
!Account
NMaybank
TBank
^
NVisa
TCCard
^
!Clear:AutoSwitch
!Account
NMaybank
TBank
^
!Type:Bank
D1/1'21
T1000.00
CX
POpening Balance
L[Maybank]
^
D1/15'21
T-300.00
PCard payment
L[Visa]
^
D1/20'21
T-100.00
PSplit payment
L--Split--
S[Visa]
$-60.00
SBank Charge
$-40.00
^
!Account
NVisa
TCCard
^
!Type:CCard
D1/10'21
T-300.00
C*
PShop
LShopping
^
D1/15'21
T300.00
CX
PCard payment
L[Maybank]
^
D1/20'21
T60.00
PSplit payment
L[Maybank]
^
"""


def test_each_transfer_is_imported_once():
    n = qif_import.normalise(qif.parse(TWO_ACCOUNTS))
    assert n.counts["transfers_matched"] == 2 and n.counts["transfers_unmatched"] == 0
    assert len(n.txns) == 4  # opening, shop, card payment, split payment
    payment = next(t for t in n.txns if t.payee == "Card payment")
    assert payment.account == "Maybank"  # first in the file owns it
    assert payment.lines[0].cleared == "R"  # the Visa side's reconciled flag is kept
    split = next(t for t in n.txns if t.payee == "Split payment")
    assert split.account == "Maybank" and len(split.lines) == 2
    moves = qif_import.postings_by_account(n)
    assert sum(a for _, a in moves["Maybank"]) == Decimal("600.00")
    assert sum(a for _, a in moves["Visa"]) == Decimal("60.00")


def test_split_side_owns_the_transfer_even_when_second():
    text = TWO_ACCOUNTS.replace(
        "D1/20'21\nT-100.00\nPSplit payment\nL--Split--\nS[Visa]\n$-60.00\n"
        "SBank Charge\n$-40.00\n^\n",
        "D1/20'21\nT-60.00\nPSplit payment\nL[Visa]\n^\n",
    ).replace(
        "D1/20'21\nT60.00\nPSplit payment\nL[Maybank]\n^\n",
        "D1/20'21\nT50.00\nPSplit payment\nL--Split--\nS[Maybank]\n$60.00\nSRefunds\n$-10.00\n^\n",
    )
    n = qif_import.normalise(qif.parse(text))
    split = next(t for t in n.txns if t.payee == "Split payment")
    assert split.account == "Visa" and split.amount == Decimal("50.00")


def test_transfer_dates_a_few_days_apart_still_pair_up():
    text = TWO_ACCOUNTS.replace("D1/15'21\nT300.00", "D1/17'21\nT300.00")
    n = qif_import.normalise(qif.parse(text))
    assert n.counts["transfers_matched"] == 2 and n.counts["transfers_unmatched"] == 0


def test_unmatched_transfer_is_kept_once_and_reported():
    text = TWO_ACCOUNTS.replace("D1/15'21\nT300.00\nCX\nPCard payment\nL[Maybank]\n^\n", "")
    n = qif_import.normalise(qif.parse(text))
    assert n.counts["transfers_unmatched"] == 1
    assert any("no matching entry" in w for w in n.warnings)


def test_split_that_does_not_add_up_goes_to_uncategorised():
    n = qif_import.normalise(
        qif.parse(HEADER + "D1/1'21\nT-100.00\nPShop\nSFood\n$-70.00\nSHome\n$-20.00\n^\n")
    )
    t = n.txns[0]
    assert t.lines[-1].kind == "uncat" and t.lines[-1].amount == Decimal("-10.00")
    assert n.counts["splits_fixed"] == 1


def test_account_suggestions_know_malaysian_names():
    s = qif_import.suggest_account
    assert s("KWSP", "Oth A") == ("ASSET", "EPF")
    assert s("ASB 2", "Oth A") == ("ASSET", "ASB")
    assert s("Lembaga Tabung Haji", "Bank") == ("ASSET", "TABUNG_HAJI")
    assert s("GrabPay", "Cash") == ("ASSET", "EWALLET")
    assert s("RHB FD", "Bank") == ("ASSET", "FIXED_DEPOSIT")
    assert s("Myvi hire purchase", "Oth L") == ("LIABILITY", "HIRE_PURCHASE")
    assert s("PTPTN", "Oth L") == ("LIABILITY", "STUDY_LOAN")
    assert s("Condo loan - Maybank Islamic home financing", "Oth L") == ("LIABILITY", "MORTGAGE")
    assert s("Amex", "CCard") == ("LIABILITY", "CREDIT_CARD")


# ------------------------------------------------------------------ the full migration


def test_ten_year_sample_matches_quicken_at_every_year_end(api, db):
    r = upload(api, SAMPLE.read_bytes(), "sample_quicken_10y.qif")
    assert r.status_code == 201, r.text
    batch = r.json()
    staged = batch["staged"]
    assert staged["date_order"] == "MDY" and staged["date_order_detected"]
    assert staged["counts"]["transfers_unmatched"] == 0
    assert staged["counts"]["transfers_matched"] > 1000
    assert staged["counts"]["investment_actions"] > 100
    assert staged["counts"]["investment_skipped"] == 0
    assert staged["counts"]["securities"] == 5
    rak = next(a for a in staged["accounts"] if a["qif_name"] == "Rakuten Trade")
    assert (
        rak["in_file"]
        and rak["holdings"]
        and batch["options"]["accounts"]["Rakuten Trade"]["subtype"] == "INVESTMENT"
    )
    # Quicken's category names land in the app's own list where they mean the same thing.
    cats = batch["options"]["categories"]
    names = {a["id"]: a["full_name"] for a in api.get("/api/accounts").json()}
    assert names[cats["Auto:Fuel"]["account_id"]] == "Transport : Fuel"
    assert names[cats["Tax:PCB"]["account_id"]] == "Taxes : Income Tax (PCB)"
    assert names[cats["Charity:Zakat"]["account_id"]] == "Giving : Zakat"
    assert cats["Salary:Employer EPF"]["action"] == "create"
    # The summary already shows the balances the import will produce.
    by_name = {a["qif_name"]: a for a in staged["accounts"]}
    for name, years in EXPECTED.items():
        for when, value in years.items():
            if when.endswith("-12-31"):
                assert Decimal(by_name[name]["year_ends"][when]) == Decimal(value), (name, when)

    r = api.post(f"/api/imports/{batch['id']}/commit")
    assert r.status_code == 200, r.text
    result = r.json()["result"]
    assert result["transactions"] == staged["counts"]["transactions"]
    for when in sorted({d for years in EXPECTED.values() for d in years}):
        got = balances_on(api, when)
        for name, years in EXPECTED.items():
            assert Decimal(got[name]) == Decimal(years[when]), (name, when)

    # Investments: units, cost and cash at every year end, as Quicken holds them.
    rak_id = result["account_ids"]["Rakuten Trade"]
    for when, exp in INVESTMENTS["year_ends"].items():
        h = api.get("/api/investments/holdings", params={"account_id": rak_id, "date": when}).json()
        acc = h["accounts"][0]
        got = {x["symbol"]: {"units": x["units"], "cost": x["cost"]} for x in acc["holdings"]}
        assert got == exp["holdings"], when
        assert acc["cash"] == exp["cash"], when
    acc = api.get(
        "/api/investments/holdings", params={"account_id": rak_id, "date": "2026-11-30"}
    ).json()["accounts"][0]
    assert acc["value"] == INVESTMENTS["market_value"]
    assert result["prices_imported"] > 500 and result["securities_created"] == 5

    # Salary split: one transaction, with EPF, tax and the employer's share.
    salary = api.get(
        f"/api/accounts/{result['account_ids']['EPF']}/register", params={"limit": 5}
    ).json()
    assert salary["account"]["subtype"] == "EPF"
    assert db.scalar(select(func.count()).where(AuditLog.action == "import.committed")) == 1
    assert db.scalar(select(func.count()).where(AuditLog.action == "txn.created")) == 0

    # Verification: type in Quicken's figures; the difference is shown per year.
    v = api.put(
        f"/api/imports/{batch['id']}/verification",
        json={
            "quicken": {
                "Maybank Savings": {
                    "2017-12-31": EXPECTED["Maybank Savings"]["2017-12-31"],
                    "2018-12-31": "1.00",
                }
            }
        },
    )
    assert v.status_code == 200, v.text
    row = next(a for a in v.json()["accounts"] if a["qif_name"] == "Maybank Savings")
    years = {y["date"]: y for y in row["years"]}
    assert Decimal(years["2017-12-31"]["difference"]) == 0
    assert Decimal(years["2018-12-31"]["difference"]) != 0
    assert years["2019-12-31"]["quicken"] is None

    # Undo takes everything away again.
    r = api.post(f"/api/imports/{batch['id']}/undo")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "UNDONE"
    assert db.scalar(select(func.count()).select_from(Txn)) == 0
    assert db.scalar(select(func.count()).where(Account.import_batch_id.is_not(None))) == 0
    assert db.scalar(select(func.count()).select_from(Payee)) == 0
    assert db.scalar(select(func.count()).select_from(InvTxn)) == 0
    assert db.scalar(select(func.count()).select_from(Security)) == 0
    assert api.post(f"/api/imports/{batch['id']}/undo").status_code == 409


def test_importing_into_existing_accounts_skips_duplicates(api, db):
    batch = upload(api, TWO_ACCOUNTS).json()
    assert api.post(f"/api/imports/{batch['id']}/commit").status_code == 200
    again = upload(api, TWO_ACCOUNTS).json()
    accounts = again["options"]["accounts"]
    assert accounts["Maybank"]["action"] == "existing"  # found by name
    assert again["staged"]["counts"]["duplicates"] == 4
    assert again["staged"]["counts"]["transactions"] == 0
    r = api.post(f"/api/imports/{again['id']}/commit")
    assert r.json()["result"]["transactions"] == 0
    assert db.scalar(select(func.count()).select_from(Txn)) == 4


def test_skipped_account_sends_its_transfers_to_uncategorised(api):
    batch = upload(api, TWO_ACCOUNTS).json()
    r = api.put(
        f"/api/imports/{batch['id']}/qif-options",
        json={"accounts": {"Visa": {"action": "skip"}}},
    )
    assert r.status_code == 200, r.text
    r = api.post(f"/api/imports/{batch['id']}/commit")
    assert r.status_code == 200
    accounts = {a["full_name"]: a for a in api.get("/api/accounts").json()}
    assert "Visa" not in accounts
    assert accounts["Maybank"]["balance"] == "600.00"
    assert accounts["Uncategorised"]["balance"] == "360.00"  # the 300 and 60 card payments
    assert accounts["Financial : Bank Fees"]["balance"] == "40.00"


def test_date_order_can_be_changed_during_review(api):
    text = HEADER + "D1/2'21\nT1\nPA\n^\nD5/2'21\nT1\nPB\n^\nD2/3'21\nT1\nPC\n^\n"
    batch = upload(api, text).json()
    assert batch["staged"]["date_order"] == "DMY" and not batch["staged"]["date_order_detected"]
    r = api.put(f"/api/imports/{batch['id']}/qif-options", json={"date_order": "MDY"})
    assert r.json()["staged"]["first_date"] == "2021-01-02"
    assert r.json()["staged"]["last_date"] == "2021-05-02"
    assert (
        api.put(f"/api/imports/{batch['id']}/qif-options", json={"date_order": "XYZ"}).status_code
        == 400
    )


def test_bad_mapping_is_refused(api):
    batch = upload(api, TWO_ACCOUNTS).json()
    groceries = next(
        a["id"] for a in api.get("/api/accounts").json() if a["full_name"] == "Food : Groceries"
    )
    r = api.put(
        f"/api/imports/{batch['id']}/qif-options",
        json={"accounts": {"Visa": {"action": "existing", "account_id": groceries}}},
    )
    assert r.status_code == 400
    r = api.put(
        f"/api/imports/{batch['id']}/qif-options",
        json={"accounts": {"Nope": {"action": "skip"}}},
    )
    assert r.status_code == 400


def test_upload_errors(api):
    assert upload(api, "hello").status_code == 400
    assert upload(api, b"").status_code == 400
    assert upload(api, "!Type:Invst\nD1/1'21\nNBuy\n^\n").status_code == 400


def test_discard_a_staged_import(api, db):
    batch = upload(api, TWO_ACCOUNTS).json()
    assert len(api.get("/api/imports").json()) == 1
    assert api.delete(f"/api/imports/{batch['id']}").status_code == 204
    assert api.get("/api/imports").json() == []


def test_imports_require_sign_in(client):
    assert client.get("/api/imports").status_code == 401
    r = client.post("/api/imports/qif", files={"file": ("a.qif", b"!Type:Bank\n")})
    assert r.status_code == 401
