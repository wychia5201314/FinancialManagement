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

/** Pulls the base32 secret out of an otpauth:// URI, for manual entry into an authenticator. */
export function secretFromOtpauth(uri: string): string {
  const secret = new URL(uri).searchParams.get("secret") ?? "";
  return secret.replace(/(.{4})/g, "$1 ").trim();
}
