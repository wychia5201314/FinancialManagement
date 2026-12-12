import { ActionIcon, Anchor, Button, Card, Grid, Group, Progress, SimpleGrid, Stack, Table, Text, Title } from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { budgetApi } from "../api/budget";
import { controlApi } from "../api/control";
import { ledgerApi } from "../api/ledger";
import { kindOf } from "../accountKinds";
import { StatusLabel } from "../components/BudgetBits";
import { MarketToday } from "../components/MarketBits";
import { Money } from "../components/Money";
import { IncomeSpendingChart, NetWorthChart, SpendingBars, SplitBar, VIZ } from "../components/charts";
import { formatMoney, monthLabel, shiftMonth, todayMY } from "../lib";
import { GoalCard } from "./BudgetPage";

export function DashboardPage() {
  const current = todayMY().slice(0, 7);
  const [month, setMonth] = useState(current);
  const navigate = useNavigate();
  const summary = useQuery({ queryKey: ["summary", month], queryFn: () => ledgerApi.summary(month) });
  const dash = useQuery({ queryKey: ["dashboard", month], queryFn: () => budgetApi.dashboard(month), placeholderData: (p) => p });
  const s = summary.data;
  const d = dash.data;
  const trend = (d?.trend ?? []).map((t) => ({
    label: monthLabel(t.month, true),
    long: monthLabel(t.month),
    income: Number(t.income),
    expenses: Number(t.expenses),
    netWorth: Number(t.net_worth),
  }));
  const b = d?.budget;
  const used = b && Number(b.expense_available) > 0 ? (Number(b.expense_actual) / Number(b.expense_available)) * 100 : null;
  const split = d?.fifty_thirty_twenty;

  return (
    <Stack>
      <Group justify="space-between">
        <Title order={2}>Dashboard</Title>
        <Group gap="xs">
          <ActionIcon variant="default" onClick={() => setMonth(shiftMonth(month, -1))} aria-label="Previous month">
            ‹
          </ActionIcon>
          <Text fw={500} w={140} ta="center">
            {monthLabel(month)}
          </Text>
          <ActionIcon variant="default" onClick={() => setMonth(shiftMonth(month, 1))} aria-label="Next month" disabled={month >= current}>
            ›
          </ActionIcon>
        </Group>
      </Group>
      <SimpleGrid cols={{ base: 1, xs: 2, lg: 4 }}>
        <Tile title="Net worth" note={`At end of ${monthLabel(month)}`} value={s?.net_worth} />
        <Tile title="Income" note="This month" value={s?.income} />
        <Tile title="Spent" note="This month" value={s?.expenses} />
        <Card withBorder>
          <Text size="sm" c="dimmed">
            Savings rate
          </Text>
          <Text fz={28} fw={700}>
            {s?.savings_rate == null ? "–" : `${(s.savings_rate * 100).toFixed(1)}%`}
          </Text>
          <Text size="xs" c="dimmed">
            (Income − spent) ÷ income
          </Text>
        </Card>
      </SimpleGrid>

      {month === current && <MarketToday />}

      {d && b && (
        <SimpleGrid cols={{ base: 1, sm: 3 }}>
          <Card withBorder>
            <Group justify="space-between">
              <Text size="sm" c="dimmed">
                Budget this month
              </Text>
              <Anchor component={Link} to="/budget" size="xs">
                Open budget
              </Anchor>
            </Group>
            {used === null ? (
              <Text size="sm" c="dimmed" mt="xs">
                No budget set for {monthLabel(month)}.
              </Text>
            ) : (
              <>
                <Group gap={6} align="baseline">
                  <Money value={b.expense_actual} fz={22} fw={700} />
                  <Text size="sm" c="dimmed">
                    of {formatMoney(b.expense_available)}
                  </Text>
                </Group>
                <Progress mt={6} value={Math.min(used, 100)} color={used > 100 ? VIZ.critical : VIZ.series1} radius="xl" aria-label={`${used.toFixed(0)}% of budget spent`} />
                <Stack gap={2} mt={8}>
                  {b.watch.map((r) => (
                    <Group key={r.category_id} justify="space-between" wrap="nowrap">
                      <Text size="xs" truncate>
                        {r.name}
                      </Text>
                      <Group gap={6} wrap="nowrap">
                        <Text size="xs" fw={600}>
                          {r.pct?.toFixed(0)}%
                        </Text>
                        <StatusLabel status={r.status} />
                      </Group>
                    </Group>
                  ))}
                </Stack>
              </>
            )}
          </Card>
          <Card withBorder>
            <Text size="sm" c="dimmed">
              Emergency fund
            </Text>
            <Text fz={22} fw={700}>
              {d.emergency.months_covered === null ? "–" : `${d.emergency.months_covered.toFixed(1)} months`}
            </Text>
            <Text size="xs" c="dimmed">
              {formatMoney(d.emergency.liquid_assets)} in bank, cash, e-wallets and FDs, against{" "}
              {formatMoney(d.emergency.average_monthly_spending)} average monthly spending (last 6 months, excluding tax). Aim for 3–6
              months.
            </Text>
          </Card>
          <Card withBorder>
            <Text size="sm" c="dimmed" mb={6}>
              50/30/20 in {monthLabel(month)}
            </Text>
            {split && split.needs_pct !== null ? (
              <SplitBar
                parts={[
                  { label: "Needs", value: split.needs_pct ?? 0, color: VIZ.series1, target: 50 },
                  { label: "Wants", value: split.wants_pct ?? 0, color: VIZ.series2, target: 30 },
                  { label: "Saved", value: split.savings_pct ?? 0, color: VIZ.series3, target: 20 },
                ]}
              />
            ) : (
              <Text size="sm" c="dimmed">
                No income recorded this month.
              </Text>
            )}
          </Card>
        </SimpleGrid>
      )}

      <ComingUp />

      {d && (
        <Grid>
          <Grid.Col span={{ base: 12, md: 6 }}>
            <Card withBorder>
              <Text fw={600}>Income and spending by month</Text>
              <Text size="xs" c="dimmed" mb="xs">
                Last 12 months to {monthLabel(month)}. Transfers between your accounts are not counted.
              </Text>
              <IncomeSpendingChart data={trend} />
            </Card>
          </Grid.Col>
          <Grid.Col span={{ base: 12, md: 6 }}>
            <Card withBorder>
              <Text fw={600}>Net worth at each month end</Text>
              <Text size="xs" c="dimmed" mb="xs">
                Assets less loans and card balances, in RM.
              </Text>
              <NetWorthChart data={trend} />
            </Card>
          </Grid.Col>
          <Grid.Col span={{ base: 12, md: 6 }}>
            <Card withBorder>
              <Text fw={600}>Spending by category, {monthLabel(month)}</Text>
              <Text size="xs" c="dimmed" mb="xs">
                The black tick is the budget; ▲ marks a category over budget.
              </Text>
              {d.spending_by_category.length ? (
                <SpendingBars
                  data={d.spending_by_category.slice(0, 10).map((c) => ({ name: c.name, actual: Number(c.actual), budget: Number(c.budget) }))}
                  onSelect={() => navigate("/budget")}
                />
              ) : (
                <Text size="sm" c="dimmed">
                  No spending recorded.
                </Text>
              )}
            </Card>
          </Grid.Col>
          <Grid.Col span={{ base: 12, md: 6 }}>
            <Card withBorder h="100%">
              <Group justify="space-between" mb="xs">
                <Text fw={600}>Goals</Text>
                <Anchor component={Link} to="/budget" size="xs">
                  Manage goals
                </Anchor>
              </Group>
              {d.goals.length ? (
                <SimpleGrid cols={{ base: 1, xs: 2 }}>
                  {d.goals.slice(0, 4).map((g) => (
                    <GoalCard key={g.id} goal={g} compact />
                  ))}
                </SimpleGrid>
              ) : (
                <Text size="sm" c="dimmed">
                  No goals yet. Add an emergency fund on the Budget page.
                </Text>
              )}
            </Card>
          </Grid.Col>
        </Grid>
      )}

      <Card withBorder p={0}>
        <Group justify="space-between" p="md" pb="xs">
          <Text fw={600}>Account balances</Text>
          <Anchor component={Link} to="/accounts" size="sm">
            All accounts
          </Anchor>
        </Group>
        {s && s.accounts.length === 0 ? (
          <Stack align="center" p="xl">
            <Text c="dimmed">No accounts yet.</Text>
            <Button component={Link} to="/accounts">
              Add your first account
            </Button>
          </Stack>
        ) : (
          <Table highlightOnHover verticalSpacing="xs">
            <Table.Tbody>
              {s?.accounts.map((a) => (
                <Table.Tr key={a.id} onClick={() => navigate(`/accounts/${a.id}`)} style={{ cursor: "pointer" }}>
                  <Table.Td>
                    <Text size="sm" fw={500}>
                      {a.name}
                    </Text>
                  </Table.Td>
                  <Table.Td>
                    <Text size="sm" c="dimmed">
                      {kindOf(a.subtype)?.label}
                    </Text>
                  </Table.Td>
                  <Table.Td ta="right">
                    <Money value={a.balance} size="sm" fw={600} />
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        )}
      </Card>
    </Stack>
  );
}

function Tile({ title, note, value }: { title: string; note: string; value?: string }) {
  return (
    <Card withBorder>
      <Text size="sm" c="dimmed">
        {title}
      </Text>
      {value === undefined ? <Text fz={28}>…</Text> : <Money value={value} fz={28} fw={700} />}
      <Text size="xs" c="dimmed">
        {note}
      </Text>
    </Card>
  );
}

/** Scheduled bills and income due soon: record or skip the next one. */
function ComingUp() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["upcoming"], queryFn: () => controlApi.upcoming(14) });
  const act = useMutation({
    mutationFn: async ({ id, what }: { id: number; what: "post" | "skip" }): Promise<unknown> =>
      what === "post" ? controlApi.postSchedule(id) : controlApi.skipSchedule(id),
    onSuccess: () => qc.invalidateQueries(),
  });
  const rows = (q.data ?? []).filter((r) => !r.auto_post || r.status === "overdue").slice(0, 8);
  if (!rows.length) return null;
  return (
    <Card withBorder>
      <Group justify="space-between" mb="xs">
        <Text fw={600}>Coming up in the next 14 days</Text>
        <Anchor component={Link} to="/schedules" size="xs">
          All schedules
        </Anchor>
      </Group>
      <Table verticalSpacing={4}>
        <Table.Tbody>
          {rows.map((r) => (
            <Table.Tr key={`${r.id}-${r.date}`}>
              <Table.Td w={110}>
                <Text size="sm" c={r.status === "overdue" ? "red.7" : undefined} fw={r.status === "overdue" ? 600 : 400}>
                  {new Date(`${r.date}T00:00:00Z`).toLocaleDateString("en-MY", { day: "2-digit", month: "short", timeZone: "UTC" })}
                </Text>
              </Table.Td>
              <Table.Td>
                <Text size="sm">{r.name}</Text>
                <Text size="xs" c="dimmed">
                  {r.account} → {r.counterpart}
                  {r.status === "overdue" && " · overdue"}
                </Text>
              </Table.Td>
              <Table.Td ta="right">
                <Money value={r.amount} size="sm" />
              </Table.Td>
              <Table.Td w={150}>
                {r.is_next && r.status !== "upcoming" && (
                  <Group gap={4} justify="flex-end" wrap="nowrap">
                    <Button size="compact-xs" loading={act.isPending && act.variables?.id === r.id} onClick={() => act.mutate({ id: r.id, what: "post" })}>
                      Record
                    </Button>
                    <Button size="compact-xs" variant="default" onClick={() => act.mutate({ id: r.id, what: "skip" })}>
                      Skip
                    </Button>
                  </Group>
                )}
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Card>
  );
}
