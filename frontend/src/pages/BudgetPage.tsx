import {
  ActionIcon,
  Alert,
  Badge,
  Button,
  Card,
  Checkbox,
  Group,
  Menu,
  Modal,
  MultiSelect,
  NumberInput,
  Progress,
  ScrollArea,
  SegmentedControl,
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

import { budgetApi, type BudgetGroup, type FillMode, type Goal, type GoalInput, type MonthBudget, type YearRow } from "../api/budget";
import { ledgerApi } from "../api/ledger";
import { AmountCell, BudgetProgress, StatusLabel } from "../components/BudgetBits";
import { DateField } from "../components/DateField";
import { Money } from "../components/Money";
import { SplitBar, VIZ } from "../components/charts";
import { centsToString, formatAmount, formatDate, formatMoney, monthLabel, parseCents, shiftMonth, todayMY } from "../lib";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function BudgetPage() {
  return (
    <Stack>
      <Title order={2}>Budget</Title>
      <Tabs defaultValue="month" keepMounted={false}>
        <Tabs.List>
          <Tabs.Tab value="month">Month</Tabs.Tab>
          <Tabs.Tab value="year">Year</Tabs.Tab>
          <Tabs.Tab value="goals">Goals</Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value="month" pt="md">
          <MonthTab />
        </Tabs.Panel>
        <Tabs.Panel value="year" pt="md">
          <YearTab />
        </Tabs.Panel>
        <Tabs.Panel value="goals" pt="md">
          <GoalsTab />
        </Tabs.Panel>
      </Tabs>
    </Stack>
  );
}

function useSave() {
  const qc = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const opts = {
    onSuccess: async () => {
      setError(null);
      await qc.invalidateQueries();
    },
    onError: (e: Error) => setError(e.message),
  };
  const amounts = useMutation({ mutationFn: budgetApi.setAmounts, ...opts });
  const setting = useMutation({
    mutationFn: ({ id, body }: { id: number; body: { rollover?: boolean; group?: BudgetGroup | null } }) => budgetApi.setSetting(id, body),
    ...opts,
  });
  return { amounts, setting, error, setError };
}

function MonthPicker({ month, onChange }: { month: string; onChange: (m: string) => void }) {
  return (
    <Group gap="xs">
      <ActionIcon variant="default" onClick={() => onChange(shiftMonth(month, -1))} aria-label="Previous month">
        ‹
      </ActionIcon>
      <Text fw={500} w={140} ta="center">
        {monthLabel(month)}
      </Text>
      <ActionIcon variant="default" onClick={() => onChange(shiftMonth(month, 1))} aria-label="Next month">
        ›
      </ActionIcon>
    </Group>
  );
}

// ------------------------------------------------------------------------ month

function MonthTab() {
  const [month, setMonth] = useState(todayMY().slice(0, 7));
  const [showAll, setShowAll] = useState(false);
  const [showGroups, setShowGroups] = useState(false);
  const q = useQuery({ queryKey: ["budget-month", month], queryFn: () => budgetApi.month(month), placeholderData: (p) => p });
  const { amounts, setting, error, setError } = useSave();
  const qc = useQueryClient();
  const copy = useMutation({
    mutationFn: () => budgetApi.copyMonth(shiftMonth(month, -1), month),
    onSuccess: async (r) => {
      setError(r.copied ? null : `Nothing to copy: ${monthLabel(shiftMonth(month, -1))} has no budget, or every category already has one.`);
      await qc.invalidateQueries();
    },
  });
  const v = q.data;
  const rows = useMemo(() => visibleRows(v, showAll), [v, showAll]);
  const t = v?.totals;
  const split = v?.fifty_thirty_twenty.actual;
  const planned = v?.fifty_thirty_twenty.planned;

  return (
    <Stack opacity={q.isFetching && q.isPlaceholderData ? 0.6 : 1}>
      <Group justify="space-between">
        <MonthPicker month={month} onChange={setMonth} />
        <Group>
          <Checkbox label="Show every category" checked={showAll} onChange={(e) => setShowAll(e.currentTarget.checked)} />
          <Checkbox label="50/30/20 groups" checked={showGroups} onChange={(e) => setShowGroups(e.currentTarget.checked)} />
          <Button variant="default" size="xs" loading={copy.isPending} onClick={() => copy.mutate()}>
            Copy {monthLabel(shiftMonth(month, -1), true)} budget
          </Button>
        </Group>
      </Group>
      {error && (
        <Alert color="orange" withCloseButton onClose={() => setError(null)}>
          {error}
        </Alert>
      )}
      {t && split && planned && (
        <SimpleGrid cols={{ base: 1, sm: 2, lg: 4 }}>
          <Card withBorder>
            <Text size="sm" c="dimmed">
              Spending
            </Text>
            <Group gap={6} align="baseline">
              <Money value={t.expense_actual} fz={24} fw={700} />
              <Text size="sm" c="dimmed">
                of {formatMoney(t.expense_available)}
              </Text>
            </Group>
            <Progress
              mt={6}
              size="sm"
              radius="xl"
              value={Number(t.expense_available) > 0 ? Math.min((Number(t.expense_actual) / Number(t.expense_available)) * 100, 100) : 0}
              color={Number(t.expense_remaining) < 0 ? VIZ.critical : VIZ.series1}
            />
            <Text size="xs" c="dimmed" mt={4}>
              {Number(t.expense_remaining) >= 0 ? `${formatMoney(t.expense_remaining)} left` : `${formatMoney(-Number(t.expense_remaining))} over`}
              {Number(t.unbudgeted_actual) > 0 && ` · ${formatMoney(t.unbudgeted_actual)} spent without a budget`}
            </Text>
          </Card>
          <Card withBorder>
            <Text size="sm" c="dimmed">
              Income
            </Text>
            <Group gap={6} align="baseline">
              <Money value={t.income_actual} fz={24} fw={700} />
              <Text size="sm" c="dimmed">
                of {formatMoney(t.income_budget)} planned
              </Text>
            </Group>
          </Card>
          <Card withBorder>
            <Text size="sm" c="dimmed">
              Left to budget
            </Text>
            <Money value={t.left_to_budget} fz={24} fw={700} />
            <Text size="xs" c="dimmed">
              Planned income less planned spending. At zero, every ringgit has a job.
            </Text>
          </Card>
          <Card withBorder>
            <Text size="sm" c="dimmed" mb={6}>
              50/30/20 this month (of after-tax income)
            </Text>
            {split.needs_pct === null ? (
              <Text size="sm" c="dimmed">
                No income recorded yet.
              </Text>
            ) : (
              <SplitBar
                parts={[
                  { label: "Needs", value: split.needs_pct ?? 0, color: VIZ.series1, target: 50 },
                  { label: "Wants", value: split.wants_pct ?? 0, color: VIZ.series2, target: 30 },
                  { label: "Saved", value: split.savings_pct ?? 0, color: VIZ.series3, target: 20 },
                ]}
              />
            )}
          </Card>
        </SimpleGrid>
      )}
      <Card withBorder p={0}>
        <ScrollArea>
          <Table verticalSpacing={4} miw={880} highlightOnHover>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Category</Table.Th>
                {showGroups && <Table.Th w={120}>Group</Table.Th>}
                <Table.Th ta="right" w={120}>
                  Budget
                </Table.Th>
                <Table.Th ta="right" w={100}>
                  Rolled over
                </Table.Th>
                <Table.Th ta="right" w={110}>
                  Actual
                </Table.Th>
                <Table.Th ta="right" w={110}>
                  Remaining
                </Table.Th>
                <Table.Th w={190}>Progress</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {rows.map((r) => {
                const heading = r.depth === 0 && r.has_children;
                return (
                  <Table.Tr key={r.category_id} bg={heading ? "gray.0" : undefined}>
                    <Table.Td>
                      <Group gap={6} pl={r.depth * 20} wrap="nowrap">
                        <Text size="sm" fw={heading ? 600 : 400}>
                          {r.name}
                        </Text>
                        {r.type === "INCOME" && r.depth === 0 && (
                          <Badge size="xs" variant="light" color="blue">
                            income
                          </Badge>
                        )}
                        {r.type === "EXPENSE" && !r.has_children && (
                          <Tooltip label={r.rollover ? "Rollover on: what's left carries into next month" : "Turn on rollover"}>
                            <ActionIcon
                              size="xs"
                              variant={r.rollover ? "light" : "subtle"}
                              color={r.rollover ? "teal" : "gray"}
                              opacity={r.rollover ? 1 : 0.3}
                              aria-label={`Rollover for ${r.full_name}`}
                              aria-pressed={r.rollover}
                              onClick={() => setting.mutate({ id: r.category_id, body: { rollover: !r.rollover } })}
                            >
                              ↻
                            </ActionIcon>
                          </Tooltip>
                        )}
                      </Group>
                    </Table.Td>
                    {showGroups && (
                      <Table.Td>
                        {r.type === "EXPENSE" && (
                          <Select
                            size="xs"
                            data={[
                              { value: "NEEDS", label: "Needs" },
                              { value: "WANTS", label: "Wants" },
                              { value: "TAX", label: "Tax" },
                            ]}
                            value={r.group}
                            placeholder={r.effective_group ? `(${r.effective_group.toLowerCase()})` : "–"}
                            clearable
                            aria-label={`50/30/20 group for ${r.full_name}`}
                            onChange={(g) => setting.mutate({ id: r.category_id, body: { group: g as BudgetGroup | null } })}
                          />
                        )}
                      </Table.Td>
                    )}
                    <Table.Td ta="right">
                      {r.has_children ? (
                        <Money value={r.budget} symbol={false} size="sm" fw={600} />
                      ) : (
                        <Group justify="flex-end">
                          <AmountCell
                            value={r.own_budget}
                            label={`Budget for ${r.full_name}`}
                            onSave={(amount) => amounts.mutate([{ category_id: r.category_id, month, amount }])}
                          />
                        </Group>
                      )}
                    </Table.Td>
                    <Table.Td ta="right">
                      {Number(r.carry_in) !== 0 && <Money value={r.carry_in} symbol={false} size="sm" />}
                    </Table.Td>
                    <Table.Td ta="right">
                      <Text size="sm" fw={heading ? 600 : 400} style={{ fontVariantNumeric: "tabular-nums" }}>
                        {Number(r.actual) === 0 ? "" : formatAmount(r.actual)}
                      </Text>
                    </Table.Td>
                    <Table.Td ta="right">
                      {r.status !== "none" && r.status !== "unbudgeted" && <Money value={r.remaining} symbol={false} size="sm" />}
                    </Table.Td>
                    <Table.Td>
                      <Stack gap={2}>
                        <BudgetProgress pct={r.pct} status={r.status} />
                        <StatusLabel status={r.status} />
                      </Stack>
                    </Table.Td>
                  </Table.Tr>
                );
              })}
            </Table.Tbody>
          </Table>
        </ScrollArea>
        {v && rows.length === 0 && (
          <Text ta="center" c="dimmed" py="lg">
            No budget or spending this month yet. Tick "Show every category" to start budgeting.
          </Text>
        )}
      </Card>
    </Stack>
  );
}

/** Rows with a budget, spending or carry, plus their parents; or everything. */
function visibleRows(v: MonthBudget | undefined, all: boolean) {
  if (!v) return [];
  if (all) return v.rows;
  const keep = new Set<number>();
  const byId = new Map(v.rows.map((r) => [r.category_id, r]));
  for (const r of v.rows) {
    if (Number(r.budget) !== 0 || Number(r.actual) !== 0 || Number(r.carry_in) !== 0) {
      keep.add(r.category_id);
      let p = r.parent_id ? byId.get(r.parent_id) : undefined;
      while (p) {
        keep.add(p.category_id);
        p = p.parent_id ? byId.get(p.parent_id) : undefined;
      }
    }
  }
  return v.rows.filter((r) => keep.has(r.category_id));
}

// ------------------------------------------------------------------------ year

function YearTab() {
  const [year, setYear] = useState(Number(todayMY().slice(0, 4)));
  const [showAll, setShowAll] = useState(false);
  const q = useQuery({ queryKey: ["budget-year", year], queryFn: () => budgetApi.year(year), placeholderData: (p) => p });
  const { amounts, error, setError } = useSave();
  const qc = useQueryClient();
  const [fillFor, setFillFor] = useState<{ row: YearRow; mode: "same" | "spread" } | null>(null);
  const fill = useMutation({
    mutationFn: ({ id, mode, amount }: { id: number; mode: FillMode; amount?: string }) => budgetApi.fill(id, year, mode, amount),
    onSuccess: async () => {
      setFillFor(null);
      setError(null);
      await qc.invalidateQueries();
    },
    onError: (e: Error) => setError(e.message),
  });
  const v = q.data;
  const rows = useMemo(() => {
    if (!v) return [];
    if (showAll) return v.rows;
    const keep = new Set<number>();
    const byId = new Map(v.rows.map((r) => [r.category_id, r]));
    for (const r of v.rows)
      if (Number(r.total_budget) !== 0 || Number(r.total_actual) !== 0 || Number(r.last_year_actual) !== 0) {
        keep.add(r.category_id);
        if (r.parent_id && byId.has(r.parent_id)) keep.add(r.parent_id);
      }
    return v.rows.filter((r) => keep.has(r.category_id));
  }, [v, showAll]);

  const sum = (xs: string[] | undefined) => (xs ?? []).reduce((s, x) => s + Number(x), 0);

  return (
    <Stack opacity={q.isFetching && q.isPlaceholderData ? 0.6 : 1}>
      <Group justify="space-between">
        <Group gap="xs">
          <ActionIcon variant="default" onClick={() => setYear(year - 1)} aria-label="Previous year">
            ‹
          </ActionIcon>
          <Text fw={500} w={60} ta="center">
            {year}
          </Text>
          <ActionIcon variant="default" onClick={() => setYear(year + 1)} aria-label="Next year">
            ›
          </ActionIcon>
        </Group>
        <Group>
          <Text size="xs" c="dimmed">
            Each cell is the budget; the small figure under it is what actually happened.
          </Text>
          <Checkbox label="Show every category" checked={showAll} onChange={(e) => setShowAll(e.currentTarget.checked)} />
        </Group>
      </Group>
      {error && (
        <Alert color="red" withCloseButton onClose={() => setError(null)}>
          {error}
        </Alert>
      )}
      <Card withBorder p={0}>
        <ScrollArea>
          <Table verticalSpacing={2} horizontalSpacing={4} miw={1500} style={{ fontSize: 13 }}>
            <Table.Thead>
              <Table.Tr>
                <Table.Th miw={200} style={{ position: "sticky", left: 0, background: "white", zIndex: 1 }}>
                  Category
                </Table.Th>
                {MONTHS.map((m) => (
                  <Table.Th key={m} ta="right">
                    {m}
                  </Table.Th>
                ))}
                <Table.Th ta="right">Total</Table.Th>
                <Table.Th ta="right">{year - 1} actual</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {rows.map((r) => (
                <Table.Tr key={r.category_id} bg={r.has_children ? "gray.0" : undefined}>
                  <Table.Td style={{ position: "sticky", left: 0, background: r.has_children ? "var(--mantine-color-gray-0)" : "white", zIndex: 1 }}>
                    <Group gap={4} pl={r.depth * 14} wrap="nowrap" justify="space-between">
                      <Text size="sm" fw={r.has_children ? 600 : 400} truncate maw={170}>
                        {r.name}
                      </Text>
                      {!r.has_children && (
                        <Menu position="bottom-start" withinPortal>
                          <Menu.Target>
                            <ActionIcon size="xs" variant="subtle" color="gray" aria-label={`Fill ${r.full_name}`}>
                              ⋯
                            </ActionIcon>
                          </Menu.Target>
                          <Menu.Dropdown>
                            <Menu.Label>Fill {year}</Menu.Label>
                            <Menu.Item onClick={() => setFillFor({ row: r, mode: "same" })}>Same amount every month…</Menu.Item>
                            <Menu.Item onClick={() => setFillFor({ row: r, mode: "spread" })}>Spread a yearly total…</Menu.Item>
                            <Menu.Item onClick={() => fill.mutate({ id: r.category_id, mode: "last_year" })}>{year - 1} actuals, month by month</Menu.Item>
                            <Menu.Item onClick={() => fill.mutate({ id: r.category_id, mode: "average" })}>{year - 1} monthly average</Menu.Item>
                            <Menu.Divider />
                            <Menu.Item color="red" onClick={() => fill.mutate({ id: r.category_id, mode: "same", amount: "0" })}>
                              Clear {year}
                            </Menu.Item>
                          </Menu.Dropdown>
                        </Menu>
                      )}
                    </Group>
                  </Table.Td>
                  {MONTHS.map((m, i) => (
                    <Table.Td key={m} ta="right">
                      {r.has_children ? (
                        <Text size="xs" fw={600}>
                          {Number(r.budget[i]) ? formatAmount(r.budget[i]) : ""}
                        </Text>
                      ) : (
                        <AmountCell
                          width={84}
                          value={r.own_budget[i]}
                          label={`Budget for ${r.full_name}, ${m} ${year}`}
                          onSave={(amount) =>
                            amounts.mutate([{ category_id: r.category_id, month: `${year}-${String(i + 1).padStart(2, "0")}`, amount }])
                          }
                        />
                      )}
                      <Text size="xs" c={over(r, i) ? "red.7" : "dimmed"} style={{ fontVariantNumeric: "tabular-nums" }}>
                        {Number(r.actual[i]) ? formatAmount(r.actual[i]) : "\u00a0"}
                      </Text>
                    </Table.Td>
                  ))}
                  <Table.Td ta="right">
                    <Text size="sm" fw={600} style={{ fontVariantNumeric: "tabular-nums" }}>
                      {Number(r.total_budget) ? formatAmount(r.total_budget) : ""}
                    </Text>
                    <Text size="xs" c="dimmed" style={{ fontVariantNumeric: "tabular-nums" }}>
                      {Number(r.total_actual) ? formatAmount(r.total_actual) : ""}
                    </Text>
                  </Table.Td>
                  <Table.Td ta="right">
                    <Text size="xs" c="dimmed">
                      {Number(r.last_year_actual) ? formatAmount(r.last_year_actual) : ""}
                    </Text>
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
            {v && (
              <Table.Tfoot>
                {(
                  [
                    ["Income", v.totals.income_budget, v.totals.income_actual],
                    ["Spending", v.totals.expense_budget, v.totals.expense_actual],
                  ] as const
                ).map(([label, b, a]) => (
                  <Table.Tr key={label} style={{ borderTop: "2px solid #dee2e6" }}>
                    <Table.Td fw={700} style={{ position: "sticky", left: 0, background: "white" }}>
                      {label}
                    </Table.Td>
                    {MONTHS.map((m, i) => (
                      <Table.Td key={m} ta="right">
                        <Text size="xs" fw={700}>
                          {formatAmount(b[i])}
                        </Text>
                        <Text size="xs" c="dimmed">
                          {formatAmount(a[i])}
                        </Text>
                      </Table.Td>
                    ))}
                    <Table.Td ta="right">
                      <Text size="sm" fw={700}>
                        {formatAmount(sum([...b]))}
                      </Text>
                      <Text size="xs" c="dimmed">
                        {formatAmount(sum([...a]))}
                      </Text>
                    </Table.Td>
                    <Table.Td />
                  </Table.Tr>
                ))}
              </Table.Tfoot>
            )}
          </Table>
        </ScrollArea>
      </Card>
      <FillModal
        target={fillFor}
        year={year}
        loading={fill.isPending}
        onClose={() => setFillFor(null)}
        onFill={(amount) => fillFor && fill.mutate({ id: fillFor.row.category_id, mode: fillFor.mode, amount })}
      />
    </Stack>
  );
}

function over(r: YearRow, i: number): boolean {
  return r.type === "EXPENSE" && Number(r.budget[i]) > 0 && Number(r.actual[i]) > Number(r.budget[i]);
}

function FillModal({
  target,
  year,
  loading,
  onClose,
  onFill,
}: {
  target: { row: YearRow; mode: "same" | "spread" } | null;
  year: number;
  loading: boolean;
  onClose: () => void;
  onFill: (amount: string) => void;
}) {
  const [text, setText] = useState("");
  useEffect(() => {
    if (target) setText("");
  }, [target]);
  const cents = parseCents(text);
  const ok = cents !== null && cents >= 0 && text.trim() !== "";
  return (
    <Modal
      opened={!!target}
      onClose={onClose}
      title={target ? `${target.row.full_name}, ${year}` : ""}
    >
      {target && (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (ok) onFill(centsToString(cents!));
          }}
        >
          <Stack>
            <TextInput
              label={target.mode === "same" ? "Amount each month" : "Total for the year"}
              description={
                target.mode === "spread"
                  ? "Split evenly over 12 months, to the sen. Good for yearly costs such as insurance, road tax and assessment."
                  : undefined
              }
              value={text}
              onChange={(e) => setText(e.currentTarget.value)}
              data-autofocus
              error={text && !ok ? "Enter an amount, e.g. 1,200.00" : undefined}
            />
            {target.mode === "spread" && ok && (
              <Text size="sm" c="dimmed">
                About {formatMoney(Math.floor(cents! / 12) / 100)} a month.
              </Text>
            )}
            <Group justify="flex-end">
              <Button variant="default" onClick={onClose}>
                Cancel
              </Button>
              <Button type="submit" disabled={!ok} loading={loading}>
                Fill 12 months
              </Button>
            </Group>
          </Stack>
        </form>
      )}
    </Modal>
  );
}

// ------------------------------------------------------------------------ goals

const EMPTY_GOAL: GoalInput = {
  name: "",
  kind: "TARGET",
  target_amount: null,
  emergency_months: 6,
  target_date: null,
  account_ids: [],
  saved_manual: "0",
  note: null,
  is_archived: false,
};

function GoalsTab() {
  const goals = useQuery({ queryKey: ["goals"], queryFn: budgetApi.goals });
  const [editing, setEditing] = useState<Goal | "new" | null>(null);
  const active = (goals.data ?? []).filter((g) => !g.is_archived);
  const archived = (goals.data ?? []).filter((g) => g.is_archived);
  return (
    <Stack>
      <Group justify="space-between">
        <Text size="sm" c="dimmed" maw={700}>
          Savings goals and sinking funds. Link a goal to the accounts that hold its money (a savings account, FD or ASB) and its progress
          follows their balance. An emergency fund's target is a number of months of your average spending over the last 6 months.
        </Text>
        <Button onClick={() => setEditing("new")}>Add goal</Button>
      </Group>
      <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }}>
        {active.map((g) => (
          <GoalCard key={g.id} goal={g} onEdit={() => setEditing(g)} />
        ))}
      </SimpleGrid>
      {goals.isSuccess && active.length === 0 && (
        <Text c="dimmed" ta="center" py="lg">
          No goals yet. Start with an emergency fund of 6 months' spending.
        </Text>
      )}
      {archived.length > 0 && (
        <>
          <Text fw={600} mt="md">
            Archived
          </Text>
          <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }}>
            {archived.map((g) => (
              <GoalCard key={g.id} goal={g} onEdit={() => setEditing(g)} />
            ))}
          </SimpleGrid>
        </>
      )}
      <GoalModal goal={editing} onClose={() => setEditing(null)} />
    </Stack>
  );
}

export function GoalCard({ goal: g, onEdit, compact }: { goal: Goal; onEdit?: () => void; compact?: boolean }) {
  const done = Number(g.remaining) === 0;
  return (
    <Card withBorder opacity={g.is_archived ? 0.6 : 1}>
      <Group justify="space-between" wrap="nowrap" mb={4}>
        <Text fw={600} truncate>
          {g.name}
        </Text>
        {onEdit && (
          <ActionIcon variant="subtle" color="gray" onClick={onEdit} aria-label={`Edit ${g.name}`}>
            ✎
          </ActionIcon>
        )}
      </Group>
      <Group gap={6} align="baseline">
        <Money value={g.current} fw={700} fz={compact ? 18 : 22} />
        <Text size="sm" c="dimmed">
          of {formatMoney(g.target_amount)}
        </Text>
      </Group>
      <Progress mt={6} value={g.pct ?? 0} color={done ? VIZ.good : VIZ.series1} size="md" radius="xl" aria-label={`${g.pct ?? 0}% of ${g.name}`} />
      <Group justify="space-between" mt={6} wrap="nowrap" align="flex-start">
        <Text size="xs" c="dimmed" style={{ flex: 1 }}>
          {done ? (
            <>
              <Text span c={VIZ.good} fw={700}>
                ✓
              </Text>{" "}
              Reached
            </>
          ) : g.monthly_needed ? (
            `${formatMoney(g.monthly_needed)} a month to reach it by ${formatDate(g.target_date!)}`
          ) : (
            `${formatMoney(g.remaining)} to go`
          )}
        </Text>
        <Text size="xs" fw={600}>
          {g.pct ?? 0}%
        </Text>
      </Group>
      {g.kind === "EMERGENCY" && g.average_monthly_spending && !compact && (
        <Text size="xs" c="dimmed" mt={4}>
          {g.emergency_months} months × {formatMoney(g.average_monthly_spending)} average monthly spending
        </Text>
      )}
    </Card>
  );
}

function GoalModal({ goal, onClose }: { goal: Goal | "new" | null; onClose: () => void }) {
  const qc = useQueryClient();
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: ledgerApi.accounts });
  const [f, setF] = useState<GoalInput>(EMPTY_GOAL);
  const [error, setError] = useState<string | null>(null);
  const existing = goal && goal !== "new" ? goal : null;
  useEffect(() => {
    if (goal !== null) reset();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [goal]);
  function reset() {
    setError(null);
    setF(
      existing
        ? {
            name: existing.name,
            kind: existing.kind,
            target_amount: existing.kind === "TARGET" ? existing.target_amount : null,
            emergency_months: existing.emergency_months,
            target_date: existing.target_date,
            account_ids: existing.account_ids,
            saved_manual: existing.saved_manual,
            note: existing.note,
            is_archived: existing.is_archived,
          }
        : EMPTY_GOAL,
    );
  }
  const save = useMutation({
    mutationFn: () => {
      const body = { ...f, target_amount: f.kind === "TARGET" ? f.target_amount : null };
      return existing ? budgetApi.updateGoal(existing.id, body) : budgetApi.createGoal(body);
    },
    onSuccess: async () => {
      await qc.invalidateQueries();
      onClose();
    },
    onError: (e: Error) => setError(e.message),
  });
  const del = useMutation({
    mutationFn: () => budgetApi.deleteGoal(existing!.id),
    onSuccess: async () => {
      await qc.invalidateQueries();
      onClose();
    },
  });
  const assetOptions = (accounts.data ?? [])
    .filter((a) => a.type === "ASSET" && !a.is_system && (!a.is_closed || f.account_ids.includes(a.id)))
    .map((a) => ({ value: String(a.id), label: a.name }));
  const money = (v: string | null) => (v && parseCents(v) !== null ? centsToString(parseCents(v)!) : v);

  return (
    <Modal opened={goal !== null} onClose={onClose} title={existing ? "Edit goal" : "New goal"}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <Stack>
          {error && (
            <Alert color="red" py="xs">
              {error}
            </Alert>
          )}
          <SegmentedControl
            value={f.kind}
            onChange={(k) => setF({ ...f, kind: k as GoalInput["kind"], name: f.name || (k === "EMERGENCY" ? "Emergency fund" : "") })}
            data={[
              { value: "TARGET", label: "Savings goal" },
              { value: "EMERGENCY", label: "Emergency fund" },
            ]}
          />
          <TextInput label="Name" required value={f.name} onChange={(e) => setF({ ...f, name: e.currentTarget.value })} placeholder="e.g. Car insurance, Hari Raya, Holiday" />
          {f.kind === "TARGET" ? (
            <Group grow>
              <TextInput
                label="Target amount"
                required
                value={f.target_amount ?? ""}
                onChange={(e) => setF({ ...f, target_amount: e.currentTarget.value })}
                onBlur={() => setF({ ...f, target_amount: money(f.target_amount) })}
              />
              <DateField label="By (optional)" value={f.target_date ?? ""} onChange={(v) => setF({ ...f, target_date: v || null })} />
            </Group>
          ) : (
            <NumberInput
              label="Months of spending to cover"
              min={1}
              max={24}
              value={f.emergency_months}
              onChange={(v) => setF({ ...f, emergency_months: Number(v) || 6 })}
              description="3 to 6 months is the usual advice; more if your income is irregular."
            />
          )}
          <MultiSelect
            label="Accounts that hold the money"
            data={assetOptions}
            value={f.account_ids.map(String)}
            onChange={(v) => setF({ ...f, account_ids: v.map(Number) })}
            placeholder={f.account_ids.length ? undefined : "None: I'll enter the amount saved"}
            searchable
          />
          {f.account_ids.length === 0 && (
            <TextInput
              label="Saved so far"
              value={f.saved_manual}
              onChange={(e) => setF({ ...f, saved_manual: e.currentTarget.value })}
              onBlur={() => setF({ ...f, saved_manual: money(f.saved_manual) ?? "0" })}
            />
          )}
          <Textarea label="Note" value={f.note ?? ""} onChange={(e) => setF({ ...f, note: e.currentTarget.value || null })} autosize minRows={1} />
          {existing && <Checkbox label="Archived" checked={f.is_archived} onChange={(e) => setF({ ...f, is_archived: e.currentTarget.checked })} />}
          <Group justify="space-between">
            {existing ? (
              <Button variant="subtle" color="red" onClick={() => window.confirm(`Delete the goal "${existing.name}"?`) && del.mutate()}>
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
