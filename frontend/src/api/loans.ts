import { api } from "./client";

export interface RateChange {
  id: number;
  effective: string;
  annual_rate: string;
  instalment: string | null;
}

export interface LoanInput {
  account_id: number;
  method: "REDUCING" | "FLAT";
  interest_basis: "MONTHLY" | "DAILY";
  principal: string;
  annual_rate: string;
  term_months: number;
  first_payment: string;
  instalment: string | null;
  payment_account_id: number | null;
  interest_category_id: number;
  lender: string | null;
  note: string | null;
}

export interface Loan extends LoanInput {
  id: number;
  account: string | null;
  scheduled_instalment: string;
  rate_changes: RateChange[];
  schedule_id: number | null;
  owed: string;
  rate_now: string;
  instalment_now: string | null;
  next_date: string | null;
  months_left: number;
  payoff_date: string | null;
  interest_left: string;
  interest_paid: string;
  interest_paid_year: string;
  paid_off_pct: number;
  problem: string | null;
  settlement?: { rebate: string; amount: string };
}

export interface ScheduleRow {
  n: number;
  date: string;
  payment: string;
  interest: string;
  principal: string;
  balance: string;
  rate: string;
}

export interface LoanDetail extends Loan {
  original: ScheduleRow[];
  ahead: ScheduleRow[];
  history: { date: string; owed: string }[];
}

export interface Split {
  date: string;
  instalment_no: number;
  amount: string;
  interest: string;
  principal: string;
  owed_before: string;
  owed_after: string;
}

export interface WhatIf {
  months_left: number;
  payoff_date: string | null;
  interest_left: string;
  new_months_left: number;
  new_payoff_date: string;
  new_interest_left: string;
  months_saved: number;
  interest_saved: string;
  note: string | null;
}

export const loansApi = {
  list: () => api<Loan[]>("/loans"),
  get: (id: number) => api<LoanDetail>(`/loans/${id}`),
  create: (body: LoanInput) => api<Loan>("/loans", { method: "POST", body }),
  update: (id: number, body: LoanInput) => api<Loan>(`/loans/${id}`, { method: "PUT", body }),
  remove: (id: number) => api<void>(`/loans/${id}`, { method: "DELETE" }),
  addRate: (id: number, body: { effective: string; annual_rate: string; instalment: string | null }) =>
    api<Loan>(`/loans/${id}/rates`, { method: "POST", body }),
  removeRate: (id: number, rateId: number) => api<void>(`/loans/${id}/rates/${rateId}`, { method: "DELETE" }),
  split: (id: number, date: string, amount?: string) =>
    api<Split>(`/loans/${id}/split?date=${date}${amount ? `&amount=${amount}` : ""}`),
  pay: (id: number, body: { date: string; amount: string | null; from_account_id: number | null }) =>
    api<Split & { txn_id: number }>(`/loans/${id}/payments`, { method: "POST", body }),
  whatIf: (id: number, extra: string, lump: string) =>
    api<WhatIf>(`/loans/${id}/what-if?extra_monthly=${extra || 0}&lump_sum=${lump || 0}`),
  makeSchedule: (id: number, body: { auto_post: boolean; remind_days: number }) =>
    api<{ schedule_id: number; next_date: string }>(`/loans/${id}/schedule`, { method: "POST", body }),
};
