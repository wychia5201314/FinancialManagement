import { api } from "./client";

export type AccountType = "ASSET" | "LIABILITY" | "EQUITY" | "INCOME" | "EXPENSE";

export interface Account {
  id: number;
  name: string;
  full_name: string;
  type: AccountType;
  subtype: string;
  currency: string;
  parent_id: number | null;
  note: string | null;
  is_closed: boolean;
  is_system: boolean;
  sort_order: number;
  balance: string; // book value in ringgit
  cleared_balance: string;
  posting_count: number;
  balance_native: string; // in the account's own currency
  cleared_native: string;
  market_value: string; // ringgit today: investments at market, foreign at today's rate
  cost_method: "AVERAGE" | "FIFO";
}

export interface Posting {
  id?: number;
  account_id: number;
  amount: string;
  fx_amount?: string | null;
  memo: string | null;
  cleared: "U" | "C" | "R";
}

export interface Txn {
  id: number;
  date: string;
  payee: string | null;
  memo: string | null;
  reference: string | null;
  status: "POSTED" | "VOID";
  tags: string[];
  postings: Posting[];
  attachments?: number;
}

export interface TxnInput {
  date: string;
  payee: string | null;
  memo: string | null;
  reference: string | null;
  tags: string[];
  postings: { account_id: number; amount: string; fx_amount?: string | null; memo: string | null; cleared: "U" | "C" }[];
}

export interface RegisterRow {
  posting_id: number;
  txn: Txn;
  amount: string;
  cleared: "U" | "C" | "R";
  balance: string;
  counterpart: string;
}

export interface Register {
  account: Account;
  rows: RegisterRow[];
  total_rows: number;
}

export interface Payee {
  id: number;
  name: string;
  default_account_id: number | null;
  txn_count: number;
}

export interface Summary {
  month: string;
  net_worth: string;
  assets: string;
  liabilities: string;
  income: string;
  expenses: string;
  savings_rate: number | null;
  accounts: { id: number; name: string; type: AccountType; subtype: string; balance: string }[];
}

export interface AccountInput {
  name: string;
  type: AccountType;
  subtype: string;
  parent_id?: number | null;
  note?: string | null;
  opening_balance?: string;
  opening_date?: string | null;
  currency?: string;
  opening_rate?: string | null;
  cost_method?: "AVERAGE" | "FIFO";
}

export type AccountPatch = Partial<Pick<Account, "name" | "subtype" | "parent_id" | "note" | "is_closed" | "cost_method">>;

export const ledgerApi = {
  accounts: () => api<Account[]>("/accounts"),
  createAccount: (body: AccountInput) => api<Account>("/accounts", { method: "POST", body }),
  updateAccount: (id: number, body: AccountPatch) => api<Account>(`/accounts/${id}`, { method: "PATCH", body }),
  deleteAccount: (id: number, reassignTo?: number | null) =>
    api<void>(`/accounts/${id}${reassignTo ? `?reassign_to=${reassignTo}` : ""}`, { method: "DELETE" }),
  register: (id: number, params: { search?: string; date_from?: string; date_to?: string; limit?: number }) => {
    const q = new URLSearchParams();
    for (const [k, v] of Object.entries(params)) if (v) q.set(k, String(v));
    return api<Register>(`/accounts/${id}/register?${q}`);
  },
  createTxn: (body: TxnInput) => api<Txn>("/transactions", { method: "POST", body }),
  updateTxn: (id: number, body: TxnInput) => api<Txn>(`/transactions/${id}`, { method: "PUT", body }),
  voidTxn: (id: number) => api<Txn>(`/transactions/${id}/void`, { method: "POST" }),
  deleteTxn: (id: number) => api<void>(`/transactions/${id}`, { method: "DELETE" }),
  setCleared: (postingId: number, cleared: "U" | "C") =>
    api<void>(`/postings/${postingId}/cleared`, { method: "PUT", body: { cleared } }),
  payees: () => api<Payee[]>("/payees"),
  updatePayee: (id: number, body: { name?: string; default_account_id?: number | null }) =>
    api<Payee>(`/payees/${id}`, { method: "PATCH", body }),
  mergePayees: (source_ids: number[], target_id: number) =>
    api<Payee>("/payees/merge", { method: "POST", body: { source_ids, target_id } }),
  deleteUnusedPayees: () => api<{ removed: number }>("/payees/delete-unused", { method: "POST" }),
  tags: () => api<string[]>("/tags"),
  summary: (month: string) => api<Summary>(`/summary?month=${month}`),
};
