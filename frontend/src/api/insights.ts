import { api } from "./client";

export interface Subscription {
  payee: string;
  payee_id: number;
  category: string | null;
  category_id: number;
  frequency: "WEEKLY" | "MONTHLY" | "QUARTERLY" | "HALF_YEARLY" | "YEARLY";
  times: number;
  first_date: string;
  last_date: string;
  next_date: string;
  typical: string;
  last_amount: string;
  varies: boolean;
  yearly_cost: string;
  monthly_cost: string;
  price_rise: { from: string; to: string; pct: number } | null;
  status: "active" | "stopped";
  overdue: boolean;
  new: boolean;
  scheduled: boolean;
}

export interface Subscriptions {
  items: Subscription[];
  monthly_total: string;
  yearly_total: string;
  price_rises: number;
  due_soon: Subscription[];
}

export interface Change {
  name: string;
  this_month: string;
  usual: string;
  change: string;
  pct: number | null;
}

export interface SpendingChanges {
  month: string;
  partial: boolean;
  total: string;
  usual_total: string;
  categories: Change[];
  payees: Change[];
  new_payees: { name: string; amount: string }[];
  unusual: { txn_id: number; date: string; payee: string; category: string | null; amount: string; usual: string }[];
}

export const insightsApi = {
  subscriptions: () => api<Subscriptions>("/insights/subscriptions"),
  spending: (month: string) => api<SpendingChanges>(`/insights/spending?month=${month}`),
};
