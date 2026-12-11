import { Alert, Anchor, Badge, Button, Card, Center, Group, Loader, NavLink, ScrollArea, SegmentedControl, Select, SimpleGrid, Stack, Table, Text, Title } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { useMemo, useState, type ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { csvUrl, reportsApi } from "../api/reports";
import { kindOf } from "../accountKinds";
import { DateField } from "../components/DateField";
import { Money } from "../components/Money";
import { NetWorthChart, SpendingBars, VIZ } from "../components/charts";
import { formatAmount, formatDate, formatMoney, monthLabel, shiftMonth, todayMY } from "../lib";
import { DataCheckReport } from "./DataCheckReport";
import { TaxReliefReport } from "./TaxReliefReport";

const REPORTS = [
  { key: "income-expense", label: "Income & expense", note: "Income statement (P&L)" },
  { key: "net-worth", label: "Net worth", note: "Balance sheet over time" },
  { key: "cash-flow", label: "Cash flow", note: "Money in and out of each account" },
  { key: "budget", label: "Budget vs actual", note: "Variance by category" },
  { key: "payees", label: "By payee or tag", note: "Who you pay, and projects" },
  { key: "ratios", label: "Financial health", note: "Savings rate, debt, emergency fund" },
  { key: "tax", label: "Tax reliefs (LHDN)", note: "Claims vs caps for a year of assessment" },
  { key: "check", label: "Data check", note: "Balances, duplicates, reconciliation" },
] as const;

type Range = { from: string; to: string };

/** Date presets, Malaysian time. */
function preset(key: string): Range {
  const today = todayMY();
  const y = Number(today.slice(0, 4));
  const month = today.slice(0, 7);
  const endOf = (m: string) => {
    const [yy, mm] = m.split("-").map(Number);
    return new Date(Date.UTC(yy, mm, 0)).toISOString().slice(0, 10);
  };
  switch (key) {
    case "this-month":
      return { from: `${month}-01`, to: endOf(month) };
    case "last-month": {
      const m = shiftMonth(month, -1);
      return { from: `${m}-01`, to: endOf(m) };
    }
    case "last-year":
      return { from: `${y - 1}-01-01`, to: `${y - 1}-12-31` };
    case "last-12": {
      const m = shiftMonth(month, -11);
      return { from: `${m}-01`, to: endOf(month) };
    }
    case "this-year":
    default:
      return { from: `${y}-01-01`, to: `${y}-12-31` };
  }
}

const PRESETS = [
  { value: "this-month", label: "This month" },
  { value: "last-month", label: "Last month" },
  { value: "this-year", label: "This year" },
  { value: "last-year", label: "Last year" },
  { value: "last-12", label: "Last 12 months" },
  { value: "custom", label: "Custom" },
];

export function ReportsPage() {
  const { report = "income-expense" } = useParams();
  const current = REPORTS.find((r) => r.key === report) ?? REPORTS[0];
  const navigate = useNavigate();
  return (
    <Group align="flex-start" wrap="nowrap" gap="lg">
      <Stack gap={2} w={220} className="no-print" visibleFrom="md" style={{ flexShrink: 0 }}>
        <Title order={2} mb="sm">
          Reports
        </Title>
        {REPORTS.map((r) => (
          <NavLink key={r.key} component={Link} to={`/reports/${r.key}`} label={r.label} description={r.note} active={r.key === current.key} />
        ))}
      </Stack>
      <Stack style={{ flex: 1, minWidth: 0 }}>
        <Select
          className="no-print"
          hiddenFrom="md"
          data={REPORTS.map((r) => ({ value: r.key, label: r.label }))}
          value={current.key}
          onChange={(v) => v && navigate(`/reports/${v}`)}
          aria-label="Report"
        />
        {current.key === "check" ? (
          <DataCheckReport />
        ) : current.key === "tax" ? (
          <TaxReliefReport />
        ) : current.key === "ratios" ? (
          <RatiosReport />
        ) : (
          <RangeReport kind={current.key} title={current.label} />
        )}
      </Stack>
    </Group>
  );
}

function RangeReport({ kind, title }: { kind: string; title: string }) {
  const [presetKey, setPresetKey] = useState(kind === "net-worth" ? "last-12" : "this-year");
  const [range, setRange] = useState<Range>(preset(kind === "net-worth" ? "last-12" : "this-year"));
  const [interval, setInterval] = useState(kind === "net-worth" ? "month" : "month");
  const [group, setGroup] = useState("payee");
  const monthRange = { from: range.from.slice(0, 7), to: range.to.slice(0, 7) };
  const choose = (v: string | null) => {
    if (!v) return;
    setPresetKey(v);
    if (v !== "custom") setRange(preset(v));
  };
  const csv =
    kind === "income-expense"
      ? csvUrl("/reports/income-expense", { ...range, interval })
      : kind === "net-worth"
        ? csvUrl("/reports/net-worth", { ...range, interval })
        : kind === "cash-flow"
          ? csvUrl("/reports/cash-flow", range)
          : kind === "budget"
            ? csvUrl("/reports/budget-vs-actual", monthRange)
            : csvUrl("/reports/by-payee", { ...range, group });
  const subtitle =
    kind === "budget"
      ? `${monthLabel(monthRange.from)} to ${monthLabel(monthRange.to)}`
      : `${formatDate(range.from)} to ${formatDate(range.to)}`;

  return (
    <Stack>
      <ReportHeader title={title} subtitle={subtitle} csv={csv} />
      <Group className="no-print" align="flex-end" wrap="wrap">
        <Select label="Period" data={PRESETS} value={presetKey} onChange={choose} w={160} allowDeselect={false} />
        {presetKey === "custom" && (
          <>
            <DateField label="From" value={range.from} onChange={(v) => v && setRange({ ...range, from: v })} w={150} />
            <DateField label="To" value={range.to} onChange={(v) => v && setRange({ ...range, to: v })} w={150} />
          </>
        )}
        {(kind === "income-expense" || kind === "net-worth") && (
          <SegmentedControl
            value={interval}
            onChange={setInterval}
            data={[
              { value: "month", label: "Months" },
              { value: "quarter", label: "Quarters" },
              { value: "year", label: "Years" },
              ...(kind === "income-expense" ? [{ value: "total", label: "Total" }] : []),
            ]}
          />
        )}
        {kind === "payees" && (
          <SegmentedControl
            value={group}
            onChange={setGroup}
            data={[
              { value: "payee", label: "By payee" },
              { value: "tag", label: "By tag" },
            ]}
          />
        )}
      </Group>
      {kind === "income-expense" && <IncomeExpenseReport range={range} interval={interval} />}
      {kind === "net-worth" && <NetWorthReport range={range} interval={interval} />}
      {kind === "cash-flow" && <CashFlowReport range={range} />}
      {kind === "budget" && <BudgetReport range={monthRange} />}
      {kind === "payees" && <PayeeReport range={range} group={group} />}
    </Stack>
  );
}

export function ReportHeader({ title, subtitle, csv, extra }: { title: string; subtitle: string; csv?: string; extra?: ReactNode }) {
  return (
    <Group justify="space-between" align="flex-start">
      <div>
        <Title order={2}>{title}</Title>
        <Text size="sm" c="dimmed">
          {subtitle} · in RM
        </Text>
        <Text size="xs" c="dimmed" className="print-only">
          Printed {formatDate(todayMY())}
        </Text>
      </div>
      <Group className="no-print">
        {extra}
        {csv && (
          <Button component="a" href={csv} variant="default" size="xs">
            Download CSV
          </Button>
        )}
        <Button variant="default" size="xs" onClick={() => window.print()}>
          Print / PDF
        </Button>
      </Group>
    </Group>
  );
}

function Loading({ error }: { error?: Error | null }) {
  if (error)
    return (
      <Alert color="red" role="alert">
        {error.message}
      </Alert>
    );
  return (
    <Center py="xl">
      <Loader />
    </Center>
  );
}

const num = { fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" } as const;

function Amount({ value, bold, dimZero = true }: { value: string; bold?: boolean; dimZero?: boolean }) {
  if (dimZero && Number(value) === 0)
    return (
      <Text size="sm" c="dimmed" style={num}>
        –
      </Text>
    );
  return <Money value={value} symbol={false} size="sm" fw={bold ? 700 : 400} />;
}

// ------------------------------------------------------------------------ income & expense

function IncomeExpenseReport({ range, interval }: { range: Range; interval: string }) {
  const q = useQuery({ queryKey: ["r-ie", range, interval], queryFn: () => reportsApi.incomeExpense({ ...range, interval }), placeholderData: (p) => p });
  if (!q.data) return <Loading error={q.error} />;
  const r = q.data;
  const many = r.columns.length > 1;
  const section = (type: "INCOME" | "EXPENSE") => r.rows.filter((x) => x.type === type);
  const totalRow = (label: string, values: string[], strong = false) => (
    <Table.Tr style={{ borderTop: "2px solid var(--mantine-color-gray-4)" }}>
      <Table.Td fw={700}>{label}</Table.Td>
      {(many ? values : values.slice(-1)).map((v, i) => (
        <Table.Td key={i} ta="right">
          <Amount value={v} bold={strong || i === values.length - 1} dimZero={false} />
        </Table.Td>
      ))}
    </Table.Tr>
  );
  return (
    <Card withBorder p={0} style={{ opacity: q.isPlaceholderData ? 0.6 : 1 }}>
      <ScrollArea>
        <Table verticalSpacing={3} striped={false} miw={many ? 200 + r.columns.length * 110 : undefined}>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Category</Table.Th>
              {many && r.columns.map((c) => <Table.Th key={c.label} ta="right">{c.label}</Table.Th>)}
              <Table.Th ta="right">Total</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {(["INCOME", "EXPENSE"] as const).map((type) => (
              <CategoryBlock key={type} title={type === "INCOME" ? "Income" : "Spending"} rows={section(type)} many={many} />
            ))}
            {totalRow("Total income", r.income)}
            {totalRow("Total spending", r.expense)}
            {totalRow("Net (saved)", r.net, true)}
          </Table.Tbody>
        </Table>
      </ScrollArea>
      {r.rows.length === 0 && (
        <Text c="dimmed" ta="center" py="md">
          Nothing in this period.
        </Text>
      )}
    </Card>
  );
}

function CategoryBlock({ title, rows, many }: { title: string; rows: (IncomeRow)[]; many: boolean }) {
  if (!rows.length) return null;
  return (
    <>
      <Table.Tr>
        <Table.Td colSpan={99} pt="sm">
          <Text fw={700} size="sm" tt="uppercase" c="dimmed">
            {title}
          </Text>
        </Table.Td>
      </Table.Tr>
      {rows.map((x) => (
        <Table.Tr key={x.category_id} bg={x.has_children ? "gray.0" : undefined}>
          <Table.Td>
            <Text size="sm" pl={x.depth * 18} fw={x.has_children ? 600 : 400}>
              {x.name}
            </Text>
          </Table.Td>
          {many &&
            x.values.map((v, i) => (
              <Table.Td key={i} ta="right">
                <Amount value={v} bold={x.has_children} />
              </Table.Td>
            ))}
          <Table.Td ta="right">
            <Amount value={x.total} bold />
          </Table.Td>
        </Table.Tr>
      ))}
    </>
  );
}

type IncomeRow = { category_id: number; name: string; depth: number; has_children: boolean; values: string[]; total: string };

// ------------------------------------------------------------------------ net worth

function NetWorthReport({ range, interval }: { range: Range; interval: string }) {
  const q = useQuery({ queryKey: ["r-nw", range, interval], queryFn: () => reportsApi.netWorth({ ...range, interval }), placeholderData: (p) => p });
  const points = useMemo(
    () =>
      (q.data?.columns ?? []).map((c, i) => ({
        label: c.label.replace(/^(\w{3}) (\d{2})(\d{2})$/, "$1 $3"),
        long: `${formatDate(c.date)}`,
        income: 0,
        expenses: 0,
        netWorth: Number(q.data!.net_worth[i]),
      })),
    [q.data],
  );
  if (!q.data) return <Loading error={q.error} />;
  const r = q.data;
  const last = r.columns.length - 1;
  const block = (type: "ASSET" | "LIABILITY", label: string, totals: string[]) => (
    <>
      <Table.Tr>
        <Table.Td colSpan={99} pt="sm">
          <Text fw={700} size="sm" tt="uppercase" c="dimmed">
            {label}
          </Text>
        </Table.Td>
      </Table.Tr>
      {r.rows
        .filter((x) => x.type === type)
        .map((x) => (
          <Table.Tr key={x.account_id}>
            <Table.Td>
              <Text size="sm">{x.name}</Text>
              <Text size="xs" c="dimmed">
                {kindOf(x.subtype)?.label}
              </Text>
            </Table.Td>
            {x.values.map((v, i) => (
              <Table.Td key={i} ta="right">
                <Amount value={v} bold={i === last} />
              </Table.Td>
            ))}
          </Table.Tr>
        ))}
      <Table.Tr>
        <Table.Td fw={700}>Total {label.toLowerCase()}</Table.Td>
        {totals.map((v, i) => (
          <Table.Td key={i} ta="right">
            <Amount value={v} bold dimZero={false} />
          </Table.Td>
        ))}
      </Table.Tr>
    </>
  );
  return (
    <Stack style={{ opacity: q.isPlaceholderData ? 0.6 : 1 }}>
      <Card withBorder>
        <Text fw={600}>Net worth at each {interval === "month" ? "month" : interval === "quarter" ? "quarter" : "year"} end</Text>
        <NetWorthChart data={points} />
      </Card>
      <Card withBorder p={0}>
        <ScrollArea>
          <Table verticalSpacing={3} miw={220 + r.columns.length * 110}>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Account</Table.Th>
                {r.columns.map((c) => (
                  <Table.Th key={c.date} ta="right">
                    {formatDate(c.date)}
                  </Table.Th>
                ))}
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {block("ASSET", "Assets", r.assets)}
              {block("LIABILITY", "Liabilities", r.liabilities)}
              <Table.Tr style={{ borderTop: "2px solid var(--mantine-color-gray-4)" }}>
                <Table.Td fw={700}>Net worth</Table.Td>
                {r.net_worth.map((v, i) => (
                  <Table.Td key={i} ta="right">
                    <Amount value={v} bold dimZero={false} />
                  </Table.Td>
                ))}
              </Table.Tr>
            </Table.Tbody>
          </Table>
        </ScrollArea>
      </Card>
    </Stack>
  );
}

// ------------------------------------------------------------------------ cash flow

function CashFlowReport({ range }: { range: Range }) {
  const q = useQuery({ queryKey: ["r-cf", range], queryFn: () => reportsApi.cashFlow(range), placeholderData: (p) => p });
  if (!q.data) return <Loading error={q.error} />;
  const r = q.data;
  const cols = [
    ["opening", "Opening"],
    ["money_in", "Income in"],
    ["money_out", "Spending out"],
    ["transfers_in", "Transfers in"],
    ["transfers_out", "Transfers out"],
    ["closing", "Closing"],
  ] as const;
  return (
    <Stack style={{ opacity: q.isPlaceholderData ? 0.6 : 1 }}>
      <Text size="sm" c="dimmed" className="no-print">
        Income and spending are transactions with a category; transfers move money between your own accounts (card payments, savings,
        loan repayments). Opening + in − out = closing.
      </Text>
      <Card withBorder p={0}>
        <ScrollArea>
          <Table verticalSpacing={4} miw={900}>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Account</Table.Th>
                {cols.map(([, l]) => (
                  <Table.Th key={l} ta="right">
                    {l}
                  </Table.Th>
                ))}
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {r.rows.map((x) => (
                <Table.Tr key={x.account_id}>
                  <Table.Td>
                    <Anchor component={Link} to={`/accounts/${x.account_id}`} size="sm" c="inherit">
                      {x.name}
                    </Anchor>
                  </Table.Td>
                  {cols.map(([k]) => (
                    <Table.Td key={k} ta="right">
                      <Amount value={x[k]} bold={k === "closing"} />
                    </Table.Td>
                  ))}
                </Table.Tr>
              ))}
              <Table.Tr style={{ borderTop: "2px solid var(--mantine-color-gray-4)" }}>
                <Table.Td fw={700}>Total</Table.Td>
                {cols.map(([k]) => (
                  <Table.Td key={k} ta="right">
                    <Amount value={r.totals[k]} bold dimZero={false} />
                  </Table.Td>
                ))}
              </Table.Tr>
            </Table.Tbody>
          </Table>
        </ScrollArea>
      </Card>
    </Stack>
  );
}

// ------------------------------------------------------------------------ budget vs actual

function BudgetReport({ range }: { range: Range }) {
  const q = useQuery({ queryKey: ["r-bva", range], queryFn: () => reportsApi.budgetVsActual(range), placeholderData: (p) => p });
  if (!q.data) return <Loading error={q.error} />;
  const r = q.data;
  const t = r.totals;
  return (
    <Stack style={{ opacity: q.isPlaceholderData ? 0.6 : 1 }}>
      <SimpleGrid cols={{ base: 1, sm: 2 }}>
        <Card withBorder>
          <Text size="sm" c="dimmed">
            Spending
          </Text>
          <Text fw={700} fz={20}>
            {formatMoney(t.expense_actual)} <Text span size="sm" c="dimmed" fw={400}>of {formatMoney(t.expense_budget)} budgeted</Text>
          </Text>
        </Card>
        <Card withBorder>
          <Text size="sm" c="dimmed">
            Income
          </Text>
          <Text fw={700} fz={20}>
            {formatMoney(t.income_actual)} <Text span size="sm" c="dimmed" fw={400}>of {formatMoney(t.income_budget)} planned</Text>
          </Text>
        </Card>
      </SimpleGrid>
      <Card withBorder p={0}>
        <ScrollArea>
          <Table verticalSpacing={3} miw={700}>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Category</Table.Th>
                <Table.Th ta="right">Budget</Table.Th>
                <Table.Th ta="right">Actual</Table.Th>
                <Table.Th ta="right">Variance</Table.Th>
                <Table.Th ta="right">%</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {r.rows.map((x) => {
                const v = Number(x.variance);
                return (
                  <Table.Tr key={x.category_id} bg={x.has_children ? "gray.0" : undefined}>
                    <Table.Td>
                      <Text component="div" size="sm" pl={x.depth * 18} fw={x.has_children ? 600 : 400}>
                        {x.name}
                        {x.type === "INCOME" && x.depth === 0 && (
                          <Badge size="xs" variant="light" ml={6}>
                            income
                          </Badge>
                        )}
                      </Text>
                    </Table.Td>
                    <Table.Td ta="right">
                      <Amount value={x.budget} />
                    </Table.Td>
                    <Table.Td ta="right">
                      <Amount value={x.actual} />
                    </Table.Td>
                    <Table.Td ta="right">
                      {Number(x.budget) === 0 ? (
                        <Text size="xs" c="dimmed">
                          no budget
                        </Text>
                      ) : (
                        <Group gap={4} justify="flex-end" wrap="nowrap">
                          <Text size="xs" c={v < 0 ? VIZ.critical : VIZ.good} fw={700} aria-hidden>
                            {v < 0 ? "▲" : "✓"}
                          </Text>
                          <Text size="sm" style={num} c={v < 0 ? "red.7" : undefined}>
                            {v > 0 ? "+" : ""}
                            {formatAmount(x.variance)}
                          </Text>
                        </Group>
                      )}
                    </Table.Td>
                    <Table.Td ta="right">
                      <Text size="sm" style={num} c="dimmed">
                        {x.variance_pct === null ? "" : `${x.variance_pct > 0 ? "+" : ""}${x.variance_pct}%`}
                      </Text>
                    </Table.Td>
                  </Table.Tr>
                );
              })}
            </Table.Tbody>
          </Table>
        </ScrollArea>
        <Text size="xs" c="dimmed" p="sm">
          Variance is favourable (+, ✓) when you spent less than budgeted or earned more than planned; ▲ marks an overspend or a shortfall.
          Rollover amounts are not included here.
        </Text>
      </Card>
    </Stack>
  );
}

// ------------------------------------------------------------------------ payees and tags

function PayeeReport({ range, group }: { range: Range; group: string }) {
  const q = useQuery({ queryKey: ["r-payee", range, group], queryFn: () => reportsApi.byPayee({ ...range, group }), placeholderData: (p) => p });
  if (!q.data) return <Loading error={q.error} />;
  const r = q.data;
  const top = r.rows.filter((x) => Number(x.spent) > 0).slice(0, 10);
  return (
    <Stack style={{ opacity: q.isPlaceholderData ? 0.6 : 1 }}>
      {top.length > 0 && (
        <Card withBorder>
          <Text fw={600} mb="xs">
            Top {top.length} by spending
          </Text>
          <SpendingBars data={top.map((x) => ({ name: x.name, actual: Number(x.spent), budget: 0 }))} />
        </Card>
      )}
      <Card withBorder p={0}>
        <Table verticalSpacing={3}>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>{group === "tag" ? "Tag" : "Payee"}</Table.Th>
              <Table.Th ta="right">Spent</Table.Th>
              <Table.Th ta="right">Received</Table.Th>
              <Table.Th ta="right">Transactions</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {r.rows.map((x) => (
              <Table.Tr key={x.name}>
                <Table.Td>
                  <Text size="sm">{x.name}</Text>
                </Table.Td>
                <Table.Td ta="right">
                  <Amount value={x.spent} />
                </Table.Td>
                <Table.Td ta="right">
                  <Amount value={x.earned} />
                </Table.Td>
                <Table.Td ta="right">
                  <Text size="sm" c="dimmed">
                    {x.count}
                  </Text>
                </Table.Td>
              </Table.Tr>
            ))}
            <Table.Tr style={{ borderTop: "2px solid var(--mantine-color-gray-4)" }}>
              <Table.Td fw={700}>Total</Table.Td>
              <Table.Td ta="right">
                <Amount value={r.total_spent} bold dimZero={false} />
              </Table.Td>
              <Table.Td ta="right">
                <Amount value={r.total_earned} bold dimZero={false} />
              </Table.Td>
              <Table.Td />
            </Table.Tr>
          </Table.Tbody>
        </Table>
        {r.rows.length === 0 && (
          <Text c="dimmed" ta="center" py="md">
            {group === "tag" ? "No tagged transactions in this period. Tag transactions (e.g. a trip or a renovation) to see them here." : "Nothing in this period."}
          </Text>
        )}
      </Card>
    </Stack>
  );
}

// ------------------------------------------------------------------------ ratios

function RatiosReport() {
  const thisYear = Number(todayMY().slice(0, 4));
  const [year, setYear] = useState(thisYear);
  const q = useQuery({ queryKey: ["r-ratios", year], queryFn: () => reportsApi.ratios(year), placeholderData: (p) => p });
  const r = q.data;
  return (
    <Stack>
      <ReportHeader
        title="Financial health"
        subtitle={r ? `${formatDate(r.from)} to ${formatDate(r.to)}` : String(year)}
        extra={
          <Select
            size="xs"
            w={100}
            data={Array.from({ length: 12 }, (_, i) => String(thisYear - i))}
            value={String(year)}
            onChange={(v) => v && setYear(Number(v))}
            aria-label="Year"
            allowDeselect={false}
          />
        }
      />
      {!r ? (
        <Loading error={q.error} />
      ) : (
        <>
          <SimpleGrid cols={{ base: 1, sm: 2, lg: 4 }}>
            <Stat label="Income" value={r.income} />
            <Stat label="Spending" value={r.expenses} note={`incl. ${formatMoney(r.tax)} tax`} />
            <Stat label="Net worth at end" value={r.net_worth_end} />
            <Stat label="Net worth change" value={r.net_worth_change} note={`from ${formatMoney(r.net_worth_start)}`} />
          </SimpleGrid>
          <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }}>
            {r.measures.map((m) => (
              <Card withBorder key={m.key}>
                <Text size="sm" c="dimmed">
                  {m.label}
                </Text>
                <Group gap={8} align="baseline">
                  <Text fz={26} fw={700} style={num}>
                    {m.value === null ? "–" : m.unit === "%" ? `${m.value}%` : `${m.value} ${m.unit}`}
                  </Text>
                  {m.value !== null && (
                    <Group gap={4}>
                      <Text size="sm" c={m.good ? VIZ.good : VIZ.critical} fw={700} aria-hidden>
                        {m.good ? "✓" : "▲"}
                      </Text>
                      <Text size="xs" c="dimmed">
                        {m.good ? "Healthy" : "Worth a look"}
                      </Text>
                    </Group>
                  )}
                </Group>
                <Text size="xs" c="dimmed">
                  {m.detail}
                </Text>
                <Text size="xs" mt={4}>
                  {m.guide}
                </Text>
              </Card>
            ))}
          </SimpleGrid>
        </>
      )}
    </Stack>
  );
}

function Stat({ label, value, note }: { label: string; value: string; note?: string }) {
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
