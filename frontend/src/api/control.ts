import { api } from "./client";
import type { TxnInput } from "./ledger";

export interface ReconRow {
  posting_id: number;
  txn_id: number;
  date: string;
  payee: string | null;
  memo: string | null;
  reference: string | null;
  counterpart: string | null;
  amount: string;
  cleared: boolean;
  after_statement: boolean;
}

export interface Reconciliation {
  id: number;
  account_id: number;
  account_name: string;
  currency: string;
  type: "ASSET" | "LIABILITY";
  status: "IN_PROGRESS" | "FINISHED" | "UNDONE";
  statement_date: string;
  statement_balance: string;
  opening_balance: string;
  cleared_balance: string;
  difference: string;
  rows: ReconRow[];
}

export interface ReconHistory {
  in_progress_id: number | null;
  history: { id: number; status: string; statement_date: string; statement_balance: string; finished_at: string | null; postings: number; adjustment_txn_id: number | null }[];
}

export interface BackupStatus {
  ok: boolean;
  problem: string | null;
  time?: string;
  hours_ago?: number;
  file?: string | null;
  size?: number | null;
  offsite?: "ok" | "failed" | "off" | null;
  message?: string | null;
}

export interface SystemStatus {
  version: string;
  server_time: string;
  database_bytes: number;
  transactions: number;
  accounts: number;
  backup: BackupStatus | null;
}

export interface DataCheck {
  backup: BackupStatus | null;
  as_of: string;
  lock_date: string | null;
  issues: number;
  summary: Record<string, number>;
  unbalanced: { txn_id: number; date: string; sum: string; postings: number }[];
  uncategorised: {
    count: number;
    count_last_year: number;
    total_last_year: string;
    recent: { txn_id: number; date: string; payee: string | null; amount: string; kind: string; account_id: number | null; account: string | null }[];
  };
  duplicates: { account_id: number; account: string; date: string; amount: string; payee: string | null; txn_ids: number[]; count: number }[];
  reconciliation: { account_id: number; account: string; last_reconciled: string | null; unreconciled: number }[];
  rates: { currency: string; last_rate: string | null }[];
  prices: { security_id: number; symbol: string; last_price: string | null }[];
  negative_cash: { account_id: number; account: string; cash: string; currency: string }[];
  future: { txn_id: number; date: string }[];
}

export type Frequency = "WEEKLY" | "FORTNIGHTLY" | "MONTHLY" | "QUARTERLY" | "HALF_YEARLY" | "YEARLY";

export interface Schedule {
  id: number;
  name: string;
  frequency: Frequency;
  next_date: string;
  end_date: string | null;
  auto_post: boolean;
  remind_days: number;
  is_active: boolean;
  last_posted: string | null;
  template: Omit<TxnInput, "date">;
  account_id: number;
  account: string | null;
  amount: string;
  counterpart: string | null;
}

export interface ScheduleInput {
  name: string;
  frequency: Frequency;
  next_date: string;
  end_date: string | null;
  auto_post: boolean;
  remind_days: number;
  is_active: boolean;
  template?: Omit<TxnInput, "date"> | null;
  from_txn_id?: number | null;
}

export type Upcoming = Schedule & { date: string; status: "overdue" | "due" | "upcoming"; is_next: boolean };

export const FREQUENCIES: { value: Frequency; label: string }[] = [
  { value: "WEEKLY", label: "Every week" },
  { value: "FORTNIGHTLY", label: "Every 2 weeks" },
  { value: "MONTHLY", label: "Every month" },
  { value: "QUARTERLY", label: "Every 3 months" },
  { value: "HALF_YEARLY", label: "Every 6 months" },
  { value: "YEARLY", label: "Every year" },
];

export const controlApi = {
  lock: () => api<{ lock_date: string | null }>("/settings/lock"),
  setLock: (lock_date: string | null) => api<{ lock_date: string | null }>("/settings/lock", { method: "PUT", body: { lock_date } }),
  startRecon: (account_id: number, statement_date: string, statement_balance: string) =>
    api<Reconciliation>("/reconciliations", { method: "POST", body: { account_id, statement_date, statement_balance } }),
  recon: (id: number) => api<Reconciliation>(`/reconciliations/${id}`),
  finishRecon: (id: number, adjust: boolean) => api<Reconciliation>(`/reconciliations/${id}/finish`, { method: "POST", body: { adjust } }),
  cancelRecon: (id: number) => api<void>(`/reconciliations/${id}`, { method: "DELETE" }),
  reconHistory: (accountId: number) => api<ReconHistory>(`/accounts/${accountId}/reconciliations`),
  undoLastRecon: (accountId: number) => api<{ undone: number }>(`/accounts/${accountId}/reconciliations/undo-last`, { method: "POST" }),
  dataCheck: () => api<DataCheck>("/data-check"),
  systemStatus: () => api<SystemStatus>("/system/status"),
  schedules: () => api<Schedule[]>("/schedules"),
  createSchedule: (body: ScheduleInput) => api<Schedule>("/schedules", { method: "POST", body }),
  updateSchedule: (id: number, body: ScheduleInput) => api<Schedule>(`/schedules/${id}`, { method: "PUT", body }),
  deleteSchedule: (id: number) => api<void>(`/schedules/${id}`, { method: "DELETE" }),
  postSchedule: (id: number) => api<{ txn_id: number; date: string }>(`/schedules/${id}/post`, { method: "POST" }),
  skipSchedule: (id: number) => api<{ next_date: string }>(`/schedules/${id}/skip`, { method: "POST" }),
  runDue: () => api<{ posted: { schedule: string; date: string; txn_id: number }[]; errors: string[] }>("/schedules/run-due", { method: "POST" }),
  upcoming: (days = 30) => api<Upcoming[]>(`/schedules/upcoming?days=${days}`),
};
