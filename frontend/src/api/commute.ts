import { ApiError, api } from "./client";

export interface CommuteSettings {
  card_account_id: number | null;
  fare_category_id: number | null;
  topup_account_id: number | null;
  group: "day" | "trip";
}

export interface Trip {
  kind: "FARE" | "TOPUP";
  date: string;
  time: string | null;
  mode: string | null;
  route: string | null;
  amount: string;
  ref?: string;
  recorded?: boolean;
}

export interface ReadResult {
  trips: Trip[];
  balance: string | null;
  ledger_balance: string | null;
  problems: string[];
}

export interface CommuteReport {
  settings: CommuteSettings;
  card: { id: number; name: string; currency: string; balance: string } | null;
  this_month: { month: string; trips: number; cost: string; myr: string };
  average_fare: string | null;
  months: { month: string; trips: number; cost: string; myr: string }[];
  modes: { mode: string; trips: number; cost: string }[];
  routes: { route: string; trips: number; cost: string }[];
  weekdays: { day: string; trips: number; cost: string }[];
  recent: Trip[];
  last_trip: string | null;
}

export async function readScreens(files: File[]): Promise<ReadResult> {
  const form = new FormData();
  for (const f of files) form.append("files", f, f.name);
  const res = await fetch("/api/commute/read", { method: "POST", credentials: "same-origin", headers: { "X-Requested-With": "fetch" }, body: form });
  if (!res.ok) {
    let message = res.statusText;
    try {
      const d = await res.json();
      if (typeof d.detail === "string") message = d.detail;
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, message);
  }
  return (await res.json()) as ReadResult;
}

export const commuteApi = {
  report: () => api<CommuteReport>("/commute"),
  saveSettings: (s: CommuteSettings) => api<CommuteSettings>("/commute/settings", { method: "PUT", body: s }),
  record: (trips: Trip[]) =>
    api<{ fares: number; topups: number; transactions: number; skipped: number }>("/commute/record", {
      method: "POST",
      body: { trips: trips.map(({ kind, date, time, mode, route, amount }) => ({ kind, date, time, mode, route, amount })) },
    }),
};
