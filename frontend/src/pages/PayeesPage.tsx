import { ActionIcon, Button, Card, Checkbox, Group, Select, Stack, Table, Text, TextInput, Title, Tooltip } from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { ledgerApi, type Payee } from "../api/ledger";
import { categoryOptions } from "../components/categoryOptions";

export function PayeesPage() {
  const qc = useQueryClient();
  const payees = useQuery({ queryKey: ["payees"], queryFn: ledgerApi.payees });
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: ledgerApi.accounts });
  const [filter, setFilter] = useState("");
  const [error, setError] = useState<string | null>(null);
  const update = useMutation({
    mutationFn: ({ id, body }: { id: number; body: { name?: string; default_account_id?: number | null } }) => ledgerApi.updatePayee(id, body),
    onSuccess: () => qc.invalidateQueries(),
    onError: (e: Error) => setError(e.message),
  });
  const [selected, setSelected] = useState<number[]>([]);
  const [target, setTarget] = useState<string | null>(null);
  const merge = useMutation({
    mutationFn: () => ledgerApi.mergePayees(selected, Number(target)),
    onSuccess: async () => {
      setSelected([]);
      setTarget(null);
      setError(null);
      await qc.invalidateQueries();
    },
    onError: (e: Error) => setError(e.message),
  });
  const cleanUp = useMutation({
    mutationFn: ledgerApi.deleteUnusedPayees,
    onSuccess: () => qc.invalidateQueries(),
    onError: (e: Error) => setError(e.message),
  });
  const unused = (payees.data ?? []).filter((p) => p.txn_count === 0).length;
  // Only categories make sense as a payee's default.
  const options = categoryOptions((accounts.data ?? []).filter((a) => a.type === "EXPENSE" || a.type === "INCOME"));
  const rows = (payees.data ?? []).filter((p) => p.name.toLowerCase().includes(filter.toLowerCase()));

  return (
    <Stack maw={900}>
      <Title order={2}>Payees</Title>
      <Text size="sm" c="dimmed">
        Payees are added as you record transactions. A payee's default category is filled in for you when you pick that payee. Tick
        two or more spellings of the same payee to merge them.
      </Text>
      {error && (
        <Text c="red" size="sm">
          {error}
        </Text>
      )}
      <Group justify="space-between" align="flex-end">
        <TextInput placeholder="Filter payees" value={filter} onChange={(e) => setFilter(e.currentTarget.value)} w={300} aria-label="Filter payees" />
        <Button variant="default" size="xs" disabled={!unused} loading={cleanUp.isPending} onClick={() => cleanUp.mutate()}>
          Remove {unused || ""} unused payee{unused === 1 ? "" : "s"}
        </Button>
      </Group>
      {selected.length > 1 && (
        <Card withBorder bg="blue.0" py="xs">
          <Group>
            <Text size="sm">Merge {selected.length} payees into</Text>
            <Select
              size="xs"
              data={(payees.data ?? []).filter((p) => selected.includes(p.id)).map((p) => ({ value: String(p.id), label: p.name }))}
              value={target}
              onChange={setTarget}
              placeholder="Keep which name?"
              aria-label="Payee to keep"
              w={240}
            />
            <Button size="xs" disabled={!target} loading={merge.isPending} onClick={() => merge.mutate()}>
              Merge
            </Button>
            <Button size="xs" variant="subtle" onClick={() => setSelected([])}>
              Clear selection
            </Button>
          </Group>
        </Card>
      )}
      <Card withBorder p={0}>
        <Table verticalSpacing={6}>
          <Table.Thead>
            <Table.Tr>
              <Table.Th w={40} />
              <Table.Th>Payee</Table.Th>
              <Table.Th>Default category</Table.Th>
              <Table.Th ta="right">Transactions</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {rows.map((p) => (
              <PayeeRow
                key={p.id}
                payee={p}
                options={options}
                selected={selected.includes(p.id)}
                onSelect={(on) => setSelected((ids) => (on ? [...ids, p.id] : ids.filter((x) => x !== p.id)))}
                onSave={(body) => update.mutate({ id: p.id, body })}
              />
            ))}
          </Table.Tbody>
        </Table>
        {payees.isSuccess && rows.length === 0 && (
          <Text c="dimmed" ta="center" py="md">
            No payees yet.
          </Text>
        )}
      </Card>
    </Stack>
  );
}

function PayeeRow({
  payee,
  options,
  selected,
  onSelect,
  onSave,
}: {
  payee: Payee;
  options: ReturnType<typeof categoryOptions>;
  selected: boolean;
  onSelect: (on: boolean) => void;
  onSave: (body: { name?: string; default_account_id?: number | null }) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(payee.name);
  return (
    <Table.Tr bg={selected ? "blue.0" : undefined}>
      <Table.Td>
        <Checkbox checked={selected} onChange={(e) => onSelect(e.currentTarget.checked)} aria-label={`Select ${payee.name}`} />
      </Table.Td>
      <Table.Td>
        {editing ? (
          <TextInput
            size="xs"
            value={name}
            autoFocus
            aria-label="Payee name"
            onChange={(e) => setName(e.currentTarget.value)}
            onBlur={() => {
              setEditing(false);
              if (name.trim() && name !== payee.name) onSave({ name });
              else setName(payee.name);
            }}
            onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
          />
        ) : (
          <Group gap={4}>
            <Text size="sm">{payee.name}</Text>
            <Tooltip label="Rename">
              <ActionIcon variant="subtle" size="sm" color="gray" onClick={() => setEditing(true)} aria-label={`Rename ${payee.name}`}>
                ✎
              </ActionIcon>
            </Tooltip>
          </Group>
        )}
      </Table.Td>
      <Table.Td>
        <Select
          size="xs"
          data={options}
          value={payee.default_account_id ? String(payee.default_account_id) : null}
          onChange={(v) => onSave({ default_account_id: v ? Number(v) : null })}
          placeholder="(none)"
          searchable
          clearable
          aria-label={`Default category for ${payee.name}`}
        />
      </Table.Td>
      <Table.Td ta="right">
        <Text size="sm" c="dimmed">
          {payee.txn_count}
        </Text>
      </Table.Td>
    </Table.Tr>
  );
}
