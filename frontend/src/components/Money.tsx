import { Text, type TextProps } from "@mantine/core";

import { formatAmount, formatMoney } from "../lib";

/** An amount, red when negative. `symbol` adds "RM". */
export function Money({ value, symbol = true, ...props }: { value: string; symbol?: boolean } & TextProps) {
  const negative = Number(value) < 0;
  return (
    <Text component="span" c={negative ? "red.7" : undefined} style={{ fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" }} {...props}>
      {symbol ? formatMoney(value) : formatAmount(value)}
    </Text>
  );
}
