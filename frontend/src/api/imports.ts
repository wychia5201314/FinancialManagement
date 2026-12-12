import { ApiError, api } from "./client";

export type BatchStatus = "STAGED" | "COMMITTED" | "UNDONE";

export interface QifAccountMap {
  action: "create" | "existing" | "skip";
  account_id: number | null;
  type?: "ASSET" | "LIABILITY";
  subtype?: string;
  cost_method?: "AVERAGE" | "FIFO";
}

export interface QifCategoryMap {
  action: "create" | "existing";
  account_id: number | null;
  type: "INCOME" | "EXPENSE";
}

export interface QifOptions {
  date_order: "DMY" | "MDY" | null;
  accounts: Record<string, QifAccountMap>;
  categories: Record<string, QifCategoryMap>;
  skip_duplicates: boolean;
}

export interface QifStagedAccount {
  qif_name: string;
  qif_type: string;
  description: string | null;
  in_file: boolean;
  txn_count: number;
  first_date: string | null;
  last_date: string | null;
  ending_balance: string;
  year_ends: Record<string, string>;
  duplicates: number;
  holdings?: { security: string; units: string; cost: string }[] | null;
  cash?: string;
  cost_method?: "AVERAGE" | "FIFO";
}

export interface QifStaged {
  date_order: "DMY" | "MDY";
  date_order_detected: boolean;
  date_order_conflict: boolean;
  date_samples?: string[];
  first_date?: string | null;
  last_date?: string | null;
  accounts: QifStagedAccount[];
  categories: { path: string; count: number; total: string }[];
  classes?: string[];
  skipped_sections?: Record<string, number>;
  counts: Record<string, number>;
  warnings: string[];
}

export interface CsvOptions {
  delimiter: string;
  skip_rows: number;
  has_header: boolean;
  date_col: number | null;
  date_order: "DMY" | "MDY" | "YMD";
  description_cols: number[];
  amount_mode: "single" | "split";
  amount_col: number | null;
  debit_col: number | null;
  credit_col: number | null;
  negate: boolean;
  reference_col: number | null;
  save_profile?: string | null;
}

export interface CsvRow {
  row: number;
  date: string;
  amount: string;
  description: string;
  reference: string | null;
  status: "new" | "duplicate" | "transfer";
  note: string | null;
  include: boolean;
  payee: string;
  account_id: number;
  rule_id: number | null;
}

export interface CsvStaged {
  columns: string[];
  preview: string[][];
  rows: CsvRow[];
  counts: Record<string, number | string>;
  first_date: string | null;
  last_date: string | null;
  warnings: string[];
}

export interface Batch<O = unknown, S = unknown> {
  id: number;
  kind: "QIF" | "CSV";
  filename: string;
  status: BatchStatus;
  account_id: number | null;
  options: O;
  staged: S;
  result: Record<string, unknown> | null;
  created_at: string;
  committed_at: string | null;
  undone_at: string | null;
}

export type QifBatch = Batch<QifOptions, QifStaged>;
export type CsvBatch = Batch<CsvOptions, CsvStaged>;

export interface BatchListItem {
  id: number;
  kind: "QIF" | "CSV";
  filename: string;
  status: BatchStatus;
  created_at: string;
  committed_at: string | null;
  undone_at: string | null;
  result: Record<string, unknown> | null;
}

export interface Verification {
  batch_id: number;
  accounts: {
    qif_name: string;
    account_id: number;
    account_name: string;
    type: string;
    years: { date: string; app: string; file: string | null; quicken: string | null; difference: string | null }[];
  }[];
}

export interface Rule {
  id: number;
  priority: number;
  match_op: "contains" | "starts_with" | "equals";
  match_value: string;
  set_payee: string | null;
  set_account_id: number | null;
}

export type RuleInput = Omit<Rule, "id">;

export interface CsvProfile {
  id: number;
  name: string;
  options: CsvOptions;
}

/** Multipart upload; the JSON helper in client.ts only sends JSON bodies. */
async function upload<T>(path: string, form: FormData): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method: "POST",
    credentials: "same-origin",
    headers: { "X-Requested-With": "fetch" },
    body: form,
  });
  if (!res.ok) {
    let message = res.statusText;
    try {
      const data = await res.json();
      if (typeof data.detail === "string") message = data.detail;
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, message);
  }
  return (await res.json()) as T;
}

export const importsApi = {
  list: () => api<BatchListItem[]>("/imports"),
  get: <B extends Batch>(id: number) => api<B>(`/imports/${id}`),
  uploadQif: (file: File) => {
    const form = new FormData();
    form.append("file", file);
    return upload<QifBatch>("/imports/qif", form);
  },
  uploadCsv: (file: File, accountId: number, profileId: number | null) => {
    const form = new FormData();
    form.append("file", file);
    form.append("account_id", String(accountId));
    if (profileId) form.append("profile_id", String(profileId));
    return upload<CsvBatch>("/imports/csv", form);
  },
  uploadPdf: (file: File, accountId: number, password: string) => {
    const form = new FormData();
    form.append("file", file);
    form.append("account_id", String(accountId));
    if (password) form.append("password", password);
    return upload<CsvBatch>("/imports/pdf", form);
  },
  setQifOptions: (id: number, body: Partial<QifOptions>) =>
    api<QifBatch>(`/imports/${id}/qif-options`, { method: "PUT", body }),
  setCsvOptions: (id: number, body: CsvOptions) => api<CsvBatch>(`/imports/${id}/csv-options`, { method: "PUT", body }),
  commit: (id: number, rows?: Record<string, { include?: boolean; payee?: string; account_id?: number }>) =>
    api<Batch>(`/imports/${id}/commit`, { method: "POST", body: rows ? { rows } : undefined }),
  undo: (id: number) => api<Batch>(`/imports/${id}/undo`, { method: "POST" }),
  discard: (id: number) => api<void>(`/imports/${id}`, { method: "DELETE" }),
  verification: (id: number) => api<Verification>(`/imports/${id}/verification`),
  setVerification: (id: number, quicken: Record<string, Record<string, string | null>>) =>
    api<Verification>(`/imports/${id}/verification`, { method: "PUT", body: { quicken } }),
  rules: () => api<Rule[]>("/rules"),
  createRule: (body: RuleInput) => api<Rule>("/rules", { method: "POST", body }),
  updateRule: (id: number, body: RuleInput) => api<Rule>(`/rules/${id}`, { method: "PUT", body }),
  deleteRule: (id: number) => api<void>(`/rules/${id}`, { method: "DELETE" }),
  profiles: () => api<CsvProfile[]>("/csv-profiles"),
  deleteProfile: (id: number) => api<void>(`/csv-profiles/${id}`, { method: "DELETE" }),
};
