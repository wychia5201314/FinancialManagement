import { ActionIcon, Alert, Button, Card, Group, NumberInput, Select, Stack, Table, Text, TextInput, Title, Tooltip } from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { importsApi, type Rule, type RuleInput } from "../api/imports";
import { ledgerApi } from "../api/ledger";
import { categoryOptions } from "../components/categoryOptions";

const OPS = [
  { value: "contains", label: "contains" },
  { value: "starts_with", label: "starts with" },
  { value: "equals", label: "is exactly" },
];

const EMPTY: RuleInput = { priority: 100, match_op: "contains", match_value: "", set_payee: null, set_account_id: null };

/** When a bank statement line matches, these set the payee and category for you. */
export function RulesPage() {
  const qc = useQueryClient();
  const rules = useQuery({ queryKey: ["rules"], queryFn: importsApi.rules });
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: ledgerApi.accounts });
  const [form, setForm] = useState<RuleInput>(EMPTY);
  const [editing, setEditing] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const names = new Map((accounts.data ?? []).map((a) => [a.id, a.full_name]));
  const options = categoryOptions((accounts.data ?? []).filter((a) => a.type !== "EQUITY"));

  const save = useMutation({
    mutationFn: () => (editing ? importsApi.updateRule(editing, form) : importsApi.createRule(form)),
    onSuccess: async () => {
      setForm(EMPTY);
      setEditing(null);
      setError(null);
      await qc.invalidateQueries({ queryKey: ["rules"] });
    },
    onError: (e: Error) => setError(e.message),
  });
  const remove = useMutation({
    mutationFn: (id: number) => importsApi.deleteRule(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["rules"] }),
  });
  const edit = (r: Rule) => {
    setEditing(r.id);
    setForm({ priority: r.priority, match_op: r.match_op, match_value: r.match_value, set_payee: r.set_payee, set_account_id: r.set_account_id });
  };

  return (
    <Stack maw={1000}>
      <Title order={2}>Categorisation rules</Title>
      <Text size="sm" c="dimmed">
        When you import a bank statement, each line's description is checked against these rules, lowest priority number first. The
        first match sets the payee and category. Without a match, the payee's usual category is used.
      </Text>
      <Card withBorder>
        <Stack gap="xs">
          {error && (
            <Alert color="red" role="alert" py="xs">
              {error}
            </Alert>
          )}
          <Group align="flex-end" wrap="wrap">
            <Select label="Description" data={OPS} value={form.match_op} onChange={(v) => v && setForm({ ...form, match_op: v as Rule["match_op"] })} w={130} />
            <TextInput label="Text" placeholder="e.g. TNB" value={form.match_value} onChange={(e) => setForm({ ...form, match_value: e.currentTarget.value })} w={200} />
            <TextInput label="Set payee" placeholder="(keep)" value={form.set_payee ?? ""} onChange={(e) => setForm({ ...form, set_payee: e.currentTarget.value || null })} w={180} />
            <Select
              label="Set category"
              data={options}
              value={form.set_account_id ? String(form.set_account_id) : null}
              onChange={(v) => setForm({ ...form, set_account_id: v ? Number(v) : null })}
              searchable
              clearable
              placeholder="(keep)"
              w={240}
            />
            <NumberInput label="Priority" value={form.priority} min={0} max={10000} onChange={(v) => setForm({ ...form, priority: Number(v) || 0 })} w={90} />
            <Button onClick={() => save.mutate()} loading={save.isPending} disabled={!form.match_value.trim()}>
              {editing ? "Save rule" : "Add rule"}
            </Button>
            {editing && (
              <Button
                variant="default"
                onClick={() => {
                  setEditing(null);
                  setForm(EMPTY);
                }}
              >
                Cancel
              </Button>
            )}
          </Group>
        </Stack>
      </Card>
      <Card withBorder p={0}>
        <Table verticalSpacing={6}>
          <Table.Thead>
            <Table.Tr>
              <Table.Th w={70}>Priority</Table.Th>
              <Table.Th>When the description</Table.Th>
              <Table.Th>Payee</Table.Th>
              <Table.Th>Category</Table.Th>
              <Table.Th w={80} />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {(rules.data ?? []).map((r) => (
              <Table.Tr key={r.id} bg={editing === r.id ? "yellow.0" : undefined}>
                <Table.Td>{r.priority}</Table.Td>
                <Table.Td>
                  <Text size="sm">
                    {OPS.find((o) => o.value === r.match_op)?.label} “{r.match_value}”
                  </Text>
                </Table.Td>
                <Table.Td>{r.set_payee ?? <Text c="dimmed">(keep)</Text>}</Table.Td>
                <Table.Td>{r.set_account_id ? names.get(r.set_account_id) : <Text c="dimmed">(keep)</Text>}</Table.Td>
                <Table.Td>
                  <Group gap={4} wrap="nowrap">
                    <Tooltip label="Edit">
                      <ActionIcon variant="subtle" color="gray" onClick={() => edit(r)} aria-label={`Edit rule ${r.match_value}`}>
                        ✎
                      </ActionIcon>
                    </Tooltip>
                    <Tooltip label="Delete">
                      <ActionIcon variant="subtle" color="red" onClick={() => remove.mutate(r.id)} aria-label={`Delete rule ${r.match_value}`}>
                        ✕
                      </ActionIcon>
                    </Tooltip>
                  </Group>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
        {rules.isSuccess && rules.data.length === 0 && (
          <Text c="dimmed" ta="center" py="md">
            No rules yet.
          </Text>
        )}
      </Card>
    </Stack>
  );
}
