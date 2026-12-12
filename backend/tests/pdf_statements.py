"""Made-up PDF statements in the layouts Malaysian banks use (for tests and trying out)."""

import io

from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas


def _pdf(draw, password: str | None = None) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4, encrypt=password)
    c.setFont("Helvetica", 9)
    draw(c)
    c.save()
    return buf.getvalue()


def signed_savings(password: str | None = None) -> bytes:
    """Maybank-style: amounts with a trailing + or -, and a running balance."""

    def draw(c):
        y = 800
        for text in [
            "SAMPLE BANK BERHAD",
            "SAVINGS ACCOUNT STATEMENT",
            "STATEMENT DATE : 31/12/26",
        ]:
            c.drawString(50, y, text)
            y -= 14
        y -= 10
        c.drawString(50, y, "DATE")
        c.drawString(110, y, "TRANSACTION DESCRIPTION")
        c.drawRightString(430, y, "AMOUNT")
        c.drawRightString(540, y, "BALANCE")
        y -= 16
        c.drawString(110, y, "BEGINNING BALANCE")
        c.drawRightString(540, y, "5,000.00")
        y -= 14
        rows = [
            ("01/12/26", "SALARY CREDIT", "ACME SDN BHD DEC", "8,500.00+", "13,500.00"),
            ("03/12/26", "FPX PAYMENT", "TNB BILL", "182.40-", "13,317.60"),
            ("05/12/26", "IBG TRANSFER TO", "ALI BIN ABU", "1,200.00-", "12,117.60"),
            ("28/12/26", "PROFIT PAID", None, "3.15+", "12,120.75"),
        ]
        for d, desc, more, amt, bal in rows:
            c.drawString(50, y, d)
            c.drawString(110, y, desc)
            c.drawRightString(430, y, amt)
            c.drawRightString(540, y, bal)
            y -= 12
            if more:
                c.drawString(110, y, more)
                y -= 12
        y -= 6
        c.drawString(110, y, "ENDING BALANCE")
        c.drawRightString(540, y, "12,120.75")
        c.drawString(250, 40, "Page 1 of 1")

    return _pdf(draw, password)


def column_current() -> bytes:
    """CIMB-style: separate withdrawal and deposit columns, no signs, a balance."""

    def draw(c):
        y = 800
        c.drawString(50, y, "CURRENT ACCOUNT  Statement Date: 30/11/2026")
        y -= 24
        for x, h in [(50, "Date"), (120, "Description"), (330, "Withdrawal"), (420, "Deposit")]:
            c.drawString(x, y, h)
        c.drawRightString(540, y, "Balance")
        y -= 16
        c.drawString(120, y, "OPENING BALANCE")
        c.drawRightString(540, y, "2,000.00")
        y -= 14
        rows = [
            ("02/11/2026", "DUITNOW TRANSFER RENT", "1,800.00", None, "200.00"),
            ("15/11/2026", "CASH DEPOSIT", None, "500.00", "700.00"),
            ("20/11/2026", "DEBIT CARD SHOPEE", "89.90", None, "610.10"),
        ]
        for d, desc, wd, dep, bal in rows:
            c.drawString(50, y, d)
            c.drawString(120, y, desc)
            if wd:
                c.drawRightString(390, y, wd)
            if dep:
                c.drawRightString(480, y, dep)
            c.drawRightString(540, y, bal)
            y -= 14
        c.drawString(120, y, "CLOSING BALANCE")
        c.drawRightString(540, y, "610.10")

    return _pdf(draw)


def card() -> bytes:
    """A card statement: dates without a year, CR for payments, previous and new balance."""

    def draw(c):
        y = 800
        c.drawString(50, y, "VISA PLATINUM   Statement Date 05 JAN 2027")
        y -= 24
        c.drawString(50, y, "PREVIOUS BALANCE")
        c.drawRightString(540, y, "1,590.44")
        y -= 14
        rows = [
            ("08 DEC", "09 DEC", "PAYMENT - THANK YOU", "1,590.44 CR"),
            ("12 DEC", "13 DEC", "GRAB* RIDE KUALA LUMPUR", "23.00"),
            ("28 DEC", "29 DEC", "NETFLIX.COM SINGAPORE", "54.90"),
            ("02 JAN", "03 JAN", "PETRON BANGSAR", "61.75"),
        ]
        for d1, d2, desc, amt in rows:
            c.drawString(50, y, d1)
            c.drawString(100, y, d2)
            c.drawString(160, y, desc)
            c.drawRightString(540, y, amt)
            y -= 14
        c.drawString(50, y, "NEW BALANCE")
        c.drawRightString(540, y, "139.65")
        y -= 14
        c.drawString(50, y, "MINIMUM PAYMENT DUE 50.00")

    return _pdf(draw)
