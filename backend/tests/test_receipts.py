"""Receipts: upload, reading the text, finding the total, linking to transactions."""

import io
import shutil
from datetime import date

import pytest

from app.api import attachments as attachments_api
from app.services import receipts
from tests.helpers import enrol, make_user
from tests.test_ledger import cat, new_account, spend

TODAY = date(2026, 12, 12)

AEON = """AEON CO. (M) BHD (126926-H)
AEON MALL BUKIT TINGGI
Tel: 03-3326 2828
TAX INVOICE
Date: 11/12/2026 19:42
MILO 2KG               45.90
GARDENIA BREAD          4.20
SUB TOTAL              50.10
SST 0%                  0.00
ROUNDING ADJ           -0.00
TOTAL (RM)             50.10
CASH                  100.00
CHANGE                 49.90
TOTAL QTY: 2
"""

PETROL = """PETRON BANGSAR
Petron Malaysia Refining & Marketing Bhd
12-Dec-26 08:15
RON95  30.12 L x 2.05
Amount Due RM 61.75
Paid by Visa ****1234
"""

KEDAI = """Restoran Nasi Kandar Pelita
JUMLAH  RM 18.60
Tunai   RM 20.00
Baki    RM 1.40
05 Dis 2026
"""


def test_parse_receipts():
    a = receipts.parse_receipt(AEON, TODAY, ["Aeon", "Shell"])
    assert a == {"merchant": "Aeon", "payee": "Aeon", "date": "2026-12-11", "total": "50.10"}
    p = receipts.parse_receipt(PETROL, TODAY)
    assert p["total"] == "61.75" and p["date"] == "2026-12-12"
    assert p["merchant"] == "Petron Bangsar" and p["payee"] is None
    k = receipts.parse_receipt(KEDAI, TODAY)
    assert k["total"] == "18.60" and k["date"] == "2026-12-05"
    # the subtotal is never taken for the total
    assert receipts.find_total(["SUBTOTAL 21.00", "TOTAL INCL. SST 22.26"]) is not None
    assert str(receipts.find_total(["SUBTOTAL 21.00", "Grand Total 22.26"])) == "22.26"
    assert str(receipts.find_total(["Item 1,250.00", "Total RM1,250.00"])) == "1250.00"
    # dates in the future or long ago are ignored
    assert receipts.find_date("Expiry 01/01/2031", TODAY) is None


@pytest.fixture
def api(client, db, monkeypatch):
    make_user(db)
    enrol(client, db)
    monkeypatch.setattr(attachments_api, "_today", lambda: TODAY)
    return client


def receipt_png(lines):
    from PIL import Image, ImageDraw, ImageFont

    font = ImageFont.load_default(size=34)
    img = Image.new("RGB", (900, 70 + 52 * len(lines)), "white")
    d = ImageDraw.Draw(img)
    for i, line in enumerate(lines):
        d.text((40, 30 + 52 * i), line, fill="black", font=font)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def receipt_pdf(lines):
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for i, line in enumerate(lines):
        c.drawString(72, 760 - 18 * i, line)
    c.save()
    return buf.getvalue()


def upload(api, data, name="receipt.png", **form):
    return api.post(
        "/api/attachments", files={"file": (name, data)}, data={k: str(v) for k, v in form.items()}
    )


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="needs tesseract")
def test_photo_is_read(api):
    png = receipt_png(["SHELL SG BULOH", "Date 10/12/2026", "Fuel RON95", "TOTAL RM 80.00"])
    r = upload(api, png)
    assert r.status_code == 201, r.text
    f = r.json()["fields"]
    assert f["total"] == "80.00"
    assert f["date"] == "2026-12-10"
    a = r.json()["id"]
    assert "SHELL" in api.get(f"/api/attachments/{a}/text").json()["text"].upper()
    file = api.get(f"/api/attachments/{a}/file")
    assert file.headers["content-type"] == "image/png" and file.content == png
    assert "sandbox" in file.headers["content-security-policy"]


def test_pdf_receipt_link_and_match(api):
    bank = new_account(api, "Maybank", opening="1000")["id"]
    food = cat(api, "Food : Dining Out")
    t = spend(api, bank, food, "18.60", when="2026-12-06", payee="Pelita")
    pdf = receipt_pdf(["Restoran Pelita", "06/12/2026", "JUMLAH RM 18.60"])
    r = upload(api, pdf, "pelita.pdf")
    assert r.status_code == 201, r.text
    a = r.json()
    assert a["content_type"] == "application/pdf" and a["fields"]["total"] == "18.60"
    # the receipt waits in the inbox, and finds its transaction
    assert [x["id"] for x in api.get("/api/attachments?inbox=true").json()] == [a["id"]]
    m = api.get(f"/api/attachments/{a['id']}/matches").json()
    assert [x["txn_id"] for x in m] == [t["id"]]
    assert api.put(f"/api/attachments/{a['id']}", json={"txn_id": t["id"]}).status_code == 200
    assert api.get("/api/attachments?inbox=true").json() == []
    reg = api.get(f"/api/accounts/{bank}/register").json()
    row = next(x for x in reg["rows"] if x["txn"]["id"] == t["id"])
    assert row["txn"]["attachments"] == 1
    # deleting the transaction deletes its receipt
    api.delete(f"/api/transactions/{t['id']}")
    assert api.get(f"/api/attachments?txn_id={t['id']}").json() == []


def test_rejects_other_files(api):
    r = upload(api, b"<html><script>alert(1)</script></html>", "x.png")
    assert r.status_code == 400
    assert upload(api, b"", "x.png").status_code in (400, 422)
    big = b"\x89PNG\r\n\x1a\n" + b"0" * receipts.MAX_BYTES
    assert upload(api, big, "big.png", read="false").status_code == 413


def test_upload_to_transaction_without_reading(api):
    bank = new_account(api, "Bank", opening="100")["id"]
    t = spend(api, bank, cat(api, "Food : Dining Out"), "5.00")
    r = upload(api, receipt_png(["hello"]), txn_id=t["id"], read="false")
    assert r.status_code == 201 and r.json()["txn_id"] == t["id"] and r.json()["fields"] is None
    a = r.json()["id"]
    assert api.delete(f"/api/attachments/{a}").status_code == 204
