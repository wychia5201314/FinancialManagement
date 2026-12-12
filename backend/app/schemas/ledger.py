from datetime import date
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, field_validator

CENT = Decimal("0.01")

# Money in API input: at most 2 decimal places (ringgit and sen), never a float.
MoneyIn = Annotated[Decimal, Field(max_digits=17, decimal_places=2)]
# Money in API output: always a string with exactly 2 decimals, e.g. "1234.50".
MoneyOut = Annotated[
    Decimal, PlainSerializer(lambda d: str(d.quantize(CENT)), return_type=str, when_used="json")
]

AccountType = Literal["ASSET", "LIABILITY", "EQUITY", "INCOME", "EXPENSE"]
# Currencies offered for accounts (ISO 4217). Ringgit is the base for every report.
CURRENCIES = (
    "MYR",
    "USD",
    "SGD",
    "EUR",
    "GBP",
    "AUD",
    "NZD",
    "CNY",
    "HKD",
    "JPY",
    "THB",
    "IDR",
    "INR",
    "CHF",
    "CAD",
    "TWD",
    "KRW",
    "PHP",
    "VND",
    "AED",
)
Currency = Literal[CURRENCIES]  # type: ignore[valid-type]
Rate = Annotated[Decimal, Field(gt=0, max_digits=19, decimal_places=8)]


def _strip(v: str | None) -> str | None:
    if v is None:
        return None
    v = " ".join(v.split())
    return v or None


class AccountIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    type: AccountType
    subtype: str = "CATEGORY"
    parent_id: int | None = None
    note: str | None = Field(default=None, max_length=1000)
    opening_balance: MoneyIn = Decimal(0)  # in the account's currency
    opening_date: date | None = None
    currency: Currency = "MYR"
    # Ringgit per unit on the opening date, for a foreign-currency opening balance
    # (taken from the exchange-rate table when not given).
    opening_rate: Rate | None = None
    cost_method: Literal["AVERAGE", "FIFO"] = "AVERAGE"

    _clean = field_validator("name", "note")(_strip)


class AccountPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    subtype: str | None = None
    parent_id: int | None = None
    note: str | None = Field(default=None, max_length=1000)
    is_closed: bool | None = None
    sort_order: int | None = None
    cost_method: Literal["AVERAGE", "FIFO"] | None = None

    _clean = field_validator("name", "note")(_strip)


class AccountOut(BaseModel):
    id: int
    name: str
    full_name: str
    type: str
    subtype: str
    currency: str
    parent_id: int | None
    note: str | None
    is_closed: bool
    is_system: bool
    sort_order: int
    balance: MoneyOut  # book value in ringgit
    cleared_balance: MoneyOut
    posting_count: int
    # In the account's own currency (equal to balance for ringgit accounts).
    balance_native: MoneyOut
    cleared_native: MoneyOut
    # Value today in ringgit: foreign balances at the latest rate, investments at the
    # latest prices. Equal to balance when nothing needs revaluing.
    market_value: MoneyOut
    cost_method: str


class PostingIn(BaseModel):
    account_id: int
    amount: MoneyIn  # ringgit
    fx_amount: MoneyIn | None = None  # for a foreign-currency account: its own currency
    memo: str | None = Field(default=None, max_length=500)
    # "R" is accepted only when editing a reconciled transaction, for the lines that
    # were already reconciled; reconciling itself is done by the reconciliation wizard.
    cleared: Literal["U", "C", "R"] = "U"

    _clean = field_validator("memo")(_strip)


class TxnIn(BaseModel):
    date: date
    payee: str | None = Field(default=None, max_length=200)
    memo: str | None = Field(default=None, max_length=1000)
    reference: str | None = Field(default=None, max_length=64)
    tags: list[str] = Field(default_factory=list, max_length=20)
    postings: list[PostingIn] = Field(min_length=2, max_length=200)

    _clean = field_validator("payee", "memo", "reference")(_strip)


class PostingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    account_id: int
    amount: MoneyOut
    fx_amount: MoneyOut | None = None
    memo: str | None
    cleared: str


class TxnOut(BaseModel):
    id: int
    date: date
    payee: str | None
    memo: str | None
    reference: str | None
    status: str
    tags: list[str]
    postings: list[PostingOut]
    attachments: int = 0


class RegisterRow(BaseModel):
    posting_id: int
    txn: TxnOut
    amount: MoneyOut
    cleared: str
    balance: MoneyOut  # running balance after this row (void rows don't move it)
    counterpart: str  # category name, "Transfer: <account>", or "Split"


class RegisterOut(BaseModel):
    account: AccountOut
    rows: list[RegisterRow]
    total_rows: int


class ClearedIn(BaseModel):
    cleared: Literal["U", "C"]


class PayeeOut(BaseModel):
    id: int
    name: str
    default_account_id: int | None
    txn_count: int


class PayeePatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    default_account_id: int | None = None

    _clean = field_validator("name")(_strip)


class SummaryAccount(BaseModel):
    id: int
    name: str
    type: str
    subtype: str
    balance: MoneyOut


class SummaryOut(BaseModel):
    month: str
    net_worth: MoneyOut
    assets: MoneyOut
    liabilities: MoneyOut
    income: MoneyOut
    expenses: MoneyOut
    savings_rate: float | None  # (income - expenses) / income, None when no income
    accounts: list[SummaryAccount]
