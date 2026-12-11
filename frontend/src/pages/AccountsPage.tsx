import { Anchor, Button, Card, Group, Stack, Switch, Table, Text, Title } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import { ledgerApi, type Account } from "../api/ledger";
import { KIND_GROUPS, isMoneyAccount, kindOf } from "../accountKinds";
import { AccountModal } from "../components/AccountModal";
import { Money } from "../components/Money";
import { centsToString, toCents } from "../lib";

// Totals use today's value: investments at market, foreign balances at today's rate.
const sum = (xs: Account[]) => centsToString(xs.reduce((s, a) => s + toCents(a.market_value), 0));

export function AccountsPage() {
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: ledgerApi.accounts });
  const [showClosed, setShowClosed] = useState(false);
  const [adding, setAdding] = useState(false);

  const money = (accounts.data ?? []).filter(isMoneyAccount);
  const visible = money.filter((a) => showClosed || !a.is_closed);
  const assets = money.filter((a) => a.type === "ASSET");
  const liabilities = money.filter((a) => a.type === "LIABILITY");

  return (
    <Stack>
      <AccountModal opened={adding} onClose={() => setAdding(false)} />
      <Group justify="space-between">
        <Title order={2}>Accounts</Title>
        <Group>
          <Switch label="Show closed" checked={showClosed} onChange={(e) => setShowClosed(e.currentTarget.checked)} />
          <Button onClick={() => setAdding(true)}>Add account</Button>
        </Group>
      </Group>

      <Group grow>
        <Card withBorder>
          <Text size="sm" c="dimmed">
            Assets
          </Text>
          <Money value={sum(assets)} fz="xl" fw={700} />
        </Card>
        <Card withBorder>
          <Text size="sm" c="dimmed">
            Liabilities
          </Text>
          <Money value={sum(liabilities)} fz="xl" fw={700} />
        </Card>
        <Card withBorder>
          <Text size="sm" c="dimmed">
            Net worth
          </Text>
          <Money value={sum(money)} fz="xl" fw={700} />
        </Card>
      </Group>

      {accounts.isSuccess && money.length === 0 && (
        <Card withBorder p="xl">
          <Stack align="center">
            <Text>No accounts yet. Start with your main bank account, then add cards, e-wallets and EPF.</Text>
            <Button onClick={() => setAdding(true)}>Add your first account</Button>
          </Stack>
        </Card>
      )}

      {KIND_GROUPS.map((g) => {
        const rows = visible.filter((a) => kindOf(a.subtype)?.group === g.group);
        if (rows.length === 0) return null;
        return (
          <Card withBorder key={g.group} p={0}>
            <Table verticalSpacing="sm" horizontalSpacing="md" highlightOnHover layout="fixed">
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>{g.group}</Table.Th>
                  <Table.Th visibleFrom="sm" w="30%">
                    Kind
                  </Table.Th>
                  <Table.Th ta="right" visibleFrom="sm" w="18%">
                    Cleared
                  </Table.Th>
                  <Table.Th ta="right" w="20%">
                    Balance
                  </Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {rows.map((a) => (
                  <Table.Tr key={a.id} opacity={a.is_closed ? 0.5 : 1}>
                    <Table.Td>
                      <Anchor component={Link} to={`/accounts/${a.id}`} fw={500}>
                        {a.name}
                      </Anchor>
                      {a.is_closed && (
                        <Text span size="xs" c="dimmed" ml="xs">
                          closed
                        </Text>
                      )}
                    </Table.Td>
                    <Table.Td visibleFrom="sm">
                      <Text size="sm" c="dimmed">
                        {kindOf(a.subtype)?.label}
                      </Text>
                    </Table.Td>
                    <Table.Td ta="right" visibleFrom="sm">
                      <Money value={a.cleared_native} currency={a.currency} size="sm" c="dimmed" />
                    </Table.Td>
                    <Table.Td ta="right">
                      <Money value={a.market_value} fw={600} />
                      {a.currency !== "MYR" && (
                        <Text size="xs" c="dimmed">
                          <Money value={a.balance_native} currency={a.currency} size="xs" c="dimmed" />
                        </Text>
                      )}
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
              <Table.Tfoot>
                <Table.Tr>
                  <Table.Th>Total</Table.Th>
                  <Table.Th visibleFrom="sm" />
                  <Table.Th visibleFrom="sm" />
                  <Table.Th ta="right">
                    <Money value={sum(rows)} fw={700} />
                  </Table.Th>
                </Table.Tr>
              </Table.Tfoot>
            </Table>
          </Card>
        );
      })}
    </Stack>
  );
}
