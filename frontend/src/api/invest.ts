import { api } from "./client";

export type InvAction = "BUY" | "SELL" | "DIV" | "REINVEST" | "BONUS" | "SPLIT" | "SHARES_IN" | "SHARES_OUT" | "INTEREST" | "FEE";

export interface Security {
  id: number;
  symbol: string;
  name: string;
  kind: "SHARE" | "UNIT_TRUST" | "ETF" | "REIT" | "BOND" | "OTHER";
  currency: string;
  exchange: string | null;
  lot_size: number;
  note: string | null;
  price?: string | null;
  price_date?: string | null;
}

export type SecurityInput = Omit<Security, "id" | "price" | "price_date">;

export interface Holding {
  security_id: number;
  symbol: string;
  name: string;
  kind: Security["kind"];
  units: string;
  avg_cost: string;
  cost: string;
  price: string | null;
  price_date: string | null;
  value: string;
  value_myr: string | null;
  gain: string;
  gain_pct: number | null;
}

export interface HoldingsAccount {
  account_id: number;
  name: string;
  currency: string;
  cost_method: "AVERAGE" | "FIFO";
  rate: string | null;
  cash: string;
  holdings: Holding[];
  cost: string;
  holdings_value: string;
  value: string;
  value_myr: string | null;
  gain: string;
}

export interface Holdings {
  as_of: string;
  accounts: HoldingsAccount[];
  total_value: string;
  total_holdings: string;
  total_cost: string;
  total_cash: string;
  total_gain: string;
}

export interface InvTxn {
  id: number;
  account_id: number;
  security_id: number | null;
  action: InvAction;
  trade_date: string;
  quantity: string | null;
  price: string | null;
  fees: string;
  amount: string | null;
  ratio: string | null;
  category_id: number | null;
  memo: string | null;
  txn_id: number | null;
}

export interface InvTxnInput {
  account_id: number;
  action: InvAction;
  trade_date: string;
  security_id: number | null;
  quantity: string | null;
  price: string | null;
  fees: string;
  amount: string | null;
  ratio: string | null;
  category_id: number | null;
  memo: string | null;
}

export interface FxRate {
  id: number;
  currency: string;
  date: string;
  rate: string;
}

export interface IncomeRow {
  account: string;
  currency: string;
  symbol: string;
  dividends: string;
  withholding: string;
  realised: string;
  proceeds: string;
}

export const investApi = {
  securities: () => api<Security[]>("/securities"),
  createSecurity: (body: SecurityInput) => api<Security>("/securities", { method: "POST", body }),
  updateSecurity: (id: number, body: SecurityInput) => api<Security>(`/securities/${id}`, { method: "PUT", body }),
  deleteSecurity: (id: number) => api<void>(`/securities/${id}`, { method: "DELETE" }),
  prices: (id: number) => api<{ date: string; price: string }[]>(`/securities/${id}/prices`),
  setPrices: (items: { security_id: number; date: string; price: string }[]) => api<{ saved: number }>("/prices", { method: "PUT", body: { items } }),
  holdings: (date?: string, accountId?: number) => {
    const q = new URLSearchParams();
    if (date) q.set("date", date);
    if (accountId) q.set("account_id", String(accountId));
    return api<Holdings>(`/investments/holdings?${q}`);
  },
  transactions: (accountId: number) => api<InvTxn[]>(`/investments/transactions?account_id=${accountId}`),
  createTxn: (body: InvTxnInput) => api<InvTxn>("/investments/transactions", { method: "POST", body }),
  updateTxn: (id: number, body: InvTxnInput) => api<InvTxn>(`/investments/transactions/${id}`, { method: "PUT", body }),
  deleteTxn: (id: number) => api<void>(`/investments/transactions/${id}`, { method: "DELETE" }),
  income: (year: number) => api<{ year: number; rows: IncomeRow[] }>(`/investments/income?year=${year}`),
  rates: (currency?: string) => api<FxRate[]>(`/fx-rates${currency ? `?currency=${currency}` : ""}`),
  setRates: (items: { currency: string; date: string; rate: string }[]) => api<{ saved: number }>("/fx-rates", { method: "PUT", body: { items } }),
  deleteRate: (id: number) => api<void>(`/fx-rates/${id}`, { method: "DELETE" }),
};
