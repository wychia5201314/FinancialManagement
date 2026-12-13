import { api } from "./client";

export interface CategoryRow {
  category_id: number;
  name: string;
  full_name: string;
  type: "INCOME" | "EXPENSE";
  depth: number;
  has_children: boolean;
}

export interface IncomeExpense {
  columns: { label: string; from: string; to: string }[];
  rows: (CategoryRow & { values: string[]; total: string })[];
  income: string[];
  expense: string[];
  net: string[];
}

export interface NetWorthReport {
  columns: { label: string; date: string }[];
  rows: { account_id: number; name: string; type: "ASSET" | "LIABILITY"; subtype: string; values: string[] }[];
  assets: string[];
  liabilities: string[];
  net_worth: string[];
}

export interface CashFlowRow {
  account_id: number;
  name: string;
  type: string;
  subtype: string;
  opening: string;
  money_in: string;
  money_out: string;
  transfers_in: string;
  transfers_out: string;
  closing: string;
}

export interface CashFlow {
  from: string;
  to: string;
  rows: CashFlowRow[];
  totals: Omit<CashFlowRow, "account_id" | "name" | "type" | "subtype">;
}

export interface BudgetVsActual {
  from: string;
  to: string;
  rows: (CategoryRow & { budget: string; actual: string; variance: string; variance_pct: number | null })[];
  totals: { income_budget: string; income_actual: string; expense_budget: string; expense_actual: string };
}

export interface ByPayee {
  group: "payee" | "tag";
  months: string[];
  rows: { name: string; spent: string; earned: string; count: number; trend: string[] }[];
  total_spent: string;
  total_earned: string;
}

export interface Ratios {
  year: number;
  from: string;
  to: string;
  income: string;
  expenses: string;
  tax: string;
  net_worth_start: string;
  net_worth_end: string;
  net_worth_change: string;
  measures: { key: string; label: string; value: number | null; unit: string; guide: string; good: boolean; detail: string }[];
}

export interface Receipt {
  txn_id: number;
  date: string;
  payee: string | null;
  category: string | null;
  memo: string | null;
  reference: string | null;
  amount: string;
  attachments: number;
}

export interface ReliefRow {
  code: string;
  name: string;
  cap: string | null;
  parent_code: string | null;
  kind: "CLAIM" | "AUTO";
  note: string | null;
  from_spending: string;
  from_accounts: string;
  manual: string;
  claimed: string;
  claimable: string;
  unused: string | null;
  over_cap: string | null;
  receipts: Receipt[];
  with_receipt: number;
  missing_receipts: number;
}

export interface TaxReport {
  ya: number;
  reliefs: ReliefRow[];
  total_claimable: string;
  evidence: { transactions: number; with_receipt: number; missing: number };
  claims: { id: number; relief_code: string; amount: string; note: string | null }[];
}

export interface TaxMapping {
  id: number;
  relief_code: string;
  kind: "category" | "tag" | "account";
  source_id: number;
  label: string | null;
}

const qs = (params: Record<string, string | number | undefined | null>) => {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
  return q.toString();
};

/** The URL that downloads a report as CSV (the browser sends the session cookie). */
export const csvUrl = (path: string, params: Record<string, string | number | undefined | null>) =>
  `/api${path}?${qs({ ...params, format: "csv" })}`;

export const reportsApi = {
  incomeExpense: (p: { from: string; to: string; interval: string; tag_id?: number | null }) =>
    api<IncomeExpense>(`/reports/income-expense?${qs(p)}`),
  netWorth: (p: { from: string; to: string; interval: string }) => api<NetWorthReport>(`/reports/net-worth?${qs(p)}`),
  cashFlow: (p: { from: string; to: string }) => api<CashFlow>(`/reports/cash-flow?${qs(p)}`),
  budgetVsActual: (p: { from: string; to: string }) => api<BudgetVsActual>(`/reports/budget-vs-actual?${qs(p)}`),
  byPayee: (p: { from: string; to: string; group: string }) => api<ByPayee>(`/reports/by-payee?${qs(p)}`),
  ratios: (year: number) => api<Ratios>(`/reports/ratios?year=${year}`),
  taxYears: () => api<number[]>("/tax/years"),
  taxReport: (ya: number) => api<TaxReport>(`/tax/${ya}/report`),
  copyTaxYear: (ya: number, source: number) => api<{ copied: number }>(`/tax/${ya}/copy-from/${source}`, { method: "POST" }),
  updateRelief: (ya: number, code: string, body: { name?: string; cap?: string | null; note?: string | null }) =>
    api<TaxReport>(`/tax/${ya}/reliefs/${code}`, { method: "PATCH", body }),
  addRelief: (ya: number, body: { code: string; name: string; cap: string | null; parent_code: string | null; note: string | null }) =>
    api<TaxReport>(`/tax/${ya}/reliefs`, { method: "POST", body }),
  addClaim: (ya: number, body: { relief_code: string; amount: string; note: string | null }) =>
    api<TaxReport>(`/tax/${ya}/claims`, { method: "POST", body }),
  deleteClaim: (id: number) => api<void>(`/tax/claims/${id}`, { method: "DELETE" }),
  mappings: () => api<TaxMapping[]>("/tax/mappings"),
  setMapping: (kind: TaxMapping["kind"], source_id: number, relief_code: string | null) =>
    api<TaxMapping[]>("/tax/mappings", { method: "PUT", body: { kind, source_id, relief_code } }),
  tagsDetail: () => api<{ id: number; name: string }[]>("/tags/detail"),
};
