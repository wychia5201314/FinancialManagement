import { Alert, Anchor, Button, Card, Group, Stack, Text, type TextProps } from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import { investApi, type Holdings, type PriceRun } from "../api/invest";
import { formatAmount, formatMoney, todayMY } from "../lib";

export function formatWhen(iso: string): string {
  return new Date(iso).toLocaleString("en-MY", {
    timeZone: "Asia/Kuala_Lumpur",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

/** A day's move: arrow, sign and colour, so it reads without colour too. */
export function Change({
  value,
  pct,
  currency = "MYR",
  symbol = true,
  ...props
}: { value: string | null; pct?: number | null; currency?: string; symbol?: boolean } & TextProps) {
  if (value === null) {
    return (
      <Text component="span" c="dimmed" {...props}>
        –
      </Text>
    );
  }
  const n = Number(value);
  const arrow = n > 0 ? "▲" : n < 0 ? "▼" : "•";
  const sign = n > 0 ? "+" : n < 0 ? "−" : "";
  const abs = Math.abs(n).toFixed(2);
  const amount = symbol ? (currency === "MYR" ? formatMoney(abs) : `${currency} ${formatAmount(abs)}`) : formatAmount(abs);
  return (
    <Text
      component="span"
      c={n > 0 ? "teal.8" : n < 0 ? "red.7" : "dimmed"}
      style={{ fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" }}
      {...props}
    >
      {arrow} {sign}
      {amount}
      {pct !== undefined && pct !== null && ` (${pct > 0 ? "+" : ""}${pct.toFixed(2)}%)`}
    </Text>
  );
}

function runSummary(r: PriceRun): string {
  if (r.result === "busy") return r.message ?? "An update is already running.";
  if (r.result === "nothing") return "nothing set up for automatic prices yet";
  const parts = [`${r.updated.length} updated`];
  if (r.failed.length) parts.push(`${r.failed.length} failed`);
  return parts.join(", ");
}

/** When prices were last fetched, when they will be next, and an Update now button. */
export function PriceFeedBar() {
  const qc = useQueryClient();
  const status = useQuery({ queryKey: ["price-status"], queryFn: investApi.priceStatus });
  const [result, setResult] = useState<PriceRun | null>(null);
  const update = useMutation({
    mutationFn: investApi.updatePrices,
    onSuccess: async (r) => {
      setResult(r);
      await qc.invalidateQueries();
    },
  });
  const s = status.data;
  if (!s) return null;
  const last = result ?? s.last;
  return (
    <Stack gap={6}>
      <Group justify="space-between" wrap="nowrap" align="flex-start">
        <Text size="xs" c="dimmed">
          {s.automatic === 0 ? (
            <>
              No security is set up for automatic prices yet: give each one a quote symbol under <b>Securities & prices</b>.
            </>
          ) : (
            <>
              {s.automatic} {s.automatic === 1 ? "security gets its" : "securities get their"} closing price automatically
              {s.schedule.length > 0 ? `, at ${s.schedule.join(" and ")} each day` : " when you press Update now (no schedule is set on the server)"}
              {last && last.time && ` · last update ${formatWhen(last.time)}: ${runSummary(last)}`}
              {s.next_run && ` · next ${formatWhen(s.next_run)}`}
            </>
          )}
        </Text>
        <Button size="compact-xs" variant="light" loading={update.isPending} onClick={() => update.mutate()} disabled={s.automatic === 0 && !s.last}>
          Update now
        </Button>
      </Group>
      {update.isError && (
        <Alert color="red" py={4}>
          {(update.error as Error).message}
        </Alert>
      )}
      {last && last.failed.length > 0 && (
        <Alert color="orange" py={4} title="Some prices could not be fetched">
          <Stack gap={0}>
            {last.failed.map((f) => (
              <Text size="xs" key={f.symbol}>
                <b>{f.symbol}</b> ({f.quote_symbol}): {f.error}
              </Text>
            ))}
          </Stack>
          <Text size="xs" mt={4}>
            Check the quote symbol under Securities & prices, or enter the price by hand.
          </Text>
        </Alert>
      )}
    </Stack>
  );
}

/** Dashboard card: today's movement across all holdings. */
export function MarketToday() {
  const q = useQuery({ queryKey: ["holdings", todayMY()], queryFn: () => investApi.holdings(todayMY()) });
  const h: Holdings | undefined = q.data;
  if (!h || h.accounts.every((a) => a.holdings.length === 0)) return null;
  const rows = h.accounts.flatMap((a) => a.holdings.filter((x) => x.day_change_pct !== null).map((x) => ({ ...x, currency: a.currency })));
  rows.sort((a, b) => Math.abs(b.day_change_pct!) - Math.abs(a.day_change_pct!));
  const latest = rows.map((r) => r.price_date!).sort().at(-1);
  return (
    <Card withBorder>
      <Group justify="space-between">
        <Text size="sm" c="dimmed">
          Investments, latest day{latest ? ` (${new Date(latest).toLocaleDateString("en-MY", { day: "numeric", month: "short" })})` : ""}
        </Text>
        <Anchor component={Link} to="/investments" size="xs">
          Open portfolio
        </Anchor>
      </Group>
      <Group gap="md" align="baseline">
        <Change value={h.total_day_change} pct={h.total_day_change_pct} fz={22} fw={700} />
        <Text size="sm" c="dimmed">
          on {formatMoney(h.total_holdings)} held
        </Text>
      </Group>
      <Stack gap={2} mt={8}>
        {rows.slice(0, 5).map((r) => (
          <Group key={`${r.symbol}-${r.currency}`} justify="space-between" wrap="nowrap">
            <Text size="xs" truncate>
              {r.symbol} <Text span c="dimmed" size="xs">{r.name}</Text>
            </Text>
            <Change value={r.day_change} pct={r.day_change_pct} currency={r.currency} size="xs" />
          </Group>
        ))}
      </Stack>
    </Card>
  );
}
