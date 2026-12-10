import { ActionIcon, Anchor, Button, Card, Group, SimpleGrid, Stack, Table, Text, Title } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { ledgerApi } from "../api/ledger";
import { kindOf } from "../accountKinds";
import { Money } from "../components/Money";
import { todayMY } from "../lib";

function shiftMonth(month: string, by: number): string {
  const [y, m] = month.split("-").map(Number);
  const d = new Date(Date.UTC(y, m - 1 + by, 1));
  return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}`;
}

function monthLabel(month: string): string {
  const [y, m] = month.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, 1)).toLocaleDateString("en-MY", { month: "long", year: "numeric", timeZone: "UTC" });
}

export function DashboardPage() {
  const current = todayMY().slice(0, 7);
  const [month, setMonth] = useState(current);
  const navigate = useNavigate();
  const summary = useQuery({ queryKey: ["summary", month], queryFn: () => ledgerApi.summary(month) });
  const s = summary.data;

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
