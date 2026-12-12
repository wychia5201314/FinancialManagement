import {
  ActionIcon,
  Alert,
  Badge,
  Button,
  Card,
  Group,
  Modal,
  NumberInput,
  ScrollArea,
  Select,
  SimpleGrid,
  Stack,
  Table,
  Tabs,
  Text,
  TextInput,
  Textarea,
  Title,
  Tooltip,
} from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";

import { investApi, type InvAction, type InvTxn, type InvTxnInput, type Security, type SecurityInput } from "../api/invest";
import { ledgerApi } from "../api/ledger";
import { CURRENCIES } from "../components/AccountModal";
import { DateField, parseDayFirst } from "../components/DateField";
import { Change, PriceFeedBar } from "../components/MarketBits";
import { Money } from "../components/Money";
import { SpendingBars } from "../components/charts";
import { formatAmount, formatDate, todayMY } from "../lib";

const ACTIONS: { value: InvAction; label: string; help: string }[] = [
  { value: "BUY", label: "Buy", help: "Units bought; cost = units × price + fees" },
  { value: "SELL", label: "Sell", help: "Units sold; the gain or loss against cost goes to Realised Gains" },
  { value: "DIV", label: "Dividend", help: "Cash dividend or distribution received; fees = withholding tax" },
  { value: "REINVEST", label: "Dividend reinvested", help: "Distribution paid as new units (unit trusts)" },
  { value: "BONUS", label: "Bonus issue", help: "Free units; the cost stays the same, so the average cost falls" },
  { value: "SPLIT", label: "Split / consolidation", help: "Ratio of new units per old: 2 for a 1-into-2 split, 0.5 for 2-into-1" },
  { value: "SHARES_IN", label: "Units moved in", help: "Units brought from elsewhere at their original cost" },
  { value: "SHARES_OUT", label: "Units moved out", help: "Units moved out at their cost" },
  { value: "INTEREST", label: "Interest", help: "Interest on cash in the account" },
  { value: "FEE", label: "Fee", help: "A fee charged to the account (e.g. custody)" },
];
const ACTION_LABEL = Object.fromEntries(ACTIONS.map((a) => [a.value, a.label]));
const KINDS = [
  { value: "SHARE", label: "Share" },
  { value: "UNIT_TRUST", label: "Unit trust" },
  { value: "ETF", label: "ETF" },
  { value: "REIT", label: "REIT" },
  { value: "BOND", label: "Bond / sukuk" },
  { value: "OTHER", label: "Other" },
];
const num = { fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" } as const;

export function InvestmentsPage() {
  return (
    <Stack>
      <Title order={2}>Investments</Title>
      <Tabs defaultValue="portfolio" keepMounted={false}>
        <Tabs.List>
          <Tabs.Tab value="portfolio">Portfolio</Tabs.Tab>
          <Tabs.Tab value="transactions">Transactions</Tabs.Tab>
          <Tabs.Tab value="securities">Securities & prices</Tabs.Tab>
          <Tabs.Tab value="income">Dividends & gains</Tabs.Tab>
          <Tabs.Tab value="fx">Exchange rates</Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value="portfolio" pt="md">
          <Portfolio />
        </Tabs.Panel>
        <Tabs.Panel value="transactions" pt="md">
          <Transactions />
        </Tabs.Panel>
        <Tabs.Panel value="securities" pt="md">
          <Securities />
        </Tabs.Panel>
        <Tabs.Panel value="income" pt="md">
          <Income />
        </Tabs.Panel>
        <Tabs.Panel value="fx" pt="md">
          <Rates />
        </Tabs.Panel>
      </Tabs>
    </Stack>
  );
}

// ------------------------------------------------------------------------ portfolio

function Portfolio() {
  const [asOf, setAsOf] = useState(todayMY());
  const q = useQuery({ queryKey: ["holdings", asOf], queryFn: () => investApi.holdings(asOf), placeholderData: (p) => p });
  const h = q.data;
  const bySecurity = useMemo(() => {
    const m = new Map<string, number>();
    h?.accounts.forEach((a) => a.holdings.forEach((x) => m.set(x.symbol, (m.get(x.symbol) ?? 0) + Number(x.value_myr ?? x.value))));
    return [...m.entries()].sort((a, b) => b[1] - a[1]);
  }, [h]);
  const byKind = useMemo(() => {
    const m = new Map<string, number>();
    h?.accounts.forEach((a) => a.holdings.forEach((x) => m.set(x.kind, (m.get(x.kind) ?? 0) + Number(x.value_myr ?? x.value))));
    return [...m.entries()].sort((a, b) => b[1] - a[1]);
  }, [h]);
  const gainPct = h && Number(h.total_cost) ? (Number(h.total_gain) / Number(h.total_cost)) * 100 : null;
  return (
    <Stack style={{ opacity: q.isPlaceholderData ? 0.6 : 1 }}>
      <Group align="flex-end">
        <DateField label="Value as of" value={asOf} onChange={(v) => v && setAsOf(v)} w={160} />
        <Text size="xs" c="dimmed" maw={520}>
          Values use each security's latest price on or before this day (Securities & prices tab), and foreign accounts the latest exchange
          rate. The day's change compares each price with the one before it.
        </Text>
      </Group>
      <PriceFeedBar />
      {h && (
        <SimpleGrid cols={{ base: 1, sm: 2, lg: 5 }}>
          <Tile label="Market value" value={h.total_value} note="Holdings + cash, in RM" />
          <Card withBorder>
            <Text size="sm" c="dimmed">
              Day's change
            </Text>
            <Change value={h.total_day_change} pct={null} fz={22} fw={700} />
            <Text size="xs" c="dimmed">
              {h.total_day_change_pct === null ? "Needs two days of prices" : `${h.total_day_change_pct >= 0 ? "+" : ""}${h.total_day_change_pct.toFixed(2)}% on holdings`}
            </Text>
          </Card>
          <Tile label="Holdings at cost" value={h.total_cost} />
          <Card withBorder>
            <Text size="sm" c="dimmed">
              Unrealised gain
            </Text>
            <Money value={h.total_gain} fz={22} fw={700} />
            <Text size="xs" c="dimmed">
              {gainPct === null ? "" : `${gainPct >= 0 ? "+" : ""}${gainPct.toFixed(1)}% on cost`}
            </Text>
          </Card>
          <Tile label="Cash in investment accounts" value={h.total_cash} />
        </SimpleGrid>
      )}
      {h && bySecurity.length > 0 && (
        <SimpleGrid cols={{ base: 1, md: 2 }}>
          <Card withBorder>
            <Text fw={600} mb="xs">
              Allocation by security (RM)
            </Text>
            <SpendingBars data={bySecurity.slice(0, 12).map(([name, v]) => ({ name, actual: v, budget: 0 }))} />
          </Card>
          <Card withBorder>
            <Text fw={600} mb="xs">
              Allocation by type (RM)
            </Text>
            <SpendingBars data={byKind.map(([k, v]) => ({ name: KINDS.find((x) => x.value === k)?.label ?? k, actual: v, budget: 0 }))} />
          </Card>
        </SimpleGrid>
      )}
      {h?.accounts.map((a) => (
        <Card withBorder p={0} key={a.account_id}>
          <Group justify="space-between" p="sm">
            <div>
              <Group gap={6}>
                <Text fw={600} component={Link} to={`/accounts/${a.account_id}`}>
                  {a.name}
                </Text>
                {a.currency !== "MYR" && <Badge variant="light">{a.currency}</Badge>}
                <Badge variant="outline" color="gray">
                  {a.cost_method === "FIFO" ? "FIFO" : "Average cost"}
                </Badge>
              </Group>
              <Text size="xs" c="dimmed">
                Cash {a.currency} {formatAmount(a.cash)}
                {a.rate && ` · rate ${Number(a.rate)}`}
              </Text>
            </div>
            <div style={{ textAlign: "right" }}>
              <Money value={a.value} currency={a.currency} fw={700} />
              {a.currency !== "MYR" && a.value_myr && (
                <Text size="xs" c="dimmed">
                  ≈ RM {formatAmount(a.value_myr)}
                </Text>
              )}
              {a.holdings.length > 0 && (
                <Text size="xs">
                  Day <Change value={a.day_change} currency={a.currency} size="xs" />
                </Text>
              )}
            </div>
          </Group>
          <ScrollArea>
            <Table verticalSpacing={4} miw={980}>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>Security</Table.Th>
                  <Table.Th ta="right">Units</Table.Th>
                  <Table.Th ta="right">Avg cost</Table.Th>
                  <Table.Th ta="right">Cost</Table.Th>
                  <Table.Th ta="right">Price</Table.Th>
                  <Table.Th ta="right">Day's change</Table.Th>
                  <Table.Th ta="right">Value</Table.Th>
                  <Table.Th ta="right">Gain</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {a.holdings.map((x) => (
                  <Table.Tr key={x.security_id}>
                    <Table.Td>
                      <Text size="sm" fw={500}>
                        {x.symbol}
                      </Text>
                      <Text size="xs" c="dimmed">
                        {x.name}
                      </Text>
                    </Table.Td>
                    <Table.Td ta="right" style={num}>
                      {Number(x.units).toLocaleString("en-MY", { maximumFractionDigits: 4 })}
                    </Table.Td>
                    <Table.Td ta="right" style={num}>
                      {Number(x.avg_cost).toFixed(4)}
                    </Table.Td>
                    <Table.Td ta="right" style={num}>
                      {formatAmount(x.cost)}
                    </Table.Td>
                    <Table.Td ta="right" style={num}>
                      {x.price === null ? (
                        <Text size="xs" c="dimmed">
                          no price
                        </Text>
                      ) : (
                        <>
                          {Number(x.price).toFixed(x.kind === "UNIT_TRUST" ? 4 : 3)}
                          <Text size="xs" c="dimmed">
                            {formatDate(x.price_date!)}
                          </Text>
                        </>
                      )}
                    </Table.Td>
                    <Table.Td ta="right">
                      <Change value={x.day_change} symbol={false} size="sm" />
                      {x.day_change_pct !== null && (
                        <Text size="xs" c="dimmed" style={num}>
                          {x.day_change_pct >= 0 ? "+" : ""}
                          {x.day_change_pct.toFixed(2)}% from {Number(x.prev_price).toFixed(x.kind === "UNIT_TRUST" ? 4 : 3)}
                        </Text>
                      )}
                    </Table.Td>
                    <Table.Td ta="right" style={num} fw={600}>
                      {formatAmount(x.value)}
                    </Table.Td>
                    <Table.Td ta="right">
                      <Money value={x.gain} symbol={false} size="sm" />
                      {x.gain_pct !== null && (
                        <Text size="xs" c="dimmed" style={num}>
                          {x.gain_pct >= 0 ? "+" : ""}
                          {x.gain_pct.toFixed(1)}%
                        </Text>
                      )}
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </ScrollArea>
          {a.holdings.length === 0 && (
            <Text c="dimmed" ta="center" py="sm">
              Nothing held on this day.
            </Text>
          )}
        </Card>
      ))}
      {h && h.accounts.length === 0 && (
        <Alert color="gray">
          No investment accounts yet. Add one on the Accounts page (kind: Investment / brokerage), or import your Quicken investment history.
        </Alert>
      )}
    </Stack>
  );
}

function Tile({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <Card withBorder>
      <Text size="sm" c="dimmed">
        {label}
      </Text>
      <Money value={value} fz={22} fw={700} />
      {note && (
        <Text size="xs" c="dimmed">
          {note}
        </Text>
      )}
    </Card>
  );
}

// ------------------------------------------------------------------------ transactions

const blank = (accountId: number): InvTxnInput => ({
  account_id: accountId,
  action: "BUY",
  trade_date: todayMY(),
  security_id: null,
  quantity: null,
  price: null,
  fees: "0",
  amount: null,
  ratio: null,
  category_id: null,
  memo: null,
});

function Transactions() {
  const qc = useQueryClient();
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: ledgerApi.accounts });
  const securities = useQuery({ queryKey: ["securities"], queryFn: investApi.securities });
  const invAccounts = (accounts.data ?? []).filter((a) => a.type === "ASSET" && (a.subtype === "INVESTMENT" || a.subtype === "PRS") && !a.is_closed);
  const [accountId, setAccountId] = useState<number | null>(null);
  useEffect(() => {
    if (accountId === null && invAccounts.length) setAccountId(invAccounts[0].id);
  }, [accountId, invAccounts]);
  const txns = useQuery({ queryKey: ["inv-txns", accountId], queryFn: () => investApi.transactions(accountId!), enabled: !!accountId });
  const [form, setForm] = useState<InvTxnInput | null>(null);
  const [editing, setEditing] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const account = invAccounts.find((a) => a.id === accountId);
  const secs = (securities.data ?? []).filter((s) => !account || s.currency === account.currency);
  const secById = new Map((securities.data ?? []).map((s) => [s.id, s]));
  const save = useMutation({
    mutationFn: (body: InvTxnInput) => (editing ? investApi.updateTxn(editing, body) : investApi.createTxn(body)),
    onSuccess: async () => {
      setForm(null);
      setEditing(null);
      setError(null);
      await qc.invalidateQueries();
    },
    onError: (e: Error) => setError(e.message),
  });
  const del = useMutation({
    mutationFn: investApi.deleteTxn,
    onSuccess: () => qc.invalidateQueries(),
    onError: (e: Error) => setError(e.message),
  });
  const edit = (t: InvTxn) => {
    setEditing(t.id);
    setForm({
      account_id: t.account_id,
      action: t.action,
      trade_date: t.trade_date,
      security_id: t.security_id,
      quantity: t.quantity,
      price: t.price,
      fees: t.fees,
      amount: t.action === "BUY" || t.action === "SELL" || t.action === "REINVEST" ? null : t.amount,
      ratio: t.ratio,
      category_id: t.category_id,
      memo: t.memo,
    });
  };
  if (!invAccounts.length)
    return (
      <Alert color="gray">
        Add an investment account first (Accounts › Add account › Investment / brokerage, or PRS), then record its buys, sells and
        dividends here.
      </Alert>
    );
  const f = form;
  const has = (k: string) => {
    const a = f?.action;
    if (k === "security") return a !== "INTEREST" && a !== "FEE";
    if (k === "quantity") return ["BUY", "SELL", "REINVEST", "BONUS", "SHARES_IN", "SHARES_OUT"].includes(a!);
    if (k === "price") return ["BUY", "SELL", "REINVEST"].includes(a!);
    if (k === "fees") return ["BUY", "SELL", "DIV"].includes(a!);
    if (k === "amount") return ["DIV", "INTEREST", "FEE", "SHARES_IN"].includes(a!);
    if (k === "ratio") return a === "SPLIT";
    return false;
  };
  return (
    <Stack>
      <Group align="flex-end">
        <Select
          label="Account"
          data={invAccounts.map((a) => ({ value: String(a.id), label: a.currency === "MYR" ? a.name : `${a.name} (${a.currency})` }))}
          value={accountId ? String(accountId) : null}
          onChange={(v) => v && setAccountId(Number(v))}
          allowDeselect={false}
          w={260}
        />
        {!form && (
          <Button onClick={() => accountId && setForm(blank(accountId))} disabled={!accountId}>
            + New investment transaction
          </Button>
        )}
      </Group>
      {error && (
        <Alert color="red" withCloseButton onClose={() => setError(null)}>
          {error}
        </Alert>
      )}
      {f && (
        <Card withBorder bg={editing ? "yellow.0" : undefined}>
          <form
            aria-label="Investment transaction"
            onSubmit={(e) => {
              e.preventDefault();
              save.mutate({ ...f, account_id: accountId! });
            }}
          >
            <Stack gap="xs">
              <Group align="flex-end" wrap="wrap">
                <Select
                  label="Action"
                  data={ACTIONS.map((a) => ({ value: a.value, label: a.label }))}
                  value={f.action}
                  onChange={(v) => v && setForm({ ...f, action: v as InvAction })}
                  allowDeselect={false}
                  w={190}
                />
                <DateField label="Date" value={f.trade_date} onChange={(v) => setForm({ ...f, trade_date: v })} w={150} />
                {has("security") && (
                  <Select
                    label="Security"
                    data={secs.map((s) => ({ value: String(s.id), label: `${s.symbol} · ${s.name}` }))}
                    value={f.security_id ? String(f.security_id) : null}
                    onChange={(v) => setForm({ ...f, security_id: v ? Number(v) : null })}
                    searchable
                    w={260}
                    nothingFoundMessage="Add it under Securities & prices"
                  />
                )}
                {has("quantity") && <Field label="Units" value={f.quantity} onChange={(v) => setForm({ ...f, quantity: v })} />}
                {has("price") && <Field label={`Price (${account?.currency})`} value={f.price} onChange={(v) => setForm({ ...f, price: v })} />}
                {has("fees") && (
                  <Field label={f.action === "DIV" ? "Withholding tax" : "Fees (brokerage, stamp)"} value={f.fees} onChange={(v) => setForm({ ...f, fees: v ?? "0" })} />
                )}
                {has("amount") && (
                  <Field label={f.action === "SHARES_IN" ? "Their cost" : `Amount (${account?.currency})`} value={f.amount} onChange={(v) => setForm({ ...f, amount: v })} />
                )}
                {has("ratio") && <Field label="New units per old" value={f.ratio} onChange={(v) => setForm({ ...f, ratio: v })} />}
                <TextInput label="Memo" value={f.memo ?? ""} onChange={(e) => setForm({ ...f, memo: e.currentTarget.value || null })} w={200} />
              </Group>
              <Text size="xs" c="dimmed">
                {ACTIONS.find((a) => a.value === f.action)?.help}
                {f.action === "BUY" && f.quantity && f.price && ` = ${account?.currency} ${formatAmount(Number(f.quantity) * Number(f.price) + Number(f.fees || 0))}`}
                {f.action === "SELL" && f.quantity && f.price && ` · proceeds ${account?.currency} ${formatAmount(Number(f.quantity) * Number(f.price) - Number(f.fees || 0))}`}
              </Text>
              <Group justify="flex-end">
                <Button
                  variant="default"
                  onClick={() => {
                    setForm(null);
                    setEditing(null);
                  }}
                >
                  Cancel
                </Button>
                <Button type="submit" loading={save.isPending}>
                  {editing ? "Save changes" : "Record"}
                </Button>
              </Group>
            </Stack>
          </form>
        </Card>
      )}
      <Card withBorder p={0}>
        <ScrollArea>
          <Table verticalSpacing={4} miw={820} highlightOnHover>
            <Table.Thead>
              <Table.Tr>
                <Table.Th w={110}>Date</Table.Th>
                <Table.Th>Action</Table.Th>
                <Table.Th>Security</Table.Th>
                <Table.Th ta="right">Units</Table.Th>
                <Table.Th ta="right">Price</Table.Th>
                <Table.Th ta="right">Amount</Table.Th>
                <Table.Th ta="right">Fees</Table.Th>
                <Table.Th>Memo</Table.Th>
                <Table.Th w={70} />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {(txns.data ?? []).map((t) => (
                <Table.Tr key={t.id}>
                  <Table.Td style={num}>{formatDate(t.trade_date)}</Table.Td>
                  <Table.Td>{ACTION_LABEL[t.action]}</Table.Td>
                  <Table.Td>{t.security_id ? secById.get(t.security_id)?.symbol : ""}</Table.Td>
                  <Table.Td ta="right" style={num}>
                    {t.quantity ? Number(t.quantity).toLocaleString("en-MY", { maximumFractionDigits: 4 }) : t.ratio ? `× ${Number(t.ratio)}` : ""}
                  </Table.Td>
                  <Table.Td ta="right" style={num}>
                    {t.price ? Number(t.price) : ""}
                  </Table.Td>
                  <Table.Td ta="right" style={num}>
                    {t.amount ? formatAmount(t.amount) : ""}
                  </Table.Td>
                  <Table.Td ta="right" style={num}>
                    {Number(t.fees) ? formatAmount(t.fees) : ""}
                  </Table.Td>
                  <Table.Td>
                    <Text size="xs" c="dimmed">
                      {t.memo}
                    </Text>
                  </Table.Td>
                  <Table.Td>
                    <Group gap={2} wrap="nowrap">
                      <ActionIcon variant="subtle" color="gray" aria-label={`Edit ${ACTION_LABEL[t.action]} on ${t.trade_date}`} onClick={() => edit(t)}>
                        ✎
                      </ActionIcon>
                      <ActionIcon
                        variant="subtle"
                        color="red"
                        aria-label={`Delete ${ACTION_LABEL[t.action]} on ${t.trade_date}`}
                        onClick={() => window.confirm("Delete this investment transaction?") && del.mutate(t.id)}
                      >
                        ✕
                      </ActionIcon>
                    </Group>
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </ScrollArea>
        {txns.isSuccess && txns.data.length === 0 && (
          <Text c="dimmed" ta="center" py="md">
            No investment transactions in this account yet.
          </Text>
        )}
      </Card>
    </Stack>
  );
}

function Field({ label, value, onChange }: { label: string; value: string | null; onChange: (v: string | null) => void }) {
  return (
    <TextInput
      label={label}
      inputMode="decimal"
      value={value ?? ""}
      onChange={(e) => onChange(e.currentTarget.value.replace(/,/g, "") || null)}
      w={140}
      styles={{ input: { textAlign: "right" } }}
    />
  );
}

// ------------------------------------------------------------------------ securities & prices

function Securities() {
  const qc = useQueryClient();
  const securities = useQuery({ queryKey: ["securities"], queryFn: investApi.securities });
  const [editing, setEditing] = useState<Security | "new" | null>(null);
  const [paste, setPaste] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const bySymbol = new Map((securities.data ?? []).map((s) => [s.symbol.toUpperCase(), s]));
  const savePrices = useMutation({
    mutationFn: investApi.setPrices,
    onSuccess: async (r) => {
      setPaste("");
      setMsg({ ok: true, text: `Saved ${r.saved} price${r.saved === 1 ? "" : "s"}.` });
      await qc.invalidateQueries();
    },
    onError: (e: Error) => setMsg({ ok: false, text: e.message }),
  });
  const suggestions = (securities.data ?? []).filter((s) => s.suggested_quote_symbol).length;
  const useSugg = useMutation({
    mutationFn: investApi.useSuggestions,
    onSuccess: async (r) => {
      setMsg({ ok: true, text: `Automatic prices set up for ${r.symbols.join(", ")}. Press Update now to fetch them.` });
      await qc.invalidateQueries();
    },
    onError: (e: Error) => setMsg({ ok: false, text: e.message }),
  });
  const parsePaste = () => {
    const items: { security_id: number; date: string; price: string }[] = [];
    for (const [i, raw] of paste.split("\n").entries()) {
      const line = raw.trim();
      if (!line) continue;
      const [sym, price, when] = line.split(/[,\t;]/).map((x) => x.trim());
      const sec = bySymbol.get((sym ?? "").toUpperCase());
      if (!sec) return `Line ${i + 1}: no security ${sym}.`;
      if (!price || isNaN(Number(price))) return `Line ${i + 1}: ${price} is not a price.`;
      const d = when ? parseDayFirst(when) : todayMY();
      if (!d) return `Line ${i + 1}: ${when} is not a date (DD/MM/YYYY).`;
      items.push({ security_id: sec.id, date: d, price });
    }
    return items.length ? items : "Paste one price per line.";
  };
  return (
    <Stack>
      <Group justify="space-between">
        <Text size="sm" c="dimmed" maw={680}>
          Shares, unit trusts, ETFs and bonds you hold. Bursa shares trade in lots of 100. A security with a <b>quote symbol</b> gets its
          price automatically every day (Bursa: stock code + .KL, e.g. 1155.KL for Maybank; US: the ticker, e.g. AAPL; Singapore: D05.SI).
          Unit trusts have no market feed: enter or paste their prices from your fund house's website.
        </Text>
        <Group gap="xs">
          {suggestions > 0 && (
            <Button variant="light" loading={useSugg.isPending} onClick={() => useSugg.mutate()}>
              Use {suggestions} suggested quote symbol{suggestions === 1 ? "" : "s"}
            </Button>
          )}
          <Button onClick={() => setEditing("new")}>Add security</Button>
        </Group>
      </Group>
      <PriceFeedBar />
      <Card withBorder p={0}>
        <Table verticalSpacing={4} highlightOnHover>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Symbol</Table.Th>
              <Table.Th>Name</Table.Th>
              <Table.Th>Type</Table.Th>
              <Table.Th>Currency</Table.Th>
              <Table.Th>Automatic prices</Table.Th>
              <Table.Th ta="right">Latest price</Table.Th>
              <Table.Th w={40} />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {(securities.data ?? []).map((s) => (
              <Table.Tr key={s.id}>
                <Table.Td fw={600}>{s.symbol}</Table.Td>
                <Table.Td>{s.name}</Table.Td>
                <Table.Td>{KINDS.find((k) => k.value === s.kind)?.label}</Table.Td>
                <Table.Td>{s.currency}</Table.Td>
                <Table.Td>
                  {s.quote_symbol ? (
                    <Badge variant="light" color="teal">
                      {s.quote_symbol}
                    </Badge>
                  ) : s.suggested_quote_symbol ? (
                    <Text size="xs" c="dimmed">
                      off · suggested {s.suggested_quote_symbol}
                    </Text>
                  ) : (
                    <Text size="xs" c="dimmed">
                      by hand
                    </Text>
                  )}
                </Table.Td>
                <Table.Td ta="right" style={num}>
                  {s.price ? (
                    <>
                      {Number(s.price)}{" "}
                      <Text span size="xs" c="dimmed">
                        {formatDate(s.price_date!)}
                      </Text>
                    </>
                  ) : (
                    <Text span size="xs" c="dimmed">
                      none yet
                    </Text>
                  )}
                </Table.Td>
                <Table.Td>
                  <ActionIcon variant="subtle" color="gray" aria-label={`Edit ${s.symbol}`} onClick={() => setEditing(s)}>
                    ✎
                  </ActionIcon>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Card>
      <Card withBorder>
        <Text fw={600}>Paste prices</Text>
        <Text size="xs" c="dimmed" mb="xs">
          One per line: symbol, price, and optionally the date (DD/MM/YYYY; today if left out). E.g. "MAYBANK, 10.12, 28/11/2026".
        </Text>
        {msg && (
          <Alert color={msg.ok ? "green" : "red"} py={4} mb="xs">
            {msg.text}
          </Alert>
        )}
        <Textarea value={paste} onChange={(e) => setPaste(e.currentTarget.value)} autosize minRows={3} aria-label="Prices to paste" />
        <Group justify="flex-end" mt="xs">
          <Button
            size="xs"
            loading={savePrices.isPending}
            onClick={() => {
              const r = parsePaste();
              if (typeof r === "string") setMsg({ ok: false, text: r });
              else savePrices.mutate(r);
            }}
          >
            Save prices
          </Button>
        </Group>
      </Card>
      <SecurityModal security={editing} onClose={() => setEditing(null)} />
    </Stack>
  );
}

function quoteHint(f: SecurityInput): string {
  if (f.kind === "UNIT_TRUST") return "unit trusts have no market feed";
  const sym = f.symbol.trim();
  if (f.currency === "MYR") return /^\d{4}[A-Z]{0,2}$/.test(sym) ? `${sym}.KL` : "e.g. 1155.KL";
  if (f.currency === "USD") return sym || "e.g. AAPL";
  if (f.currency === "SGD") return sym ? `${sym}.SI` : "e.g. D05.SI";
  return "";
}

function SecurityModal({ security, onClose }: { security: Security | "new" | null; onClose: () => void }) {
  const qc = useQueryClient();
  const existing = security && security !== "new" ? security : null;
  const [f, setF] = useState<SecurityInput>({ symbol: "", name: "", kind: "SHARE", currency: "MYR", exchange: "BURSA", lot_size: 100, note: null, quote_symbol: null });
  const [priceDate, setPriceDate] = useState(todayMY());
  const [price, setPrice] = useState("");
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (security === null) return;
    setError(null);
    setPrice("");
    setPriceDate(todayMY());
    setF(
      existing
        ? {
            symbol: existing.symbol,
            name: existing.name,
            kind: existing.kind,
            currency: existing.currency,
            exchange: existing.exchange,
            lot_size: existing.lot_size,
            note: existing.note,
            quote_symbol: existing.quote_symbol,
          }
        : { symbol: "", name: "", kind: "SHARE", currency: "MYR", exchange: "BURSA", lot_size: 100, note: null, quote_symbol: null },
    );
  }, [security, existing]);
  const history = useQuery({ queryKey: ["prices", existing?.id], queryFn: () => investApi.prices(existing!.id), enabled: !!existing });
  const save = useMutation({
    mutationFn: async () => {
      const s = existing ? await investApi.updateSecurity(existing.id, f) : await investApi.createSecurity(f);
      if (price.trim()) await investApi.setPrices([{ security_id: s.id, date: priceDate, price: price.trim() }]);
    },
    onSuccess: async () => {
      await qc.invalidateQueries();
      onClose();
    },
    onError: (e: Error) => setError(e.message),
  });
  const del = useMutation({
    mutationFn: () => investApi.deleteSecurity(existing!.id),
    onSuccess: async () => {
      await qc.invalidateQueries();
      onClose();
    },
    onError: (e: Error) => setError(e.message),
  });
  return (
    <Modal opened={security !== null} onClose={onClose} title={existing ? `Edit ${existing.symbol}` : "Add security"} size="lg">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <Stack>
          {error && <Alert color="red">{error}</Alert>}
          <Group grow>
            <TextInput label="Symbol" required value={f.symbol} onChange={(e) => setF({ ...f, symbol: e.currentTarget.value.toUpperCase() })} placeholder="e.g. MAYBANK or 1155" />
            <Select label="Type" data={KINDS} value={f.kind} onChange={(v) => v && setF({ ...f, kind: v as Security["kind"], lot_size: v === "SHARE" ? 100 : 1 })} allowDeselect={false} />
          </Group>
          <TextInput label="Name" required value={f.name} onChange={(e) => setF({ ...f, name: e.currentTarget.value })} />
          <Group grow>
            <Select label="Currency" data={CURRENCIES} value={f.currency} onChange={(v) => v && setF({ ...f, currency: v })} searchable allowDeselect={false} />
            <TextInput label="Exchange" value={f.exchange ?? ""} onChange={(e) => setF({ ...f, exchange: e.currentTarget.value || null })} placeholder="BURSA, NASDAQ, SGX…" />
            <NumberInput label="Lot size" min={1} value={f.lot_size} onChange={(v) => setF({ ...f, lot_size: Number(v) || 1 })} />
          </Group>
          <TextInput
            label="Quote symbol, for automatic daily prices"
            value={f.quote_symbol ?? ""}
            onChange={(e) => setF({ ...f, quote_symbol: e.currentTarget.value.toUpperCase().trim() || null })}
            placeholder={quoteHint(f)}
            description="Leave empty to enter prices by hand. Bursa: stock code + .KL (1155.KL). US: ticker (AAPL). Singapore: code + .SI (D05.SI). Hong Kong: .HK. London: .L."
          />
          <Group grow align="flex-end">
            <DateField label="Price on" value={priceDate} onChange={setPriceDate} />
            <TextInput label="Price" inputMode="decimal" value={price} onChange={(e) => setPrice(e.currentTarget.value)} placeholder="optional" />
          </Group>
          {existing && (history.data ?? []).length > 0 && (
            <ScrollArea h={140}>
              <Table fz="xs" verticalSpacing={1}>
                <Table.Tbody>
                  {history.data!.slice(0, 60).map((p) => (
                    <Table.Tr key={p.date}>
                      <Table.Td>{formatDate(p.date)}</Table.Td>
                      <Table.Td ta="right">{Number(p.price)}</Table.Td>
                    </Table.Tr>
                  ))}
                </Table.Tbody>
              </Table>
            </ScrollArea>
          )}
          <Group justify="space-between">
            {existing ? (
              <Button variant="subtle" color="red" onClick={() => window.confirm(`Delete ${existing.symbol}?`) && del.mutate()}>
                Delete
              </Button>
            ) : (
              <span />
            )}
            <Group>
              <Button variant="default" onClick={onClose}>
                Cancel
              </Button>
              <Button type="submit" loading={save.isPending}>
                Save
              </Button>
            </Group>
          </Group>
        </Stack>
      </form>
    </Modal>
  );
}

// ------------------------------------------------------------------------ income

function Income() {
  const thisYear = Number(todayMY().slice(0, 4));
  const [year, setYear] = useState(thisYear);
  const q = useQuery({ queryKey: ["inv-income", year], queryFn: () => investApi.income(year) });
  const rows = q.data?.rows ?? [];
  const total = (k: "dividends" | "withholding" | "realised") => rows.filter((r) => r.currency === "MYR").reduce((s, r) => s + Number(r[k]), 0);
  return (
    <Stack>
      <Group>
        <Select
          label="Year"
          data={Array.from({ length: 12 }, (_, i) => String(thisYear - i))}
          value={String(year)}
          onChange={(v) => v && setYear(Number(v))}
          w={110}
          allowDeselect={false}
        />
        <Text size="xs" c="dimmed" maw={600} mt="lg">
          Dividends from Malaysian companies are single-tier and tax-free in your hands, and Malaysia has no capital gains tax on listed shares
          held as an investment. Foreign dividends may have had tax withheld.
        </Text>
      </Group>
      <Card withBorder p={0}>
        <Table verticalSpacing={4}>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Account</Table.Th>
              <Table.Th>Security</Table.Th>
              <Table.Th ta="right">Dividends & distributions</Table.Th>
              <Table.Th ta="right">Tax withheld</Table.Th>
              <Table.Th ta="right">Sale proceeds</Table.Th>
              <Table.Th ta="right">Realised gain</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {rows.map((r) => (
              <Table.Tr key={`${r.account}-${r.symbol}`}>
                <Table.Td>{r.account}</Table.Td>
                <Table.Td>
                  {r.symbol} {r.currency !== "MYR" && <Badge size="xs">{r.currency}</Badge>}
                </Table.Td>
                <Table.Td ta="right" style={num}>
                  {Number(r.dividends) ? formatAmount(r.dividends) : "–"}
                </Table.Td>
                <Table.Td ta="right" style={num}>
                  {Number(r.withholding) ? formatAmount(r.withholding) : "–"}
                </Table.Td>
                <Table.Td ta="right" style={num}>
                  {Number(r.proceeds) ? formatAmount(r.proceeds) : "–"}
                </Table.Td>
                <Table.Td ta="right">{Number(r.realised) ? <Money value={r.realised} symbol={false} size="sm" /> : "–"}</Table.Td>
              </Table.Tr>
            ))}
            {rows.length > 0 && (
              <Table.Tr style={{ borderTop: "2px solid var(--mantine-color-gray-4)" }}>
                <Table.Td fw={700} colSpan={2}>
                  Total (ringgit accounts)
                </Table.Td>
                <Table.Td ta="right" fw={700} style={num}>
                  {formatAmount(total("dividends"))}
                </Table.Td>
                <Table.Td ta="right" style={num}>
                  {formatAmount(total("withholding"))}
                </Table.Td>
                <Table.Td />
                <Table.Td ta="right" fw={700}>
                  <Money value={String(total("realised"))} symbol={false} size="sm" fw={700} />
                </Table.Td>
              </Table.Tr>
            )}
          </Table.Tbody>
        </Table>
        {q.isSuccess && rows.length === 0 && (
          <Text c="dimmed" ta="center" py="md">
            No dividends or sales in {year}.
          </Text>
        )}
      </Card>
    </Stack>
  );
}

// ------------------------------------------------------------------------ exchange rates

function Rates() {
  const qc = useQueryClient();
  const rates = useQuery({ queryKey: ["fx-rates"], queryFn: () => investApi.rates() });
  const [currency, setCurrency] = useState<string | null>("USD");
  const [when, setWhen] = useState(todayMY());
  const [rate, setRate] = useState("");
  const [paste, setPaste] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const save = useMutation({
    mutationFn: investApi.setRates,
    onSuccess: async (r) => {
      setRate("");
      setPaste("");
      setMsg({ ok: true, text: `Saved ${r.saved} rate${r.saved === 1 ? "" : "s"}.` });
      await qc.invalidateQueries();
    },
    onError: (e: Error) => setMsg({ ok: false, text: e.message }),
  });
  const del = useMutation({ mutationFn: investApi.deleteRate, onSuccess: () => qc.invalidateQueries() });
  const latest = useMemo(() => {
    const m = new Map<string, { date: string; rate: string }>();
    (rates.data ?? []).forEach((r) => {
      if (!m.has(r.currency)) m.set(r.currency, r);
    });
    return [...m.entries()];
  }, [rates.data]);
  const fromPaste = () => {
    const items: { currency: string; date: string; rate: string }[] = [];
    for (const [i, raw] of paste.split("\n").entries()) {
      const line = raw.trim();
      if (!line) continue;
      const [cur, r, d] = line.split(/[,\t;]/).map((x) => x.trim());
      if (!CURRENCIES.includes((cur ?? "").toUpperCase()) || cur.toUpperCase() === "MYR") return `Line ${i + 1}: ${cur} is not a currency code.`;
      if (!r || !(Number(r) > 0)) return `Line ${i + 1}: ${r} is not a rate.`;
      const day = d ? parseDayFirst(d) : todayMY();
      if (!day) return `Line ${i + 1}: ${d} is not a date (DD/MM/YYYY).`;
      items.push({ currency: cur.toUpperCase(), date: day, rate: r });
    }
    return items.length ? items : "Paste one rate per line.";
  };
  return (
    <Stack>
      <Text size="sm" c="dimmed" maw={700}>
        Ringgit per one unit of each currency (e.g. USD 4.4215), as published by Bank Negara Malaysia or your bank. Foreign-currency accounts
        and investments are valued at the latest rate on or before each day, and new foreign transactions pick up the rate for their date.
      </Text>
      {latest.length > 0 && (
        <SimpleGrid cols={{ base: 2, sm: 4, lg: 6 }}>
          {latest.map(([cur, r]) => (
            <Card withBorder key={cur} padding="xs">
              <Text size="xs" c="dimmed">
                {cur}
              </Text>
              <Text fw={700} style={num}>
                {Number(r.rate)}
              </Text>
              <Text size="xs" c="dimmed">
                {formatDate(r.date)}
              </Text>
            </Card>
          ))}
        </SimpleGrid>
      )}
      {msg && (
        <Alert color={msg.ok ? "green" : "red"} py={4}>
          {msg.text}
        </Alert>
      )}
      <SimpleGrid cols={{ base: 1, md: 2 }}>
        <Card withBorder>
          <Text fw={600} mb="xs">
            Add a rate
          </Text>
          <Group align="flex-end" wrap="wrap">
            <Select label="Currency" data={CURRENCIES.filter((c) => c !== "MYR")} value={currency} onChange={setCurrency} w={100} searchable allowDeselect={false} />
            <DateField label="Date" value={when} onChange={setWhen} w={150} />
            <TextInput label="RM per unit" inputMode="decimal" value={rate} onChange={(e) => setRate(e.currentTarget.value)} w={120} />
            <Button disabled={!currency || !(Number(rate) > 0)} loading={save.isPending} onClick={() => save.mutate([{ currency: currency!, date: when, rate }])}>
              Save
            </Button>
          </Group>
        </Card>
        <Card withBorder>
          <Text fw={600}>Paste rates</Text>
          <Text size="xs" c="dimmed" mb="xs">
            One per line: currency, rate, optional date. E.g. "USD, 4.4215, 01/12/2026".
          </Text>
          <Textarea value={paste} onChange={(e) => setPaste(e.currentTarget.value)} autosize minRows={2} aria-label="Rates to paste" />
          <Group justify="flex-end" mt="xs">
            <Button
              size="xs"
              onClick={() => {
                const r = fromPaste();
                if (typeof r === "string") setMsg({ ok: false, text: r });
                else save.mutate(r);
              }}
            >
              Save rates
            </Button>
          </Group>
        </Card>
      </SimpleGrid>
      <Card withBorder p={0}>
        <ScrollArea h={320}>
          <Table verticalSpacing={2} stickyHeader>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Currency</Table.Th>
                <Table.Th>Date</Table.Th>
                <Table.Th ta="right">RM per unit</Table.Th>
                <Table.Th w={40} />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {(rates.data ?? []).map((r) => (
                <Table.Tr key={r.id}>
                  <Table.Td>{r.currency}</Table.Td>
                  <Table.Td>{formatDate(r.date)}</Table.Td>
                  <Table.Td ta="right" style={num}>
                    {Number(r.rate)}
                  </Table.Td>
                  <Table.Td>
                    <Tooltip label="Delete">
                      <ActionIcon size="sm" variant="subtle" color="red" aria-label={`Delete ${r.currency} rate on ${r.date}`} onClick={() => del.mutate(r.id)}>
                        ✕
                      </ActionIcon>
                    </Tooltip>
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </ScrollArea>
        {rates.isSuccess && rates.data.length === 0 && (
          <Text c="dimmed" ta="center" py="md">
            No rates yet. Add one before opening a foreign-currency account.
          </Text>
        )}
      </Card>
    </Stack>
  );
}

