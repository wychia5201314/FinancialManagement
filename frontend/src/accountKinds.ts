import type { Account, AccountType } from "./api/ledger";

export interface Kind {
  subtype: string;
  type: AccountType;
  label: string;
}

export interface KindGroup {
  group: string;
  kinds: Kind[];
}

/** Account kinds as people think of them, grouped the way the Accounts page shows them. */
export const KIND_GROUPS: KindGroup[] = [
  {
    group: "Banking",
    kinds: [
      { subtype: "CHECKING", type: "ASSET", label: "Current account" },
      { subtype: "SAVINGS", type: "ASSET", label: "Savings account" },
      { subtype: "CASH", type: "ASSET", label: "Cash" },
      { subtype: "EWALLET", type: "ASSET", label: "E-wallet (Touch 'n Go, GrabPay…)" },
      { subtype: "FIXED_DEPOSIT", type: "ASSET", label: "Fixed deposit" },
    ],
  },
  {
    group: "Savings & retirement",
    kinds: [
      { subtype: "EPF", type: "ASSET", label: "EPF / KWSP" },
      { subtype: "ASB", type: "ASSET", label: "ASB / ASNB" },
      { subtype: "TABUNG_HAJI", type: "ASSET", label: "Tabung Haji" },
      { subtype: "PRS", type: "ASSET", label: "Private Retirement Scheme (PRS)" },
      { subtype: "SSPN", type: "ASSET", label: "SSPN" },
    ],
  },
  {
    group: "Investments",
    kinds: [{ subtype: "INVESTMENT", type: "ASSET", label: "Investment / brokerage" }],
  },
  {
    group: "Property & other assets",
    kinds: [
      { subtype: "PROPERTY", type: "ASSET", label: "Property" },
      { subtype: "VEHICLE", type: "ASSET", label: "Vehicle" },
      { subtype: "RECEIVABLE", type: "ASSET", label: "Money owed to me" },
      { subtype: "OTHER_ASSET", type: "ASSET", label: "Other asset" },
    ],
  },
  {
    group: "Credit cards",
    kinds: [{ subtype: "CREDIT_CARD", type: "LIABILITY", label: "Credit card" }],
  },
  {
    group: "Loans",
    kinds: [
      { subtype: "MORTGAGE", type: "LIABILITY", label: "Home loan / mortgage" },
      { subtype: "HIRE_PURCHASE", type: "LIABILITY", label: "Hire purchase (car loan)" },
      { subtype: "LOAN", type: "LIABILITY", label: "Personal loan" },
      { subtype: "STUDY_LOAN", type: "LIABILITY", label: "Study loan (PTPTN)" },
      { subtype: "OTHER_LIABILITY", type: "LIABILITY", label: "Other liability" },
    ],
  },
];

const BY_SUBTYPE = new Map(KIND_GROUPS.flatMap((g) => g.kinds.map((k) => [k.subtype, { ...k, group: g.group }])));

export function kindOf(subtype: string): (Kind & { group: string }) | undefined {
  return BY_SUBTYPE.get(subtype);
}

/** Real accounts (money you have or owe), not categories or system equity. */
export function isMoneyAccount(a: Pick<Account, "type">): boolean {
  return a.type === "ASSET" || a.type === "LIABILITY";
}

/** Column headings for a register, from the account's point of view. */
export function registerLabels(a: Pick<Account, "type">): { out: string; in: string } {
  return a.type === "LIABILITY" ? { out: "Charge", in: "Payment" } : { out: "Withdrawal", in: "Deposit" };
}
