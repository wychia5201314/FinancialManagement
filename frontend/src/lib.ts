const formatters = new Map<string, Intl.NumberFormat>();

/** Formats an amount for display, e.g. formatMoney("1234.5") → "RM 1,234.50". */
export function formatMoney(amount: string | number, currency = "MYR"): string {
  let f = formatters.get(currency);
  if (!f) {
    f = new Intl.NumberFormat("en-MY", { style: "currency", currency, currencyDisplay: "symbol" });
    formatters.set(currency, f);
  }
  // Amounts arrive from the API as decimal strings; Number() is only used for display.
  return f.format(Number(amount)).replace(/^(-?)RM\s?/, "$1RM ");
}

/** Formats without the currency symbol, e.g. "1,234.50" (for register columns). */
export function formatAmount(amount: string | number): string {
  return new Intl.NumberFormat("en-MY", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(
    Number(amount),
  );
}

/**
 * Parses what a person typed ("1,234.5", "RM 12", "-3.10") into whole sen.
 * Returns null if it isn't a valid amount with at most 2 decimals.
 * All arithmetic on money in the UI is done in integer sen, never in floating point.
 */
export function parseCents(input: string): number | null {
  const s = input.replace(/RM/i, "").replace(/[,\s]/g, "");
  const m = /^(-)?(\d*)(?:\.(\d{0,2}))?$/.exec(s);
  if (!m || (m[2] === "" && (m[3] ?? "") === "")) return null;
  const cents = Number(m[2] || "0") * 100 + Number((m[3] ?? "").padEnd(2, "0"));
  if (!Number.isSafeInteger(cents)) return null;
  return m[1] ? -cents : cents;
}

/** Whole sen → API decimal string, e.g. -12345 → "-123.45". */
export function centsToString(cents: number): string {
  const sign = cents < 0 ? "-" : "";
  const abs = Math.abs(cents);
  return `${sign}${Math.floor(abs / 100)}.${String(abs % 100).padStart(2, "0")}`;
}

/** API decimal string → whole sen. */
export function toCents(amount: string): number {
  const c = parseCents(amount.replace(/(\.\d{2})\d*$/, "$1"));
  if (c === null) throw new Error(`Bad amount from server: ${amount}`);
  return c;
}

/** Pulls the base32 secret out of an otpauth:// URI, for manual entry into an authenticator. */
export function secretFromOtpauth(uri: string): string {
  const secret = new URL(uri).searchParams.get("secret") ?? "";
  return secret.replace(/(.{4})/g, "$1 ").trim();
}

/** Today's date in Malaysia as YYYY-MM-DD. */
export function todayMY(): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kuala_Lumpur" }).format(new Date());
}

export function formatDate(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString("en-MY", {
    day: "2-digit",
    month: "short",
    year: "numeric",
    timeZone: "UTC",
  });
}

/** "2026-07" moved by n months, e.g. shiftMonth("2026-01", -1) → "2025-12". */
export function shiftMonth(month: string, by: number): string {
  const [y, m] = month.split("-").map(Number);
  const d = new Date(Date.UTC(y, m - 1 + by, 1));
  return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}`;
}

/** "2026-07" → "July 2026" (or "Jul 26" when short). */
export function monthLabel(month: string, short = false): string {
  const [y, m] = month.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, 1)).toLocaleDateString("en-MY", {
    month: short ? "short" : "long",
    year: short ? "2-digit" : "numeric",
    timeZone: "UTC",
  });
}
