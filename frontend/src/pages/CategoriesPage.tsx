import { ActionIcon, Alert, Badge, Button, Card, Group, Menu, Modal, SegmentedControl, Select, Stack, Table, Text, TextInput, Title } from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";

import { ledgerApi, type Account } from "../api/ledger";

type Kind = "EXPENSE" | "INCOME";

/** Categories as a two-level tree, sorted by name. */
function tree(accounts: Account[], kind: Kind): { node: Account; depth: number }[] {
  const cats = accounts.filter((a) => a.type === kind);
  const children = (parent: number | null) =>
    cats.filter((a) => a.parent_id === parent).sort((a, b) => a.sort_order - b.sort_order || a.name.localeCompare(b.name));
  const out: { node: Account; depth: number }[] = [];
  const walk = (parent: number | null, depth: number) => {
    for (const c of children(parent)) {
      out.push({ node: c, depth });
      walk(c.id, depth + 1);
    }
  };
  walk(null, 0);
  return out;
}

export function CategoriesPage() {
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: ledgerApi.accounts });
  const [kind, setKind] = useState<Kind>("EXPENSE");
  const [editing, setEditing] = useState<Account | "new" | null>(null);
  const [deleting, setDeleting] = useState<Account | null>(null);
  const rows = tree(accounts.data ?? [], kind);

  return (
    <Stack maw={820}>
      <CategoryModal kind={kind} target={editing} accounts={accounts.data ?? []} onClose={() => setEditing(null)} />
      <DeleteCategoryModal target={deleting} accounts={accounts.data ?? []} onClose={() => setDeleting(null)} />
      <Group justify="space-between">
        <Title order={2}>Categories</Title>
        <Button onClick={() => setEditing("new")}>Add category</Button>
      </Group>
      <SegmentedControl
        value={kind}
        onChange={(v) => setKind(v as Kind)}
        data={[
          { value: "EXPENSE", label: "Expenses" },
          { value: "INCOME", label: "Income" },
        ]}
        w={260}
      />
      <Card withBorder p={0}>
        <Table verticalSpacing={6} highlightOnHover>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Category</Table.Th>
              <Table.Th ta="right">Transactions</Table.Th>
              <Table.Th w={50} />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {rows.map(({ node, depth }) => (
              <Table.Tr key={node.id}>
                <Table.Td pl={16 + depth * 28}>
                  <Text fw={depth === 0 ? 600 : 400} size="sm" span>
                    {node.name}
                  </Text>
                  {node.is_system && (
                    <Badge ml="xs" size="xs" variant="light" color="gray">
                      system
                    </Badge>
                  )}
                </Table.Td>
                <Table.Td ta="right">
                  <Text size="sm" c="dimmed">
                    {node.posting_count || ""}
                  </Text>
                </Table.Td>
                <Table.Td>
                  <Menu position="bottom-end">
                    <Menu.Target>
                      <ActionIcon variant="subtle" color="gray" aria-label={`Actions for ${node.name}`}>
                        ⋯
                      </ActionIcon>
                    </Menu.Target>
                    <Menu.Dropdown>
                      <Menu.Item onClick={() => setEditing(node)}>Rename or move</Menu.Item>
                      {!node.is_system && (
                        <Menu.Item color="red" onClick={() => setDeleting(node)}>
                          Delete
                        </Menu.Item>
                      )}
                    </Menu.Dropdown>
                  </Menu>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Card>
    </Stack>
  );
}

function CategoryModal({ kind, target, accounts, onClose }: { kind: Kind; target: Account | "new" | null; accounts: Account[]; onClose: () => void }) {
  const qc = useQueryClient();
  const existing = target && target !== "new" ? target : null;
  const type = existing ? (existing.type as Kind) : kind;
  const [name, setName] = useState("");
  const [parent, setParent] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setName(existing?.name ?? "");
    setParent(existing?.parent_id ? String(existing.parent_id) : null);
    setError(null);
  }, [target]);

  const parents = accounts
    .filter((a) => a.type === type && a.parent_id === null && a.id !== existing?.id && !a.is_system)
    .sort((a, b) => a.name.localeCompare(b.name))
    .map((a) => ({ value: String(a.id), label: a.name }));

  const save = useMutation({
    mutationFn: () =>
      existing
        ? ledgerApi.updateAccount(existing.id, { name, parent_id: parent ? Number(parent) : null })
        : ledgerApi.createAccount({ name, type, subtype: "CATEGORY", parent_id: parent ? Number(parent) : null }),
    onSuccess: async () => {
      await qc.invalidateQueries();
      onClose();
    },
    onError: (e: Error) => setError(e.message),
  });

  return (
    <Modal opened={target !== null} onClose={onClose} title={existing ? `Edit ${existing.name}` : `Add ${type === "EXPENSE" ? "expense" : "income"} category`}>
      <form
        onSubmit={(e: FormEvent) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <Stack>
          {error && <Alert color="red">{error}</Alert>}
          <TextInput label="Name" required value={name} onChange={(e) => setName(e.currentTarget.value)} data-autofocus />
          <Select label="Under" placeholder="(top level)" data={parents} value={parent} onChange={setParent} clearable searchable />
          <Group justify="flex-end">
            <Button variant="default" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" loading={save.isPending}>
              Save
            </Button>
          </Group>
        </Stack>
      </form>
    </Modal>
  );
}

function DeleteCategoryModal({ target, accounts, onClose }: { target: Account | null; accounts: Account[]; onClose: () => void }) {
  const qc = useQueryClient();
  const [to, setTo] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    setTo(null);
    setError(null);
  }, [target]);
  const options = accounts
    .filter((a) => target && a.type === target.type && a.id !== target.id && !a.is_closed)
    .sort((a, b) => a.full_name.localeCompare(b.full_name))
    .map((a) => ({ value: String(a.id), label: a.full_name }));
  const del = useMutation({
    mutationFn: () => ledgerApi.deleteAccount(target!.id, to ? Number(to) : null),
    onSuccess: async () => {
      await qc.invalidateQueries();
      onClose();
    },
    onError: (e: Error) => setError(e.message),
  });
  if (!target) return null;
  return (
    <Modal opened onClose={onClose} title={`Delete ${target.full_name}`}>
      <Stack>
        {error && <Alert color="red">{error}</Alert>}
        {target.posting_count > 0 ? (
          <Select
            label={`Move its ${target.posting_count} transaction(s) to`}
            data={options}
            value={to}
            onChange={setTo}
            searchable
            required
          />
        ) : (
          <Text size="sm">This category is not used by any transaction.</Text>
        )}
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>
            Cancel
          </Button>
          <Button color="red" onClick={() => del.mutate()} loading={del.isPending} disabled={target.posting_count > 0 && !to}>
            Delete
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
