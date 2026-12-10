import { api } from "./client";

export type BudgetStatus = "ok" | "near" | "over" | "unbudgeted" | "none" | "short";
export type BudgetGroup = "NEEDS" | "WANTS" | "TAX";

export interface BudgetRow {
  category_id: number;
  name: string;
  full_name: string;
  type: "INCOME" | "EXPENSE";
  parent_id: number | null;
  depth: number;
  has_children: boolean;
  is_system: boolean;
  rollover: boolean;
  group: BudgetGroup | null;
  effective_group: BudgetGroup | null;
  own_budget: string;
  budget: string;
  carry_in: string;
  available: string;
  actual: string;
  remaining: string;
  pct: number | null;
  status: BudgetStatus;
}

export interface Split {
  after_tax_income: string;
  needs: string;
  wants: string;
  other: string;
  savings: string;
  needs_pct: number | null;
  wants_pct: number | null;
  savings_pct: number | null;
}

export interface MonthBudget {
  month: string;
  rows: BudgetRow[];
  totals: {
    income_budget: string;
    income_actual: string;
    expense_budget: string;
    expense_available: string;
    expense_actual: string;
    expense_remaining: string;
    unbudgeted_actual: string;
    left_to_budget: string;
  };
  fifty_thirty_twenty: { planned: Split; actual: Split };
}

export interface YearRow {
  category_id: number;
  name: string;
  full_name: string;
  type: "INCOME" | "EXPENSE";
  parent_id: number | null;
  depth: number;
  has_children: boolean;
  is_system: boolean;
  rollover: boolean;
  own_budget: string[];
  budget: string[];
  actual: string[];
  total_budget: string;
  total_actual: string;
  last_year_actual: string;
}

export interface YearBudget {
  year: number;
  rows: YearRow[];
  totals: { income_budget: string[]; income_actual: string[]; expense_budget: string[]; expense_actual: string[] };
}

export interface Goal {
  id: number;
  name: string;
  kind: "TARGET" | "EMERGENCY";
  target_amount: string;
  emergency_months: number;
  target_date: string | null;
  account_ids: number[];
  saved_manual: string;
  note: string | null;
  is_archived: boolean;
  current: string;
  remaining: string;
  pct: number | null;
  months_left: number | null;
  monthly_needed: string | null;
  average_monthly_spending: string | null;
}

export interface GoalInput {
  name: string;
  kind: "TARGET" | "EMERGENCY";
  target_amount: string | null;
  emergency_months: number;
  target_date: string | null;
  account_ids: number[];
  saved_manual: string;
  note: string | null;
  is_archived: boolean;
}

export interface Dashboard {
  month: string;
  budget: MonthBudget["totals"] & { watch: BudgetRow[] };
  spending_by_category: { category_id: number; name: string; actual: string; budget: string }[];
  trend: { month: string; income: string; expenses: string; net_worth: string }[];
  emergency: { liquid_assets: string; average_monthly_spending: string; months_covered: number | null };
  goals: Goal[];
  fifty_thirty_twenty: Split;
}

export type FillMode = "same" | "spread" | "last_year" | "average";

export const budgetApi = {
  month: (month: string) => api<MonthBudget>(`/budget/month?month=${month}`),
  year: (year: number) => api<YearBudget>(`/budget/year?year=${year}`),
  setAmounts: (items: { category_id: number; month: string; amount: string }[]) =>
    api<{ updated: number }>("/budget/amounts", { method: "PUT", body: { items } }),
  fill: (category_id: number, year: number, mode: FillMode, amount?: string) =>
    api<YearBudget>("/budget/fill", { method: "POST", body: { category_id, year, mode, amount: amount ?? null } }),
  copyMonth: (source: string, target: string, overwrite = false) =>
    api<{ copied: number }>("/budget/copy-month", { method: "POST", body: { source, target, overwrite } }),
  setSetting: (categoryId: number, body: { rollover?: boolean; group?: BudgetGroup | null }) =>
    api<{ rollover: boolean; group: BudgetGroup | null }>(`/budget/settings/${categoryId}`, { method: "PUT", body }),
  goals: () => api<Goal[]>("/goals"),
  createGoal: (body: GoalInput) => api<Goal>("/goals", { method: "POST", body }),
  updateGoal: (id: number, body: GoalInput) => api<Goal>(`/goals/${id}`, { method: "PUT", body }),
  deleteGoal: (id: number) => api<void>(`/goals/${id}`, { method: "DELETE" }),
  dashboard: (month: string) => api<Dashboard>(`/dashboard?month=${month}`),
};
