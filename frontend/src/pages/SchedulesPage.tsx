import { ActionIcon, Alert, Badge, Button, Card, Checkbox, Group, Modal, NumberInput, Select, Stack, Table, Text, TextInput, Title, Tooltip } from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { FREQUENCIES, controlApi, type Frequency, type Schedule, type ScheduleInput } from "../api/control";
import { ledgerApi } from "../api/ledger";
import { isMoneyAccount } from "../accountKinds";
import { DateField } from "../components/DateField";
import { Money } from "../components/Money";
import { categoryOptions } from "../components/categoryOptions";
import { centsToString, formatDate, parseCents, todayMY } from "../lib";

const FREQ_LABEL = Object.fromEntries(FREQUENCIES.map((f) => [f.value, f.label]));

export function SchedulesPage() {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["schedules"], queryFn: controlApi.schedules });
  const [editing, setEditing] = useState<Schedule | "new" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const act = useMutation({
    mutationFn: async ({ id, what }: { id: number; what: "post" | "skip" }): Promise<unknown> => (what === "post" ? controlApi.postSchedule(id) : controlApi.skipSchedule(id)),
    onSuccess: () => qc.invalidateQueries(),
    onError: (e: Error) => setError(e.message),
  });
  return (
    <Stack maw={1100}>
      <Group justify="space-between">
        <Title order={2}>Scheduled transactions</Title>
        <Button onClick={() => setEditing("new")}>Add schedule</Button>
      </Group>
      <Text size="sm" c="dimmed">
        Salary, loan instalments, insurance premiums and bills that repeat. Automatic ones are recorded on their date when you open the app;
        the others appear on the dashboard as reminders, a few days ahead, to record or skip. To repeat a split (such as a salary with EPF and
        PCB), open that transaction in its register and choose “Repeat…”.
      </Text>
      {error && (
        <Alert color="red" withCloseButton onClose={() => setError(null)}>
          {error}
        </Alert>
      )}
      <Card withBorder p={0}>
        <Table verticalSpacing={6} highlightOnHover>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Name</Table.Th>
              <Table.Th>Account</Table.Th>
              <Table.Th>Category</Table.Th>
              <Table.Th ta="right">Amount</Table.Th>
              <Table.Th>Repeats</Table.Th>
              <Table.Th>Next</Table.Th>
              <Table.Th w={190} />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {(list.data ?? []).map((s) => (
              <Table.Tr key={s.id} opacity={s.is_active ? 1 : 0.5}>
                <Table.Td>
                  <Text size="sm" fw={500}>
                    {s.name}
                  </Text>
                  {s.auto_post ? (
                    <Badge size="xs" variant="light" color="teal">
                      automatic
                    </Badge>
                  ) : (
                    <Badge size="xs" variant="light" color="gray">
                      reminder
                    </Badge>
                  )}
                </Table.Td>
                <Table.Td>{s.account}</Table.Td>
                <Table.Td>{s.counterpart}</Table.Td>
                <Table.Td ta="right">
                  <Money value={s.amount} symbol={false} size="sm" />
                </Table.Td>
                <Table.Td>
                  <Text size="sm">{FREQ_LABEL[s.frequency]}</Text>
                  {s.end_date && (
                    <Text size="xs" c="dimmed">
                      until {formatDate(s.end_date)}
                    </Text>
                  )}
                </Table.Td>
                <Table.Td>{s.is_active ? formatDate(s.next_date) : <Text size="xs" c="dimmed">ended</Text>}</Table.Td>
                <Table.Td>
                  <Group gap={4} wrap="nowrap" justify="flex-end">
                    {s.is_active && (
                      <>
                        <Button size="compact-xs" onClick={() => act.mutate({ id: s.id, what: "post" })}>
                          Record next
                        </Button>
                        <Button size="compact-xs" variant="default" onClick={() => act.mutate({ id: s.id, what: "skip" })}>
                          Skip
                        </Button>
                      </>
                    )}
                    <Tooltip label="Edit">
                      <ActionIcon variant="subtle" color="gray" onClick={() => setEditing(s)} aria-label={`Edit ${s.name}`}>
                        ✎
                      </ActionIcon>
                    </Tooltip>
                  </Group>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
        {list.isSuccess && list.data.length === 0 && (
          <Text c="dimmed" ta="center" py="md">
            Nothing scheduled yet.
          </Text>
        )}
      </Card>
      <ScheduleModal schedule={editing} onClose={() => setEditing(null)} />
    </Stack>
  );
}

/** Add or edit a schedule; with fromTxnId, repeat an existing transaction (splits included). */
export function ScheduleModal({
  schedule,
  fromTxn,
  onClose,
}: {
  schedule: Schedule | "new" | null;
  fromTxn?: { id: number; date: string; payee: string | null } | null;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: ledgerApi.accounts });
  const existing = schedule && schedule !== "new" ? schedule : null;
  const opened = schedule !== null || !!fromTxn;
  const [name, setName] = useState("");
  const [frequency, setFrequency] = useState<Frequency>("MONTHLY");
  const [next, setNext] = useState(todayMY());
  const [end, setEnd] = useState("");
  const [auto, setAuto] = useState(false);
  const [remind, setRemind] = useState(7);
  const [accountId, setAccountId] = useState<string | null>(null);
  const [categoryId, setCategoryId] = useState<string | null>(null);
  const [payee, setPayee] = useState("");
  const [amount, setAmount] = useState("");
  const [direction, setDirection] = useState<"out" | "in">("out");
  const [error, setError] = useState<string | null>(null);
  const simple = existing ? existing.template.postings.length === 2 && existing.template.postings.every((p) => !p.fx_amount) : true;

  useEffect(() => {
    if (!opened) return;
    setError(null);
    if (existing) {
      setName(existing.name);
      setFrequency(existing.frequency);
      setNext(existing.next_date);
      setEnd(existing.end_date ?? "");
      setAuto(existing.auto_post);
      setRemind(existing.remind_days);
      const [mine, other] = existing.template.postings;
      setAccountId(String(existing.account_id));
      setCategoryId(other ? String(mine.account_id === existing.account_id ? other.account_id : mine.account_id) : null);
      setPayee(existing.template.payee ?? "");
      const amt = Number(existing.amount);
      setAmount(String(Math.abs(amt)));
      setDirection(amt < 0 ? "out" : "in");
    } else {
      setName(fromTxn?.payee ?? "");
      setFrequency("MONTHLY");
      // The next one: a month after the transaction being repeated.
      const d = fromTxn ? new Date(`${fromTxn.date}T00:00:00Z`) : null;
      if (d) d.setUTCMonth(d.getUTCMonth() + 1);
      setNext(d ? d.toISOString().slice(0, 10) : todayMY());
      setEnd("");
      setAuto(false);
      setRemind(7);
      setAccountId(null);
      setCategoryId(null);
      setPayee("");
      setAmount("");
      setDirection("out");
    }
  }, [opened, existing, fromTxn]);

  const money = (accounts.data ?? []).filter((a) => isMoneyAccount(a) && !a.is_closed && a.currency === "MYR");
  const options = categoryOptions(accounts.data ?? [], accountId ? Number(accountId) : undefined);
  const save = useMutation({
    mutationFn: () => {
      const base: ScheduleInput = { name: name.trim(), frequency, next_date: next, end_date: end || null, auto_post: auto, remind_days: remind, is_active: true };
      if (fromTxn) return controlApi.createSchedule({ ...base, from_txn_id: fromTxn.id });
      let template = existing?.template;
      if (simple) {
        const c = parseCents(amount);
        if (!accountId || !categoryId || !c || c <= 0) throw new Error("Choose the account and category, and enter the amount.");
        const signed = direction === "out" ? -c : c;
        template = {
          payee: payee.trim() || null,
          memo: existing?.template.memo ?? null,
          reference: null,
          tags: existing?.template.tags ?? [],
          postings: [
            { account_id: Number(accountId), amount: centsToString(signed), memo: null, cleared: "U" },
            { account_id: Number(categoryId), amount: centsToString(-signed), memo: null, cleared: "U" },
          ],
        };
      }
      return existing ? controlApi.updateSchedule(existing.id, { ...base, template }) : controlApi.createSchedule({ ...base, template });
    },
    onSuccess: async () => {
      await qc.invalidateQueries();
      onClose();
    },
    onError: (e: Error) => setError(e.message),
  });
  const del = useMutation({
    mutationFn: () => controlApi.deleteSchedule(existing!.id),
    onSuccess: async () => {
      await qc.invalidateQueries();
      onClose();
    },
  });
  return (
    <Modal opened={opened} onClose={onClose} title={fromTxn ? "Repeat this transaction" : existing ? `Edit ${existing.name}` : "Add schedule"} size="lg">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <Stack>
          {error && <Alert color="red">{error}</Alert>}
          <TextInput label="Name" required value={name} onChange={(e) => setName(e.currentTarget.value)} placeholder="e.g. Rent, Car instalment, Great Eastern premium" />
          {fromTxn ? (
            <Text size="sm" c="dimmed">
              Every line of the transaction of {formatDate(fromTxn.date)} is repeated as it is, splits included.
            </Text>
          ) : simple ? (
            <>
              <Group grow align="flex-start">
                <Select label="Account" data={money.map((a) => ({ value: String(a.id), label: a.name }))} value={accountId} onChange={setAccountId} searchable />
                <Select label="Category or transfer" data={options} value={categoryId} onChange={setCategoryId} searchable limit={50} />
              </Group>
              <Group grow align="flex-start">
                <TextInput label="Payee" value={payee} onChange={(e) => setPayee(e.currentTarget.value)} />
                <Select
                  label="Money"
                  data={[
                    { value: "out", label: "Goes out (payment)" },
                    { value: "in", label: "Comes in (income)" },
                  ]}
                  value={direction}
                  onChange={(v) => v && setDirection(v as "out" | "in")}
                  allowDeselect={false}
                />
                <TextInput label="Amount (RM)" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.currentTarget.value)} />
              </Group>
            </>
          ) : (
            <Text size="sm" c="dimmed">
              A split or foreign-currency transaction: its lines stay as they are. To change them, record a corrected transaction and repeat that
              instead.
            </Text>
          )}
          <Group grow align="flex-start">
            <Select label="Repeats" data={FREQUENCIES} value={frequency} onChange={(v) => v && setFrequency(v as Frequency)} allowDeselect={false} />
            <DateField label="Next date" value={next} onChange={setNext} required />
            <DateField label="Ends (optional)" value={end} onChange={setEnd} />
          </Group>
          <Group align="flex-end">
            <Checkbox label="Record automatically on the date" checked={auto} onChange={(e) => setAuto(e.currentTarget.checked)} />
            {!auto && <NumberInput label="Remind me days before" min={0} max={60} value={remind} onChange={(v) => setRemind(Number(v) || 0)} w={170} />}
          </Group>
          <Group justify="space-between">
            {existing ? (
              <Button variant="subtle" color="red" onClick={() => window.confirm(`Delete the schedule "${existing.name}"? Transactions already recorded stay.`) && del.mutate()}>
                Delete
              </Button>
            ) : (
              <span />
            )}
            <Group>
              <Button variant="default" onClick={onClose}>
                Cancel
              </Button>
              <Button type="submit" loading={save.isPending}>
                Save
              </Button>
            </Group>
          </Group>
        </Stack>
      </form>
    </Modal>
  );
}
