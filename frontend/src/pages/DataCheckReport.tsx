import { Alert, Anchor, Badge, Card, Center, Group, Loader, Stack, Table, Text } from "@mantine/core";
import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Link } from "react-router-dom";

import { controlApi } from "../api/control";
import { VIZ } from "../components/charts";
import { formatAmount, formatDate, formatMoney } from "../lib";
import { ReportHeader } from "./ReportsPage";

/** Integrity checks: the things an accountant looks at before trusting the books. */
export function DataCheckReport() {
  const q = useQuery({ queryKey: ["data-check"], queryFn: controlApi.dataCheck });
  const d = q.data;
  if (!d)
    return (
      <Center py="xl">
        <Loader />
      </Center>
    );
  return (
    <Stack>
      <ReportHeader title="Data check" subtitle={`As of ${formatDate(d.as_of)}${d.lock_date ? ` · books locked to ${formatDate(d.lock_date)}` : ""}`} />
      <Alert color={d.issues ? "orange" : "green"} title={d.issues ? `${d.issues} thing${d.issues === 1 ? "" : "s"} to look at` : "Everything checks out"}>
        {d.issues
          ? "Each section below says what was found and links to where to fix it."
          : "Every transaction balances, nothing is uncategorised this year, no duplicates were spotted and every account was reconciled recently."}
      </Alert>
      {d.backup && (
        <Check ok={d.backup.ok} title="Backups are running" detail={d.backup.ok ? `Last backup ${d.backup.hours_ago} hours ago, with an encrypted off-site copy.` : "Backups protect ten years of records; this needs attention."}>
          <Text size="sm">{d.backup.problem}</Text>
          {d.backup.message && (
            <Text size="xs" c="dimmed">
              {d.backup.message}
            </Text>
          )}
        </Check>
      )}
      <Check ok={!d.unbalanced.length} title="Every transaction balances" detail="Debits equal credits in every transaction (the database enforces this; this re-checks it).">
        {d.unbalanced.map((u) => (
          <Text key={u.txn_id} size="sm">
            Transaction {u.txn_id} on {formatDate(u.date)}: off by {u.sum}, {u.postings} line(s)
          </Text>
        ))}
      </Check>
      <Check
        ok={!d.uncategorised.count_last_year}
        title="Uncategorised transactions"
        detail={`${d.uncategorised.count_last_year} in the last 12 months (${formatMoney(d.uncategorised.total_last_year)}), ${d.uncategorised.count} in all. Give them a category so reports and tax reliefs are right.`}
      >
        <Table fz="sm" verticalSpacing={2}>
          <Table.Tbody>
            {d.uncategorised.recent.map((u) => (
              <Table.Tr key={u.txn_id}>
                <Table.Td w={110}>{formatDate(u.date)}</Table.Td>
                <Table.Td>{u.payee}</Table.Td>
                <Table.Td>{u.account_id ? <Anchor component={Link} to={`/accounts/${u.account_id}`} size="sm">{u.account}</Anchor> : null}</Table.Td>
                <Table.Td ta="right">{formatAmount(u.amount)}</Table.Td>
                <Table.Td c="dimmed">{u.kind}</Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Check>
      <Check ok={!d.duplicates.length} title="Possible duplicates" detail="The same account, date, amount and payee more than once. Often a statement imported twice, or entered by hand and imported.">
        <Table fz="sm" verticalSpacing={2}>
          <Table.Tbody>
            {d.duplicates.map((x) => (
              <Table.Tr key={x.txn_ids.join("-")}>
                <Table.Td w={110}>{formatDate(x.date)}</Table.Td>
                <Table.Td>
                  <Anchor component={Link} to={`/accounts/${x.account_id}`} size="sm">
                    {x.account}
                  </Anchor>
                </Table.Td>
                <Table.Td>{x.payee}</Table.Td>
                <Table.Td ta="right">{formatAmount(x.amount)}</Table.Td>
                <Table.Td>
                  <Badge variant="light" color="orange">
                    {x.count}×
                  </Badge>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Check>
      <Check ok={!d.reconciliation.length} title="Reconciled in the last 60 days" detail="Accounts with unreconciled transactions and no statement checked in the last 60 days.">
        <Table fz="sm" verticalSpacing={2}>
          <Table.Tbody>
            {d.reconciliation.map((x) => (
              <Table.Tr key={x.account_id}>
                <Table.Td>{x.account}</Table.Td>
                <Table.Td c="dimmed">{x.last_reconciled ? `last ${formatDate(x.last_reconciled)}` : "never reconciled"}</Table.Td>
                <Table.Td ta="right">{x.unreconciled} open</Table.Td>
                <Table.Td>
                  <Anchor component={Link} to={`/accounts/${x.account_id}/reconcile`} size="sm">
                    Reconcile
                  </Anchor>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Check>
      <Check
        ok={!d.rates.length && !d.prices.length}
        title="Exchange rates and prices are recent"
        detail="Foreign-currency accounts and holdings are valued with the latest rate and price; older than a month and the values are stale."
      >
        {d.rates.map((r) => (
          <Text size="sm" key={r.currency}>
            {r.currency}: {r.last_rate ? `last rate ${formatDate(r.last_rate)}` : "no rate yet"}
          </Text>
        ))}
        {d.prices.map((p) => (
          <Text size="sm" key={p.security_id}>
            {p.symbol}: {p.last_price ? `last price ${formatDate(p.last_price)}` : "no price yet"}
          </Text>
        ))}
        {(d.rates.length > 0 || d.prices.length > 0) && (
          <Anchor component={Link} to="/investments" size="sm">
            Update on the Investments page
          </Anchor>
        )}
      </Check>
      <Check ok={!d.negative_cash.length} title="No investment account short of cash" detail="Cash below zero usually means a transfer in was not recorded.">
        {d.negative_cash.map((x) => (
          <Text size="sm" key={x.account_id}>
            {x.account}: cash {x.currency} {formatAmount(x.cash)}
          </Text>
        ))}
      </Check>
      <Check ok={!d.future.length} title="No dates far in the future" detail="More than 60 days ahead: usually a slip in the year.">
        {d.future.map((x) => (
          <Text size="sm" key={x.txn_id}>
            Transaction {x.txn_id} dated {formatDate(x.date)}
          </Text>
        ))}
      </Check>
    </Stack>
  );
}

function Check({ ok, title, detail, children }: { ok: boolean; title: string; detail: string; children?: ReactNode }) {
  return (
    <Card withBorder>
      <Group gap={8} wrap="nowrap" align="flex-start">
        <Text fw={700} c={ok ? VIZ.good : VIZ.warning} aria-hidden>
          {ok ? "✓" : "●"}
        </Text>
        <div style={{ flex: 1 }}>
          <Text fw={600}>
            {title} <Text span size="xs" c="dimmed" fw={400}>{ok ? "OK" : "needs a look"}</Text>
          </Text>
          <Text size="xs" c="dimmed" mb={ok ? 0 : 6}>
            {detail}
          </Text>
          {!ok && children}
        </div>
      </Group>
    </Card>
  );
}
