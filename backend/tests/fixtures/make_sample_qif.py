"""Generate a synthetic 10-year Quicken for Windows QIF export (made-up data, no real person).

Run from backend/:  python -m tests.fixtures.make_sample_qif

Writes two files next to this script:
- sample_quicken_10y.qif: what "File > Export > QIF file, all accounts" produces, in
  Quicken's own layout (US month-first dates, both sides of every transfer, split
  paycheques, reconciled flags, classes, a void, an investment account, cp1252 text).
- sample_quicken_10y.expected.json: each account's balance at every year-end as
  Quicken would report it (the sum of that account's own register). The import is
  correct when the app shows the same figures to the sen.
"""

import json
import random
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).parent
START = date(2017, 1, 1)
END = date(2026, 11, 30)
CENT = Decimal("0.01")


def money(x: float | Decimal) -> Decimal:
    return Decimal(str(x)).quantize(CENT)


@dataclass
class Entry:
    d: date
    amount: Decimal
    payee: str | None
    category: str | None
    memo: str | None = None
    number: str | None = None
    splits: list[tuple[str | None, Decimal, str | None]] = field(default_factory=list)
    cleared: str | None = None


@dataclass
class Register:
    name: str
    qtype: str
    description: str = ""
    entries: list[Entry] = field(default_factory=list)


class Book:
    def __init__(self) -> None:
        self.regs: dict[str, Register] = {}

    def account(self, name: str, qtype: str, description: str = "") -> Register:
        self.regs[name] = Register(name, qtype, description)
        return self.regs[name]

    def add(self, acc: str, d: date, amount, payee, category, **kw) -> None:
        self.regs[acc].entries.append(Entry(d, money(amount), payee, category, **kw))

    def opening(self, acc: str, d: date, amount) -> None:
        self.add(acc, d, amount, "Opening Balance", f"[{acc}]", cleared="X")

    def transfer(self, src: str, dst: str, d: date, amount, payee, memo=None) -> None:
        """Money moves from src to dst: Quicken writes it in both registers."""
        amt = money(amount)
        self.add(src, d, -amt, payee, f"[{dst}]", memo=memo)
        if self.regs[dst].qtype != "Invst":  # an investment register is a different format
            self.add(dst, d, amt, payee, f"[{src}]", memo=memo)

    def split(self, acc: str, d: date, payee, lines, memo=None, number=None) -> None:
        """lines: (category or [Account], amount from acc's point of view, memo)."""
        lines = [(c, money(a), m) for c, a, m in lines]
        total = sum((a for _, a, _ in lines), Decimal(0))
        self.add(acc, d, total, payee, "--Split--", memo=memo, number=number, splits=lines)
        for cat, amt, line_memo in lines:
            if cat and cat.startswith("["):
                other = cat[1:-1]
                if self.regs[other].qtype != "Invst":
                    self.add(other, d, -amt, payee, f"[{acc}]", memo=line_memo)


CATEGORIES = [
    # (name, I or E, description)
    ("Salary", "I", "Gross salary"),
    ("Salary:Employer EPF", "I", "Employer's EPF contribution"),
    ("Bonus", "I", "Annual bonus"),
    ("Interest Inc", "I", "Interest income"),
    ("Div Income", "I", "Dividend income"),
    ("Gift Received", "I", ""),
    ("Groceries", "E", "Groceries"),
    ("Dining", "E", "Dining out"),
    ("Auto", "E", "Automobile expenses"),
    ("Auto:Fuel", "E", "Petrol"),
    ("Auto:Service", "E", "Servicing and repairs"),
    ("Auto:Toll", "E", "Tolls"),
    ("Auto:Road Tax", "E", ""),
    ("Auto:Insurance", "E", ""),
    ("Utilities", "E", ""),
    ("Utilities:Electricity", "E", "TNB"),
    ("Utilities:Water", "E", ""),
    ("Utilities:Internet", "E", ""),
    ("Telephone", "E", "Mobile phone"),
    ("Insurance", "E", ""),
    ("Insurance:Life", "E", ""),
    ("Insurance:Medical", "E", ""),
    ("Medical", "E", "Doctor, clinic"),
    ("Tax", "E", ""),
    ("Tax:PCB", "E", "Monthly tax deduction"),
    ("Tax:SOCSO", "E", ""),
    ("Bank Charge", "E", ""),
    ("Charity", "E", ""),
    ("Charity:Zakat", "E", ""),
    ("Education", "E", ""),
    ("Entertainment", "E", ""),
    ("Vacation", "E", "Travel"),
    ("Clothing", "E", ""),
    ("Household", "E", ""),
    ("Interest Exp", "E", "Loan interest"),
    ("Personal Care", "E", ""),
    ("Gifts Given", "E", ""),
    ("Parents", "E", "Monthly allowance to parents"),
    ("Misc", "E", "Miscellaneous"),
]


def build() -> Book:
    rnd = random.Random(20170101)
    book = Book()
    book.account("Maybank Savings", "Bank", "Salary account")
    book.account("CIMB Current", "Bank")
    book.account("Cash", "Cash")
    book.account("Touch 'n Go eWallet", "Bank")
    book.account("Maybank Visa", "CCard")
    book.account("Public Bank Mastercard", "CCard")
    book.account("EPF", "Oth A", "KWSP Account 1 + 2")
    book.account("ASB", "Oth A")
    book.account("Tabung Haji", "Oth A")
    book.account("Public Bank FD", "Bank", "Fixed deposit")
    book.account("Honda City Car Loan", "Oth L", "Hire purchase")
    book.account("Housing Loan", "Oth L", "Home loan, 30 years")
    book.account("Rakuten Trade", "Invst", "Bursa shares")

    book.opening("Maybank Savings", START, 12450.35)
    book.opening("CIMB Current", START, 3200)
    book.opening("Cash", START, 350)
    book.opening("Maybank Visa", START, -1288.40)
    book.opening("Public Bank Mastercard", START, 0)
    book.opening("EPF", START, 86520.18)
    book.opening("ASB", START, 15000)
    book.opening("Tabung Haji", START, 4200)
    book.opening("Public Bank FD", START, 20000)
    book.opening("Honda City Car Loan", START, -58800)
    book.opening("Housing Loan", START, -412000)
    tng_start = date(2018, 3, 1)  # the e-wallet arrives later
    book.opening("Touch 'n Go eWallet", tng_start, 0)

    car_balance = Decimal(58800)
    house_balance = Decimal(412000)
    cheque = 1001
    d = START
    while d <= END:
        year_index = d.year - START.year
        gross = money(10500 * (1.04**year_index))

        # ---- monthly items
        if d.day == 25:
            epf_emp = money(gross * Decimal("0.11"))
            epf_er = money(gross * Decimal("0.13"))
            pcb = money(gross * Decimal("0.06"))
            book.split(
                "Maybank Savings",
                d,
                "ACME Sdn Bhd",
                [
                    ("Salary", gross, "Basic salary"),
                    ("Salary:Employer EPF", epf_er, None),
                    ("[EPF]", -(epf_emp + epf_er), "EPF employee + employer"),
                    ("Tax:PCB", -pcb, None),
                    ("Tax:SOCSO", Decimal("-39.75"), "SOCSO + EIS"),
                ],
                memo=f"Salary {d:%b %Y}",
            )
            if d.month == 2:
                book.add("Maybank Savings", d, gross * 2, "ACME Sdn Bhd", "Bonus", memo="Bonus")
        if d.day == 26:
            book.transfer("Maybank Savings", "ASB", d, 500, "ASB monthly")
            book.transfer("Maybank Savings", "Tabung Haji", d, 200, "Tabung Haji")
            book.add("Maybank Savings", d, -800, "Mum & Dad", "Parents", memo="Monthly allowance")
        if d.day == 1:
            interest = money(car_balance * Decimal("0.0025"))
            principal = money(1100) - interest
            if car_balance > 0:
                principal = min(principal, car_balance)
                car_balance -= principal
                book.split(
                    "CIMB Current",
                    d,
                    "Honda Leasing",
                    [
                        ("[Honda City Car Loan]", -principal, None),
                        ("Interest Exp", -interest, None),
                    ],
                )
            h_interest = money(house_balance * Decimal("0.0035"))
            h_principal = money(2150) - h_interest
            house_balance -= h_principal
            book.split(
                "CIMB Current",
                d,
                "Maybank Islamic Home Financing",
                [
                    ("[Housing Loan]", -h_principal, None),
                    ("Interest Exp/Family", -h_interest, "Profit portion"),
                ],
            )
        if d.day == 27:
            book.transfer("Maybank Savings", "CIMB Current", d, 4000, "Fund transfer")
        if d.day == 5:
            book.add(
                "Maybank Savings",
                d,
                -rnd.uniform(110, 260),
                "TNB",
                "Utilities:Electricity",
                number="IBG",
            )
            book.add("Maybank Savings", d, -rnd.uniform(18, 45), "Air Selangor", "Utilities:Water")
            book.add("Maybank Visa", d, -149, "Unifi", "Utilities:Internet")
            book.add("Maybank Visa", d, -rnd.choice([68, 78, 98]), "Maxis", "Telephone")
        if d.day == 15:
            # Pay last month's Visa and Mastercard statements in full.
            for card in ("Maybank Visa", "Public Bank Mastercard"):
                owed = -sum(
                    (e.amount for e in book.regs[card].entries if e.d < d - timedelta(days=10)),
                    Decimal(0),
                )
                if owed > 0:
                    book.transfer("Maybank Savings", card, d, owed, "Card payment")
        if d.day == 28 and d.month in (3, 6, 9, 12):
            cash = rnd.choice([1000, 1500, 2000])
            book.transfer("CIMB Current", "Rakuten Trade", d, cash, "Top up Rakuten Trade")
        if d.day == 20:
            book.add("Maybank Savings", d, rnd.uniform(0.8, 2.5), "Maybank", "Interest Inc")
        if d.day == 10 and d.month == 1:
            book.add("Public Bank FD", d, 20000 * 0.032, "Public Bank", "Interest Inc", memo="FD")
        # ---- yearly items
        if d.month == 12 and d.day == 31:
            book.add(
                "ASB",
                d,
                money(
                    sum((e.amount for e in book.regs["ASB"].entries), Decimal(0)) * Decimal("0.05")
                ),
                "PNB",
                "Div Income",
                memo=f"ASB dividend {d.year}",
            )
        if d.month == 2 and d.day == 28:
            epf_bal = sum((e.amount for e in book.regs["EPF"].entries), Decimal(0))
            book.add(
                "EPF",
                d,
                money(epf_bal * Decimal("0.0575")),
                "KWSP",
                "Div Income",
                memo=f"Dividend {d.year - 1}",
                number="DIV",
            )
        if d.month == 4 and d.day == 12:
            book.add("Maybank Visa", d, -rnd.uniform(1800, 2600), "Great Eastern", "Insurance:Life")
            book.add("CIMB Current", d, -rnd.uniform(90, 120), "JPJ", "Auto:Road Tax")
        if d.month == 9 and d.day == 3:
            book.add("Maybank Visa", d, -rnd.uniform(1100, 1500), "Allianz", "Auto:Insurance")
        if d.month == 6 and d.day == 1:
            book.split(
                "Maybank Visa",
                d,
                "AirAsia",
                [
                    ("Vacation/Family", -rnd.uniform(800, 1600), "Flights"),
                    ("Vacation/Family", -rnd.uniform(400, 900), "Hotel"),
                ],
            )
        if d.month == 3 and d.day == 30:
            book.add(
                "Maybank Savings",
                d,
                -rnd.uniform(300, 900),
                "LHDN Zakat Pulau Pinang",
                "Charity:Zakat",
                number=str(cheque),
            )
            cheque += 1

        # ---- day-to-day spending
        if rnd.random() < 0.55:
            shop = rnd.choice(["Tesco", "Giant", "Jaya Grocer", "AEON", "99 Speedmart", "Lotus's"])
            acc = rnd.choice(["Maybank Visa", "Maybank Visa", "Public Bank Mastercard", "Cash"])
            book.add(acc, d, -rnd.uniform(15, 280), shop, "Groceries")
        if rnd.random() < 0.6:
            place = rnd.choice(
                [
                    "Kopitiam Ah Seng",
                    "McDonald's",
                    "Nasi Kandar Pelita",
                    "Sushi King",
                    "Old Town White Coffee",
                    "Mamak",
                ]
            )
            acc = "Cash" if rnd.random() < 0.6 else "Public Bank Mastercard"
            cls = "/Family" if rnd.random() < 0.2 else ""
            memo = "Kopi & roti — 2 pax" if place == "Kopitiam Ah Seng" else None
            book.add(acc, d, -rnd.uniform(8, 95), place, f"Dining{cls}", memo=memo)
        if d.weekday() == 5:
            book.add(
                "Maybank Visa",
                d,
                -rnd.uniform(60, 120),
                rnd.choice(["Petronas", "Shell", "Petron"]),
                "Auto:Fuel",
            )
        if d.weekday() < 5:
            wallet = "Touch 'n Go eWallet" if d >= tng_start else "Cash"
            book.add(wallet, d, -rnd.choice([2.3, 3.5, 4.9, 6.1]), "PLUS Toll", "Auto:Toll")
        if d.weekday() == 0 and d >= tng_start:
            book.transfer("Maybank Visa", "Touch 'n Go eWallet", d, 25, "TNG reload")
        if d.weekday() == 4:
            book.transfer(
                "Maybank Savings",
                "Cash",
                d,
                rnd.choice([250, 300, 350, 400]),
                "ATM withdrawal",
                memo="MEPS",
            )
        if rnd.random() < 0.05:
            book.add(
                "Public Bank Mastercard",
                d,
                -rnd.uniform(40, 400),
                rnd.choice(["Uniqlo", "Padini", "Shopee", "Lazada"]),
                "Clothing",
            )
        if rnd.random() < 0.04:
            book.add("Cash", d, -rnd.uniform(30, 120), "Klinik Mediviron", "Medical")
        if rnd.random() < 0.03:
            book.add(
                "Maybank Visa",
                d,
                -rnd.uniform(20, 300),
                "Shopee",
                None,
                memo="Not categorised in Quicken",
            )
        if d.month in (7, 11) and d.day == 14:
            book.add(
                "Public Bank Mastercard",
                d,
                -rnd.uniform(300, 1500),
                "Perodua Service Centre",
                "Auto:Service",
            )
        d += timedelta(days=1)

    # A void Quicken left behind, and a bank charge reversed later.
    book.add(
        "Maybank Savings",
        date(2019, 7, 8),
        0,
        "**VOID**Ah Kow Renovation",
        "Household",
        number="1050",
        cleared="X",
    )
    book.add("Maybank Savings", date(2021, 3, 9), -10, "Maybank", "Bank Charge")
    book.add(
        "Maybank Savings",
        date(2021, 3, 12),
        10,
        "Maybank",
        "Bank Charge",
        memo="Reversal of charge",
    )
    return book


# ------------------------------------------------------------------ writing QIF


def qdate(d: date) -> str:
    if d.year >= 2000:
        return f"{d.month}/{d.day:>2}'{d.year % 100:02d}"
    return f"{d.month}/{d.day:>2}/{d.year % 100:02d}"


def qamount(a: Decimal) -> str:
    return f"{a:,.2f}"


def cleared_flag(e: Entry, rnd: random.Random) -> str:
    if e.cleared is not None:
        return e.cleared
    age = (END - e.d).days
    if age > 45:
        return "X"
    if age > 7:
        return "*" if rnd.random() < 0.8 else ""
    return ""


def write_qif(book: Book) -> str:
    rnd = random.Random(7)
    out: list[str] = ["!Option:AutoSwitch", "!Account"]
    for reg in book.regs.values():
        out += [f"N{reg.name}", f"T{reg.qtype}"]
        if reg.description:
            out.append(f"D{reg.description}")
        out.append("^")
    out.append("!Clear:AutoSwitch")
    out.append("!Type:Cat")
    for name, kind, desc in CATEGORIES:
        out.append(f"N{name}")
        if desc:
            out.append(f"D{desc}")
        out += [kind, "^"]
    out += ["!Type:Class", "NFamily", "DFamily expenses", "^", "NBusiness", "^"]
    out += ["!Type:Memorized", "KC", "T-149.00", "PUnifi", "LUtilities:Internet", "^"]
    for reg in book.regs.values():
        out += ["!Option:AutoSwitch", "!Account", f"N{reg.name}", f"T{reg.qtype}", "^"]
        if reg.qtype == "Invst":
            out += [
                "!Type:Invst",
                "D3/28'17",
                "NBuy",
                "YMaybank",
                "I8.50",
                "Q100",
                "T850.00",
                "CX",
                "^",
                "D6/28'17",
                "NDiv",
                "YMaybank",
                "T25.00",
                "^",
            ]
            continue
        out.append(f"!Type:{reg.qtype}")
        for e in sorted(reg.entries, key=lambda e: e.d):
            out.append(f"D{qdate(e.d)}")
            out += [f"U{qamount(e.amount)}", f"T{qamount(e.amount)}"]
            flag = cleared_flag(e, rnd)
            if flag:
                out.append(f"C{flag}")
            if e.number:
                out.append(f"N{e.number}")
            if e.payee:
                out.append(f"P{e.payee}")
            if e.memo:
                out.append(f"M{e.memo}")
            if e.category:
                out.append(f"L{e.category}")
            for cat, amt, memo in e.splits:
                out.append(f"S{cat}")
                if memo:
                    out.append(f"E{memo}")
                out.append(f"${qamount(amt)}")
            out.append("^")
    return "\r\n".join(out) + "\r\n"


def expected(book: Book) -> dict:
    years = list(range(START.year, END.year)) + [END.year]
    result: dict[str, dict[str, str]] = {}
    for reg in book.regs.values():
        if reg.qtype == "Invst":
            continue
        balances = {}
        for y in years:
            cutoff = date(y, 12, 31) if y < END.year else END
            bal = sum((e.amount for e in reg.entries if e.d <= cutoff), Decimal(0))
            balances[cutoff.isoformat()] = str(bal)
        result[reg.name] = balances
    return result


def main() -> None:
    book = build()
    (HERE / "sample_quicken_10y.qif").write_bytes(write_qif(book).encode("cp1252"))
    (HERE / "sample_quicken_10y.expected.json").write_text(
        json.dumps(expected(book), indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
