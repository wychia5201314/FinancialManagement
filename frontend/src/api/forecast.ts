import { api } from "./client";

export interface Assumptions {
  birth_year: number | null;
  retire_age: number;
  plan_to_age: number;
  inflation: number;
  salary_growth: number;
  returns: { epf: number; invest: number; cash: number; property: number; vehicle: number; other: number };
  invest_share: number;
  epf_monthly: number | null;
  savings_monthly: number | null;
  retirement_spending_monthly: number | null;
  epf_benchmarks: Record<string, number>;
}

export interface Pace {
  from: string;
  to: string;
  income: string;
  spending: string;
  epf: string;
  loan_principal: string;
  other_savings: string;
}

export interface YearRow {
  year: number;
  age: number;
  epf: string;
  invest: string;
  cash: string;
  property: string;
  vehicle: string;
  other: string;
  debts: string;
  liquid: string;
  net_worth: string;
  spending: string;
  shortfall: string;
  deflator: string;
}

export interface Forecast {
  assumptions: Assumptions;
  pace: Pace;
  needs_birth_year?: boolean;
  used?: { epf_monthly: string; savings_monthly: string; retirement_spending_monthly: string };
  age?: number;
  years?: YearRow[];
  at_retirement?: YearRow | null;
  epf_at_55?: string | null;
  runs_out_at?: number | null;
  shortfall?: string;
  left_at_end?: string;
  extra_monthly_needed?: string | null;
  epf_benchmark?: { projected_today_money: string; levels: { name: string; amount: string; reached: boolean }[] } | null;
}

export interface GoalOutlook {
  id: number;
  name: string;
  kind: "TARGET" | "EMERGENCY";
  target_amount: string;
  target_date: string | null;
  current: string;
  remaining: string;
  pct: number | null;
  monthly_needed: string | null;
  pace_monthly: string | null;
  projected_date: string | null;
  on_track: boolean | null;
}

export const forecastApi = {
  get: () => api<Forecast>("/forecast"),
  run: (a: Assumptions) => api<Forecast>("/forecast/run", { method: "POST", body: a }),
  save: (a: Assumptions) => api<Assumptions>("/forecast/assumptions", { method: "PUT", body: a }),
  goals: () => api<GoalOutlook[]>("/forecast/goals"),
};
