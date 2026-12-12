import { Anchor, Badge, Button, Center, Group, Paper, Loader, Stack, Table, Text, TextInput, Title, Tooltip, UnstyledButton } from "@mantine/core";
import { useDebouncedValue, useMediaQuery } from "@mantine/hooks";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";

import { ledgerApi, type RegisterRow, type Txn } from "../api/ledger";
import { kindOf, registerLabels } from "../accountKinds";
import { AccountModal } from "../components/AccountModal";
import { DateField } from "../components/DateField";
import { Money } from "../components/Money";
import { TransactionForm } from "../components/TransactionForm";
import { formatAmount, formatDate } from "../lib";

const PAGE = 200;

export function RegisterPage() {
  const accountId = Number(useParams().accountId);
  const [search, setSearch] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [limit, setLimit] = useState(PAGE);
  const [editing, setEditing] = useState<Txn | null>(null);
  const [debounced] = useDebouncedValue(search, 300);
  const [editAccount, setEditAccount] = useState(false);
  // On a phone the entry form starts folded away, so the register is visible.
  const isPhone = useMediaQuery("(max-width: 48em)");
  const [formOpen, setFormOpen] = useState(false);
  const qc = useQueryClient();

  useEffect(() => {
    setEditing(null);
    setSearch("");
    setDateFrom("");
    setDateTo("");
    setLimit(PAGE);
  }, [accountId]);

  const accounts = useQuery({ queryKey: ["accounts"], queryFn: ledgerApi.accounts });
  const reg = useQuery({
    queryKey: ["register", accountId, debounced, dateFrom, dateTo, limit],
    queryFn: () => ledgerApi.register(accountId, { search: debounced, date_from: dateFrom, date_to: dateTo, limit }),
    placeholderData: keepPreviousData,
  });
  const toggleCleared = useMutation({
    mutationFn: (row: RegisterRow) => ledgerApi.setCleared(row.posting_id, row.cleared === "U" ? "C" : "U"),
    onSuccess: () => qc.invalidateQueries(),
  });

  if (!reg.data || !accounts.data)
    return (
      <Center py="xl">
        {reg.error ? <Text c="red">{(reg.error as Error).message}</Text> : <Loader />}
      </Center>
    );

  const account = reg.data.account;
  const labels = registerLabels(account);
  const filtered = !!(debounced || dateFrom || dateTo);

  return (
    <Stack>
      <AccountModal opened={editAccount} onClose={() => setEditAccount(false)} account={account} />
      <Group justify="space-between" align="flex-end">
        <div>
          <Text size="sm" c="dimmed">
            <Anchor component={Link} to="/accounts" size="sm">
              Accounts
            </Anchor> › {kindOf(account.subtype)?.label ?? account.subtype}
            {account.is_closed && " · closed"}
          </Text>
          <Group gap="xs">
            <Title order={2}>{account.name}</Title>
            <Button variant="subtle" size="xs" onClick={() => setEditAccount(true)}>
              Edit account
            </Button>
            {!account.is_closed && account.subtype !== "INVESTMENT" && (
              <Button variant="subtle" size="xs" component={Link} to={`/accounts/${account.id}/reconcile`}>
                Reconcile
              </Button>
            )}
          </Group>
        </div>
        <Group gap="xl">
          <div>
            <Text size="xs" c="dimmed" ta="right">
              Cleared balance
            </Text>
            <Money value={account.cleared_native} currency={account.currency} fz="lg" />
          </div>
          <div>
            <Text size="xs" c="dimmed" ta="right">
              {account.subtype === "INVESTMENT" || account.subtype === "PRS" ? "Cash + cost" : "Balance"}
            </Text>
            <Money value={account.balance_native} currency={account.currency} fz="xl" fw={700} />
          </div>
          {account.market_value !== account.balance && (
            <div>
              <Text size="xs" c="dimmed" ta="right">
                {account.currency !== "MYR" && account.subtype !== "INVESTMENT" ? "In ringgit today" : "Market value"}
              </Text>
              <Money value={account.market_value} fz="xl" fw={700} c="teal.8" />
            </div>
          )}
        </Group>
      </Group>

      {(!account.is_closed || editing) &&
        (isPhone && !formOpen && !editing ? (
          <Button onClick={() => setFormOpen(true)}>+ New transaction</Button>
        ) : (
          <TransactionForm
            account={account}
            accounts={accounts.data}
            editing={editing}
            onDone={() => {
              setEditing(null);
              setFormOpen(false);
            }}
          />
        ))}

      <Group>
        <TextInput
          placeholder="Search payee, memo, ref or amount"
          value={search}
          onChange={(e) => {
            setSearch(e.currentTarget.value);
            setLimit(PAGE);
          }}
          w={300}
          aria-label="Search"
        />
        <DateField value={dateFrom} onChange={setDateFrom} aria-label="From date" clearable w={150} />
        <Text c="dimmed">to</Text>
        <DateField value={dateTo} onChange={setDateTo} aria-label="To date" clearable w={150} />
        {filtered && (
          <Button
            variant="subtle"
            onClick={() => {
              setSearch("");
              setDateFrom("");
              setDateTo("");
            }}
          >
            Clear filters
          </Button>
        )}
        <Text size="sm" c="dimmed" ml="auto">
          {reg.data.total_rows} transaction{reg.data.total_rows === 1 ? "" : "s"}
        </Text>
      </Group>

      {isPhone ? (
        <Stack gap={6}>
          {reg.data.rows.map((r) => {
            const isVoid = r.txn.status === "VOID";
            const amt = Number(r.amount);
            return (
              <Paper
                key={r.posting_id}
                withBorder
                p="xs"
                onClick={() => {
                  setEditing(r.txn);
                  window.scrollTo({ top: 0, behavior: "smooth" });
                }}
                style={{ cursor: "pointer", opacity: isVoid ? 0.55 : 1 }}
                bg={editing?.id === r.txn.id ? "yellow.1" : undefined}
              >
                <Group justify="space-between" wrap="nowrap" gap="xs">
                  <Text size="sm" fw={500} truncate td={isVoid ? "line-through" : undefined}>
                    {r.txn.payee ?? "(no payee)"}
                  </Text>
                  <Text
                    size="sm"
                    fw={600}
                    c={amt < 0 ? "red.7" : "teal.8"}
                    td={isVoid ? "line-through" : undefined}
                    style={{ fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" }}
                  >
                    {amt < 0 ? "−" : "+"}
                    {formatAmount(Math.abs(amt))}
                  </Text>
                </Group>
                <Group justify="space-between" wrap="nowrap" gap="xs">
                  <Text size="xs" c="dimmed" truncate>
                    {formatDate(r.txn.date)} · {isVoid ? "Void" : r.counterpart}
                    {r.cleared !== "U" && ` · ${r.cleared}`}
                  </Text>
                  <Money value={r.balance} symbol={false} size="xs" c="dimmed" />
                </Group>
              </Paper>
            );
          })}
        </Stack>
      ) : (
      <Table.ScrollContainer minWidth={900}>
        <Table striped highlightOnHover stickyHeader verticalSpacing={6}>
          <Table.Thead>
            <Table.Tr>
              <Table.Th w={110}>Date</Table.Th>
              <Table.Th w={80}>Ref</Table.Th>
              <Table.Th>Payee / memo</Table.Th>
              <Table.Th>Category</Table.Th>
              <Table.Th w={36} ta="center">
                <Tooltip label="Cleared: click to toggle">
                  <span>C</span>
                </Tooltip>
              </Table.Th>
              <Table.Th w={120} ta="right">
                {labels.out}
              </Table.Th>
              <Table.Th w={120} ta="right">
                {labels.in}
              </Table.Th>
              <Table.Th w={130} ta="right">
                Balance
              </Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {reg.data.rows.map((r) => {
              const isVoid = r.txn.status === "VOID";
              const amt = Number(r.amount);
              const strike = isVoid ? { textDecoration: "line-through", opacity: 0.55 } : undefined;
              return (
                <Table.Tr
                  key={r.posting_id}
                  onClick={() => {
                    setEditing(r.txn);
                    window.scrollTo({ top: 0, behavior: "smooth" });
                  }}
                  style={{ cursor: "pointer" }}
                  bg={editing?.id === r.txn.id ? "yellow.1" : undefined}
                >
                  <Table.Td style={{ whiteSpace: "nowrap" }}>{formatDate(r.txn.date)}</Table.Td>
                  <Table.Td>{r.txn.reference}</Table.Td>
                  <Table.Td>
                    <Text size="sm" fw={500} style={strike} component="div">
                      {r.txn.payee ?? <Text span c="dimmed">(no payee)</Text>}
                      {!!r.txn.attachments && (
                        <Text span ml={6} size="xs" c="dimmed" title={`${r.txn.attachments} receipt(s)`} aria-label={`${r.txn.attachments} receipt(s)`}>
                          📎
                        </Text>
                      )}
                      {isVoid && (
                        <Badge ml="xs" size="xs" color="gray">
                          Void
                        </Badge>
                      )}
                    </Text>
                    {(r.txn.memo || r.txn.tags.length > 0) && (
                      <Text size="xs" c="dimmed" component="div">
                        {r.txn.memo}
                        {r.txn.tags.map((t) => (
                          <Badge key={t} ml={4} size="xs" variant="light">
                            {t}
                          </Badge>
                        ))}
                      </Text>
                    )}
                  </Table.Td>
                  <Table.Td>
                    <Text size="sm" c={r.counterpart === "Split" ? "teal" : undefined}>
                      {r.counterpart}
                    </Text>
                  </Table.Td>
                  <Table.Td ta="center" onClick={(e) => e.stopPropagation()}>
                    {r.cleared === "R" ? (
                      <Tooltip label="Reconciled">
                        <Text fw={700}>R</Text>
                      </Tooltip>
                    ) : (
                      <UnstyledButton
                        aria-label={r.cleared === "C" ? "Mark uncleared" : "Mark cleared"}
                        onClick={() => toggleCleared.mutate(r)}
                        c={r.cleared === "C" ? "teal" : "gray.4"}
                        fw={700}
                      >
                        {r.cleared === "C" ? "C" : "·"}
                      </UnstyledButton>
                    )}
                  </Table.Td>
                  <Table.Td ta="right" style={{ fontVariantNumeric: "tabular-nums", ...strike }}>
                    {amt < 0 ? formatAmount(-amt) : ""}
                  </Table.Td>
                  <Table.Td ta="right" style={{ fontVariantNumeric: "tabular-nums", ...strike }}>
                    {amt > 0 ? formatAmount(amt) : ""}
                  </Table.Td>
                  <Table.Td ta="right">
                    <Money value={r.balance} symbol={false} size="sm" />
                  </Table.Td>
                </Table.Tr>
              );
            })}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
      )}
      {reg.data.rows.length === 0 && (
        <Text c="dimmed" ta="center" py="lg">
          {filtered ? "No transactions match." : "No transactions yet. Record the first one above."}
        </Text>
      )}
      {reg.data.rows.length < reg.data.total_rows && (
        <Center>
          <Button variant="default" onClick={() => setLimit(limit + PAGE)} loading={reg.isFetching}>
            Show older transactions
          </Button>
        </Center>
      )}
    </Stack>
  );
}
