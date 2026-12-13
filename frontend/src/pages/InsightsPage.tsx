import { ActionIcon, Alert, Badge, Card, Group, SimpleGrid, Stack, Table, Tabs, Text, Title } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { insightsApi, type Change, type Subscription } from "../api/insights";
import { formatDate, formatMoney, monthLabel, shiftMonth, todayMY } from "../lib";

const num = { fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" } as const;
const FREQ: Record<Subscription["frequency"], string> = {
  WEEKLY: "Weekly",
  MONTHLY: "Monthly",
  QUARTERLY: "Quarterly",
  HALF_YEARLY: "Every 6 months",
  YEARLY: "Yearly",
};

export function InsightsPage() {
  return (
    <Stack>
      <Title order={2}>Insights</Title>
      <Tabs defaultValue="subs" keepMounted={false}>
        <Tabs.List>
          <Tabs.Tab value="subs">Subscriptions & bills</Tabs.Tab>
          <Tabs.Tab value="changes">Spending changes</Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value="subs" pt="md">
          <Subscriptions />
        </Tabs.Panel>
        <Tabs.Panel value="changes" pt="md">
          <Changes />
        </Tabs.Panel>
      </Tabs>
    </Stack>
  );
}

function Subscriptions() {
  const q = useQuery({ queryKey: ["subscriptions"], queryFn: insightsApi.subscriptions });
  const s = q.data;
  if (!s) return <Text c="dimmed">Looking through your history…</Text>;
  const active = s.items.filter((x) => x.status === "active");
  const stopped = s.items.filter((x) => x.status === "stopped");
  return (
    <Stack>
      <Text size="sm" c="dimmed" maw={760}>
        Charges that repeat at a steady interval, found in your transactions: subscriptions, insurance, utilities and other bills. Check the
        ones you no longer use, and the ones that went up.
      </Text>
      <SimpleGrid cols={{ base: 1, sm: 3 }}>
        <Card withBorder>
          <Text size="sm" c="dimmed">
            Recurring charges
          </Text>
          <Text fz={24} fw={700} style={num}>
            {formatMoney(s.monthly_total)} <Text span size="sm" c="dimmed">a month</Text>
          </Text>
          <Text size="xs" c="dimmed">
            {formatMoney(s.yearly_total)} a year, {active.length} active
          </Text>
        </Card>
        <Card withBorder>
          <Text size="sm" c="dimmed">
            Price rises
          </Text>
          <Text fz={24} fw={700} c={s.price_rises ? "orange.8" : undefined}>
            {s.price_rises}
          </Text>
          <Text size="xs" c="dimmed">
            The latest charge is higher than before
          </Text>
        </Card>
        <Card withBorder>
          <Text size="sm" c="dimmed">
            Due in the next 7 days
          </Text>
          <Text fz={24} fw={700}>
            {s.due_soon.length}
          </Text>
          <Text size="xs" c="dimmed" truncate>
            {s.due_soon.map((x) => x.payee).join(", ") || "Nothing"}
          </Text>
        </Card>
      </SimpleGrid>
      <SubTable items={active} />
      {stopped.length > 0 && (
        <>
          <Text fw={600} mt="sm">
            Seem to have stopped
          </Text>
          <Text size="xs" c="dimmed">
            No charge when the next one was expected: cancelled, moved to another card, or paid another way.
          </Text>
          <SubTable items={stopped} muted />
        </>
      )}
    </Stack>
  );
}

function SubTable({ items, muted = false }: { items: Subscription[]; muted?: boolean }) {
  if (items.length === 0) return <Alert color="gray">No regular charges found yet: they show up after three of them.</Alert>;
  return (
    <Card withBorder p={0}>
      <Table verticalSpacing={5} highlightOnHover>
        <Table.Thead>
          <Table.Tr>
            <Table.Th>Paid to</Table.Th>
            <Table.Th>How often</Table.Th>
            <Table.Th ta="right">Amount</Table.Th>
            <Table.Th ta="right">A year</Table.Th>
            <Table.Th>{muted ? "Last" : "Next"}</Table.Th>
            <Table.Th />
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody style={muted ? { opacity: 0.7 } : undefined}>
          {items.map((x) => (
            <Table.Tr key={`${x.payee_id}-${x.category_id}`}>
              <Table.Td>
                <Text size="sm" fw={500}>
                  {x.payee}
                </Text>
                <Text size="xs" c="dimmed">
                  {x.category} · {x.times} times since {formatDate(x.first_date)}
                </Text>
              </Table.Td>
              <Table.Td>{FREQ[x.frequency]}</Table.Td>
              <Table.Td ta="right" style={num}>
                {x.varies && (
                  <Text span size="xs" c="dimmed">
                    about{" "}
                  </Text>
                )}
                {formatMoney(x.typical)}
              </Table.Td>
              <Table.Td ta="right" style={num}>
                {formatMoney(x.yearly_cost)}
              </Table.Td>
              <Table.Td style={num}>
                {formatDate(muted ? x.last_date : x.next_date)}
                {!muted && x.overdue && (
                  <Text span size="xs" c="orange.8" title="Expected by now but not recorded yet">
                    {" "}
                    not seen yet
                  </Text>
                )}
              </Table.Td>
              <Table.Td>
                <Group gap={4}>
                  {x.price_rise && (
                    <Badge color="orange" variant="light" title={`From ${formatMoney(x.price_rise.from)} to ${formatMoney(x.price_rise.to)}`}>
                      ▲ {x.price_rise.pct}%
                    </Badge>
                  )}
                  {x.varies && (
                    <Badge color="gray" variant="light">
                      Varies
                    </Badge>
                  )}
                  {x.new && (
                    <Badge color="blue" variant="light">
                      New
                    </Badge>
                  )}
                  {x.scheduled && (
                    <Badge color="teal" variant="light">
                      Scheduled
                    </Badge>
                  )}
                </Group>
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Card>
  );
}

function Changes() {
  const current = todayMY().slice(0, 7);
  const [month, setMonth] = useState(current);
  const q = useQuery({ queryKey: ["spending-changes", month], queryFn: () => insightsApi.spending(month), placeholderData: (p) => p });
  const r = q.data;
  const diff = r ? Number(r.total) - Number(r.usual_total) : 0;
  return (
    <Stack style={{ opacity: q.isPlaceholderData ? 0.6 : 1 }}>
      <Group justify="space-between">
        <Text size="sm" c="dimmed" maw={640}>
          {monthLabel(month)} against the average of the three months before it.
          {r?.partial && " This month isn't over yet, so totals are so far."}
        </Text>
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
      {r && (
        <>
          <Card withBorder>
            <Group gap="xl">
              <div>
                <Text size="sm" c="dimmed">
                  Spent{r.partial ? " so far" : ""}
                </Text>
                <Text fz={24} fw={700} style={num}>
                  {formatMoney(r.total)}
                </Text>
              </div>
              <div>
                <Text size="sm" c="dimmed">
                  Usual month
                </Text>
                <Text fz={24} fw={700} style={num}>
                  {formatMoney(r.usual_total)}
                </Text>
              </div>
              <Text size="sm" c={diff > 0 ? "red.7" : "teal.8"} fw={600}>
                {diff > 0 ? "▲" : "▼"} {formatMoney(Math.abs(diff).toFixed(2))} {diff > 0 ? "more" : "less"} than usual
              </Text>
            </Group>
          </Card>
          <SimpleGrid cols={{ base: 1, md: 2 }}>
            <ChangeList title="By category" rows={r.categories} />
            <ChangeList title="By payee" rows={r.payees} />
          </SimpleGrid>
          <SimpleGrid cols={{ base: 1, md: 2 }}>
            <Card withBorder>
              <Text fw={600} mb="xs">
                Unusually large
              </Text>
              {r.unusual.length === 0 ? (
                <Text size="sm" c="dimmed">
                  Nothing out of the ordinary.
                </Text>
              ) : (
                r.unusual.map((u) => (
                  <Group key={u.txn_id} justify="space-between" wrap="nowrap">
                    <Text size="sm" truncate>
                      {formatDate(u.date)} · {u.payee}
                    </Text>
                    <Text size="sm" style={num}>
                      <b>{formatMoney(u.amount)}</b>{" "}
                      <Text span size="xs" c="dimmed">
                        usually {formatMoney(u.usual)}
                      </Text>
                    </Text>
                  </Group>
                ))
              )}
            </Card>
            <Card withBorder>
              <Text fw={600} mb="xs">
                New places this month
              </Text>
              {r.new_payees.length === 0 ? (
                <Text size="sm" c="dimmed">
                  None.
                </Text>
              ) : (
                r.new_payees.map((p) => (
                  <Group key={p.name} justify="space-between">
                    <Text size="sm">{p.name}</Text>
                    <Text size="sm" style={num}>
                      {formatMoney(p.amount)}
                    </Text>
                  </Group>
                ))
              )}
            </Card>
          </SimpleGrid>
        </>
      )}
    </Stack>
  );
}

function ChangeList({ title, rows }: { title: string; rows: Change[] }) {
  return (
    <Card withBorder>
      <Text fw={600} mb="xs">
        {title}
      </Text>
      {rows.length === 0 ? (
        <Text size="sm" c="dimmed">
          About the same as usual.
        </Text>
      ) : (
        <Table verticalSpacing={3} fz="sm">
          <Table.Thead>
            <Table.Tr>
              <Table.Th />
              <Table.Th ta="right">This month</Table.Th>
              <Table.Th ta="right">Usual</Table.Th>
              <Table.Th ta="right">Change</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {rows.map((c) => {
              const up = Number(c.change) > 0;
              return (
                <Table.Tr key={c.name}>
                  <Table.Td>{c.name}</Table.Td>
                  <Table.Td ta="right" style={num}>
                    {formatMoney(c.this_month)}
                  </Table.Td>
                  <Table.Td ta="right" style={num} c="dimmed">
                    {formatMoney(c.usual)}
                  </Table.Td>
                  <Table.Td ta="right" style={num} c={up ? "red.7" : "teal.8"}>
                    {up ? "▲ +" : "▼ "}
                    {formatMoney(c.change)}
                  </Table.Td>
                </Table.Tr>
              );
            })}
          </Table.Tbody>
        </Table>
      )}
    </Card>
  );
}
