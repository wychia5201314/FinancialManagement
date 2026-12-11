import { Alert, Anchor, Badge, Button, Card, Center, Checkbox, Group, Loader, SimpleGrid, Stack, Table, Text, TextInput, Title } from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { controlApi, type Reconciliation } from "../api/control";
import { ledgerApi, type Account } from "../api/ledger";
import { DateField } from "../components/DateField";
import { Money } from "../components/Money";
import { VIZ } from "../components/charts";
import { centsToString, formatAmount, formatDate, parseCents, toCents, todayMY } from "../lib";

const num = { fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" } as const;

/** Check an account against a bank or card statement, Quicken-style. */
export function ReconcilePage() {
  const { accountId } = useParams();
  const id = Number(accountId);
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: ledgerApi.accounts });
  const hist = useQuery({ queryKey: ["recon-history", id], queryFn: () => controlApi.reconHistory(id) });
  const account = accounts.data?.find((a) => a.id === id);
  if (!account || !hist.data)
    return (
      <Center py="xl">
        <Loader />
      </Center>
    );
  return (
    <Stack>
      <div>
        <Anchor component={Link} to={`/accounts/${id}`} size="sm">
          ‹ {account.name}
        </Anchor>
        <Title order={2}>Reconcile {account.name}</Title>
      </div>
      {hist.data.in_progress_id ? <Session account={account} recId={hist.data.in_progress_id} /> : <Start account={account} lastDate={hist.data.history.find((h) => h.status === "FINISHED")?.statement_date ?? null} />}
      <History account={account} />
    </Stack>
  );
}

function Start({ account, lastDate }: { account: Account; lastDate: string | null }) {
  const qc = useQueryClient();
  const card = account.type === "LIABILITY";
  const [when, setWhen] = useState(todayMY());
  const [balance, setBalance] = useState("");
  const [error, setError] = useState<string | null>(null);
  const start = useMutation({
    mutationFn: () => {
      const c = parseCents(balance)!;
      // A card or loan statement shows what you owe; it is kept as a negative balance.
      return controlApi.startRecon(account.id, when, centsToString(card ? -Math.abs(c) : c));
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["recon-history", account.id] }),
    onError: (e: Error) => setError(e.message),
  });
  const ok = balance.trim() !== "" && parseCents(balance) !== null;
  return (
    <Card withBorder maw={640}>
      <Text fw={600}>Start from your statement</Text>
      <Text size="sm" c="dimmed" mb="sm">
        {lastDate ? `Last reconciled to the statement of ${formatDate(lastDate)}. ` : "Not reconciled yet. "}
        Enter the closing date and balance printed on the statement, then tick each transaction that appears on it.
      </Text>
      {error && (
        <Alert color="red" py="xs" mb="sm">
          {error}
        </Alert>
      )}
      <Group align="flex-end">
        <DateField label="Statement date" value={when} onChange={setWhen} w={170} />
        <TextInput
          label={card ? `Amount owed on the statement (${account.currency})` : `Closing balance (${account.currency})`}
          inputMode="decimal"
          value={balance}
          onChange={(e) => setBalance(e.currentTarget.value)}
          w={240}
          styles={{ input: { textAlign: "right" } }}
        />
        <Button disabled={!ok} loading={start.isPending} onClick={() => start.mutate()}>
          Start
        </Button>
      </Group>
    </Card>
  );
}

function Session({ account, recId }: { account: Account; recId: number }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const q = useQuery({ queryKey: ["recon", recId], queryFn: () => controlApi.recon(recId) });
  const [error, setError] = useState<string | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: ["recon", recId] });
  const toggle = useMutation({
    mutationFn: ({ pid, on }: { pid: number; on: boolean }) => ledgerApi.setCleared(pid, on ? "C" : "U"),
    onSuccess: refresh,
    onError: (e: Error) => setError(e.message),
  });
  const finish = useMutation({
    mutationFn: (adjust: boolean) => controlApi.finishRecon(recId, adjust),
    onSuccess: async () => {
      await qc.invalidateQueries();
      navigate(`/accounts/${account.id}`);
    },
    onError: (e: Error) => setError(e.message),
  });
  const cancel = useMutation({
    mutationFn: () => controlApi.cancelRecon(recId),
    onSuccess: () => qc.invalidateQueries(),
  });
  const r: Reconciliation | undefined = q.data;
  if (!r)
    return (
      <Center py="xl">
        <Loader />
      </Center>
    );
  const diff = toCents(r.difference);
  const upToStatement = r.rows.filter((x) => !x.after_statement && !x.cleared);
  const markAll = async () => {
    for (const x of upToStatement) await ledgerApi.setCleared(x.posting_id, "C");
    refresh();
  };
  // Cleared earlier (e.g. by Quicken) but after this statement: not on it.
  const afterTicked = r.rows.filter((x) => x.after_statement && x.cleared);
  const untickAfter = async () => {
    for (const x of afterTicked) await ledgerApi.setCleared(x.posting_id, "U");
    refresh();
  };
  const outs = r.rows.filter((x) => toCents(x.amount) < 0);
  const ins = r.rows.filter((x) => toCents(x.amount) > 0);
  const ticked = (rows: typeof r.rows) => rows.filter((x) => x.cleared).reduce((s, x) => s + toCents(x.amount), 0);
  return (
    <Stack>
      <SimpleGrid cols={{ base: 2, md: 4 }}>
        <Figure label={`Statement, ${formatDate(r.statement_date)}`} value={r.statement_balance} currency={r.currency} />
        <Figure label="Reconciled before" value={r.opening_balance} currency={r.currency} />
        <Figure label="Cleared balance" value={r.cleared_balance} currency={r.currency} />
        <Card withBorder>
          <Text size="sm" c="dimmed">
            Difference
          </Text>
          <Group gap={6}>
            <Text fz={22} fw={700} c={diff === 0 ? VIZ.good : VIZ.critical} aria-hidden>
              {diff === 0 ? "✓" : "▲"}
            </Text>
            <Money value={r.difference} fz={22} fw={700} currency={r.currency} />
          </Group>
          <Text size="xs" c="dimmed">
            {diff === 0 ? "Agrees with the statement" : "Statement less cleared balance"}
          </Text>
        </Card>
      </SimpleGrid>
      {error && (
        <Alert color="red" withCloseButton onClose={() => setError(null)}>
          {error}
        </Alert>
      )}
      <Group justify="space-between">
        <Group gap="xs">
          <Button variant="default" size="xs" disabled={!upToStatement.length} onClick={() => void markAll()}>
            Tick all up to {formatDate(r.statement_date)}
          </Button>
          {afterTicked.length > 0 && (
            <Button variant="default" size="xs" onClick={() => void untickAfter()}>
              Untick {afterTicked.length} after {formatDate(r.statement_date)}
            </Button>
          )}
        </Group>
        <Group>
          <Button variant="subtle" color="red" onClick={() => window.confirm("Cancel this reconciliation? Your ticks are kept as cleared.") && cancel.mutate()}>
            Cancel
          </Button>
          <Button variant="default" component={Link} to={`/accounts/${account.id}`}>
            Finish later
          </Button>
          {diff === 0 ? (
            <Button color="teal" loading={finish.isPending} onClick={() => finish.mutate(false)}>
              Finish: mark {r.rows.filter((x) => x.cleared).length} reconciled
            </Button>
          ) : (
            <Button
              color="orange"
              loading={finish.isPending}
              disabled={account.currency !== "MYR"}
              onClick={() =>
                window.confirm(`Record an adjustment of ${formatAmount(r.difference)} (to Uncategorised) so the account agrees with the statement?`) &&
                finish.mutate(true)
              }
            >
              Finish with an adjustment
            </Button>
          )}
        </Group>
      </Group>
      <SimpleGrid cols={{ base: 1, lg: 2 }}>
        {[
          { title: account.type === "LIABILITY" ? "Charges" : "Payments and withdrawals", rows: outs },
          { title: account.type === "LIABILITY" ? "Payments and refunds" : "Deposits", rows: ins },
        ].map((block) => (
          <Card withBorder p={0} key={block.title}>
            <Group justify="space-between" p="sm">
              <Text fw={600}>{block.title}</Text>
              <Text size="sm" c="dimmed" style={num}>
                ticked {formatAmount(centsToString(Math.abs(ticked(block.rows))))}
              </Text>
            </Group>
            <Table verticalSpacing={3} highlightOnHover>
              <Table.Tbody>
                {block.rows.map((x) => (
                  <Table.Tr key={x.posting_id} opacity={x.after_statement && !x.cleared ? 0.5 : 1} style={{ cursor: "pointer" }} onClick={() => toggle.mutate({ pid: x.posting_id, on: !x.cleared })}>
                    <Table.Td w={36}>
                      <Checkbox checked={x.cleared} readOnly aria-label={`Cleared: ${x.payee ?? ""} ${x.amount} on ${x.date}`} />
                    </Table.Td>
                    <Table.Td w={100} style={num}>
                      <Text size="sm">{formatDate(x.date)}</Text>
                    </Table.Td>
                    <Table.Td>
                      <Text size="sm">{x.payee ?? x.memo ?? ""}</Text>
                      <Text size="xs" c="dimmed">
                        {[x.reference, x.counterpart].filter(Boolean).join(" · ")}
                        {x.after_statement && " · after the statement date"}
                      </Text>
                    </Table.Td>
                    <Table.Td ta="right" style={num}>
                      {formatAmount(x.amount.replace("-", ""))}
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
            {block.rows.length === 0 && (
              <Text c="dimmed" ta="center" py="sm" size="sm">
                Nothing left to reconcile.
              </Text>
            )}
          </Card>
        ))}
      </SimpleGrid>
    </Stack>
  );
}

function Figure({ label, value, currency }: { label: string; value: string; currency: string }) {
  return (
    <Card withBorder>
      <Text size="sm" c="dimmed">
        {label}
      </Text>
      <Money value={value} fz={22} fw={700} currency={currency} />
    </Card>
  );
}

function History({ account }: { account: Account }) {
  const qc = useQueryClient();
  const hist = useQuery({ queryKey: ["recon-history", account.id], queryFn: () => controlApi.reconHistory(account.id) });
  const [error, setError] = useState<string | null>(null);
  const undo = useMutation({
    mutationFn: () => controlApi.undoLastRecon(account.id),
    onSuccess: () => qc.invalidateQueries(),
    onError: (e: Error) => setError(e.message),
  });
  const rows = (hist.data?.history ?? []).filter((h) => h.status !== "IN_PROGRESS");
  if (!rows.length) return null;
  return (
    <Card withBorder p={0} maw={760}>
      <Group justify="space-between" p="sm">
        <Text fw={600}>Earlier reconciliations</Text>
        <Button size="xs" variant="default" color="red" loading={undo.isPending} onClick={() => window.confirm("Undo the last reconciliation? Its transactions go back to cleared.") && undo.mutate()}>
          Undo the last one
        </Button>
      </Group>
      {error && (
        <Alert color="red" mx="sm" mb="sm" py="xs">
          {error}
        </Alert>
      )}
      <Table verticalSpacing={3}>
        <Table.Thead>
          <Table.Tr>
            <Table.Th>Statement</Table.Th>
            <Table.Th ta="right">Balance</Table.Th>
            <Table.Th ta="right">Transactions</Table.Th>
            <Table.Th>Finished</Table.Th>
            <Table.Th />
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {rows.map((h) => (
            <Table.Tr key={h.id} opacity={h.status === "UNDONE" ? 0.5 : 1}>
              <Table.Td>{formatDate(h.statement_date)}</Table.Td>
              <Table.Td ta="right" style={num}>
                {formatAmount(h.statement_balance)}
              </Table.Td>
              <Table.Td ta="right">{h.postings}</Table.Td>
              <Table.Td>
                <Text size="xs" c="dimmed">
                  {h.finished_at ? new Date(h.finished_at).toLocaleString("en-MY", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kuala_Lumpur" }) : ""}
                </Text>
              </Table.Td>
              <Table.Td>
                {h.status === "UNDONE" && <Badge color="gray">undone</Badge>}
                {h.adjustment_txn_id && <Badge color="orange" variant="light">adjusted</Badge>}
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Card>
  );
}
