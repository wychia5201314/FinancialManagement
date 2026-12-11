import { Text, type TextProps } from "@mantine/core";

import { formatAmount, formatMoney } from "../lib";

/** An amount, red when negative. `symbol` adds "RM" (or the currency code, e.g. "USD"). */
export function Money({ value, symbol = true, currency = "MYR", ...props }: { value: string; symbol?: boolean; currency?: string } & TextProps) {
  const negative = Number(value) < 0;
  return (
    <Text component="span" c={negative ? "red.7" : undefined} style={{ fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" }} {...props}>
      {symbol ? (currency === "MYR" ? formatMoney(value) : `${currency} ${formatAmount(value)}`) : formatAmount(value)}
    </Text>
  );
}
