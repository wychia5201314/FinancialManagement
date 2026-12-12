import {
  ActionIcon,
  Alert,
  Autocomplete,
  Button,
  Checkbox,
  Group,
  Paper,
  Select,
  Stack,
  Table,
  TagsInput,
  Text,
  TextInput,
  Tooltip,
} from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState, type FormEvent } from "react";

import { api } from "../api/client";
import { ledgerApi, type Account, type Txn, type TxnInput } from "../api/ledger";
import { registerLabels } from "../accountKinds";
import { centsToString, formatAmount, parseCents, toCents, todayMY } from "../lib";
import { ScheduleModal } from "../pages/SchedulesPage";
import { TxnAttachments } from "./Attachments";
import { categoryOptions } from "./categoryOptions";
import { DateField } from "./DateField";

interface SplitLine {
  key: number;
  accountId: string | null;
  memo: string;
  amount: string; // portion of this transaction, as typed; may be negative
}

interface FormState {
  date: string;
  reference: string;
  payee: string;
  categoryId: string | null;
  memo: string;
  outAmount: string;
  inAmount: string;
  cleared: boolean;
  tags: string[];
  split: boolean;
  lines: SplitLine[];
  rate: string; // ringgit per unit, for a foreign-currency account
  otherFx: string; // amount in the other account's currency, for a transfer to it
}

let lineKey = 0;
const blankLine = (): SplitLine => ({ key: ++lineKey, accountId: null, memo: "", amount: "" });

function emptyState(): FormState {
  return {
    date: todayMY(),
    reference: "",
    payee: "",
    categoryId: null,
    memo: "",
    outAmount: "",
    inAmount: "",
    cleared: false,
    tags: [],
    split: false,
    lines: [blankLine(), blankLine()],
    rate: "",
    otherFx: "",
  };
}

/** Loads an existing transaction into the form, from the point of view of one account. */
function stateFromTxn(txn: Txn, accountId: number): FormState {
  const mine = txn.postings.filter((p) => p.account_id === accountId);
  const others = txn.postings.filter((p) => p.account_id !== accountId);
  // Amounts in the account's own currency (fx_amount for a foreign-currency account).
  const net = mine.reduce((s, p) => s + toCents(p.fx_amount ?? p.amount), 0);
  const netMyr = mine.reduce((s, p) => s + toCents(p.amount), 0);
  const foreign = mine.some((p) => p.fx_amount);
  const rate = foreign && net ? Math.abs(netMyr / net) : 1;
  const direction = net < 0 ? 1 : -1; // split lines are typed as portions of the total
  return {
    date: txn.date,
    reference: txn.reference ?? "",
    payee: txn.payee ?? "",
    categoryId: others.length === 1 ? String(others[0].account_id) : null,
    memo: txn.memo ?? "",
    outAmount: net < 0 ? centsToString(-net) : "",
    inAmount: net > 0 ? centsToString(net) : "",
    cleared: mine.some((p) => p.cleared !== "U"),
    tags: txn.tags,
    split: others.length > 1,
    lines:
      others.length > 1
        ? others.map((p) => ({
            key: ++lineKey,
            accountId: String(p.account_id),
            memo: p.memo ?? "",
            amount: centsToString(Math.round((toCents(p.amount) * direction) / rate)),
          }))
        : [blankLine(), blankLine()],
    rate: foreign ? String(Number(rate.toFixed(6))) : "",
    otherFx: others.length === 1 && others[0].fx_amount ? centsToString(Math.abs(toCents(others[0].fx_amount))) : "",
  };
}

export function TransactionForm({
  account,
  accounts,
  editing,
  onDone,
}: {
  account: Account;
  accounts: Account[];
  editing: Txn | null;
  onDone: () => void;
}) {
  const qc = useQueryClient();
  const [s, setS] = useState<FormState>(() => (editing ? stateFromTxn(editing, account.id) : emptyState()));
  const [error, setError] = useState<string | null>(null);
  const payees = useQuery({ queryKey: ["payees"], queryFn: ledgerApi.payees });
  const tags = useQuery({ queryKey: ["tags"], queryFn: ledgerApi.tags });
  const labels = registerLabels(account);
  const fx = account.currency !== "MYR";
  const byId = useMemo(() => new Map(accounts.map((a) => [a.id, a])), [accounts]);
  const otherAcc = !s.split && s.categoryId ? byId.get(Number(s.categoryId)) : undefined;
  // A transfer into an account in a different currency needs that currency's amount too.
  const needOtherFx = !!otherAcc && otherAcc.currency !== "MYR" && otherAcc.currency !== account.currency;
  const lookup = useQuery({
    queryKey: ["fx-lookup", account.currency, s.date],
    queryFn: () => api<{ rate: string | null }>(`/fx-rates/lookup?currency=${account.currency}&date=${s.date}`),
    enabled: fx && /^\d{4}-\d{2}-\d{2}$/.test(s.date),
  });
  // Fill the rate from the table for a new transaction (and again after one is recorded).
  const rateEmpty = s.rate === "";
  useEffect(() => {
    if (fx && !editing && lookup.data?.rate) setS((prev) => ({ ...prev, rate: String(Number(lookup.data!.rate)) }));
  }, [fx, editing, lookup.data, rateEmpty]);
  const locked = editing?.postings.some((p) => p.cleared === "R") ?? false;

  useEffect(() => {
    setS(editing ? stateFromTxn(editing, account.id) : emptyState());
    setError(null);
  }, [editing, account.id]);

  const keepKey = editing ? editing.postings.map((p) => p.account_id).join(",") : "";
  const options = useMemo(
    () => categoryOptions(accounts, account.id, keepKey ? keepKey.split(",").map(Number) : []),
    [accounts, account.id, keepKey],
  );

  const set = <K extends keyof FormState>(key: K, value: FormState[K]) => setS((prev) => ({ ...prev, [key]: value }));

  const outC = s.outAmount ? parseCents(s.outAmount) : 0;
  const inC = s.inAmount ? parseCents(s.inAmount) : 0;
  const net = outC !== null && inC !== null ? (inC ?? 0) - (outC ?? 0) : null;
  const lineCents = s.lines.map((l) => (l.amount ? parseCents(l.amount) : 0));
  const assigned = lineCents.reduce<number>((sum, c) => sum + (c ?? 0), 0);
  const remaining = net !== null ? Math.abs(net) - assigned : null;

  const onPayee = (name: string) => {
    set("payee", name);
    const p = payees.data?.find((x) => x.name.toLowerCase() === name.toLowerCase());
    if (p?.default_account_id && !s.categoryId && !s.split) set("categoryId", String(p.default_account_id));
  };

  const build = (): TxnInput | string => {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(s.date)) return "Enter a date.";
    if (outC === null || inC === null) return "Amounts must be numbers with at most 2 decimals, e.g. 12.50.";
    if (outC !== 0 && inC !== 0) return `Enter either ${labels.out} or ${labels.in}, not both.`;
    if (outC < 0 || inC < 0) return "Enter a positive amount in the right column.";
    const total = inC - outC;
    if (total === 0) return "Enter an amount.";
    const rate = fx ? Number(s.rate.replace(",", "")) : 1;
    if (fx && !(rate > 0)) return `Enter the exchange rate: ringgit per 1 ${account.currency}.`;
    const toMyr = (c: number) => Math.round(c * rate);
    const myrTotal = toMyr(total);
    if (fx && myrTotal === 0) return "The amount is too small to convert to ringgit.";
    const mine: TxnInput["postings"][number] = {
      account_id: account.id,
      amount: centsToString(myrTotal),
      fx_amount: fx ? centsToString(total) : null,
      memo: null,
      cleared: (s.cleared ? "C" : "U") as "C" | "U",
    };
    const direction = total < 0 ? 1 : -1;
    /** The other account's own-currency amount, when it is a foreign-currency account. */
    const otherFxFor = (accId: number, ownCents: number): string | null | undefined => {
      const a = byId.get(accId);
      if (!a || a.currency === "MYR") return null;
      if (a.currency === account.currency) return centsToString(ownCents);
      return undefined; // different foreign currency: must be typed
    };
    let others: TxnInput["postings"];
    if (s.split) {
      const used = s.lines.filter((l) => l.accountId || l.amount || l.memo);
      if (used.length < 1) return "Add at least one split line.";
      for (const l of used) {
        if (!l.accountId) return "Every split line needs a category.";
        const c = l.amount ? parseCents(l.amount) : null;
        if (c === null || c === 0) return "Every split line needs an amount.";
      }
      if (remaining !== 0) return `The split lines must add up to the total. ${formatAmount(centsToString(remaining ?? 0))} is still unassigned.`;
      // Each line in ringgit; the last one takes the rounding so the total is exact.
      let given = 0;
      others = [];
      for (const [i, l] of used.entries()) {
        const own = (parseCents(l.amount) ?? 0) * direction;
        const myr = i === used.length - 1 ? -myrTotal - given : toMyr(own);
        given += myr;
        const lineFx = otherFxFor(Number(l.accountId), own);
        if (lineFx === undefined) return "A split line can't go to an account in another foreign currency; record that transfer on its own.";
        others.push({ account_id: Number(l.accountId), amount: centsToString(myr), fx_amount: lineFx, memo: l.memo.trim() || null, cleared: "U" });
      }
    } else {
      if (!s.categoryId) return "Choose a category, or a transfer account.";
      let otherFx = otherFxFor(Number(s.categoryId), -total);
      if (otherFx === undefined) {
        const c = parseCents(s.otherFx);
        if (!c || c <= 0) return `Enter the amount in ${otherAcc?.currency} that arrived in (or left) ${otherAcc?.name}.`;
        otherFx = centsToString(total < 0 ? c : -c);
      }
      others = [{ account_id: Number(s.categoryId), amount: centsToString(-myrTotal), fx_amount: otherFx, memo: null, cleared: "U" }];
    }
    return {
      date: s.date,
      payee: s.payee.trim() || null,
      memo: s.memo.trim() || null,
      reference: s.reference.trim() || null,
      tags: s.tags,
      postings: [mine, ...others],
    };
  };

  const finish = async () => {
    await qc.invalidateQueries();
    onDone();
    if (!editing) setS({ ...emptyState(), date: s.date }); // keep the date for fast entry
  };

  const save = useMutation({
    mutationFn: (body: TxnInput) => (editing ? ledgerApi.updateTxn(editing.id, body) : ledgerApi.createTxn(body)),
    onSuccess: finish,
    onError: (e: Error) => setError(e.message),
  });
  const voidTxn = useMutation({
    mutationFn: () => ledgerApi.voidTxn(editing!.id),
    onSuccess: finish,
    onError: (e: Error) => setError(e.message),
  });
  const del = useMutation({
    mutationFn: () => ledgerApi.deleteTxn(editing!.id),
    onSuccess: finish,
    onError: (e: Error) => setError(e.message),
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    const body = build();
    if (typeof body === "string") setError(body);
    else save.mutate(body);
  };

  const toggleSplit = () => {
    if (!s.split && s.categoryId) {
      // Start the split with the current category and the full amount on the first line.
      const first = { ...blankLine(), accountId: s.categoryId, amount: net ? centsToString(Math.abs(net)) : "" };
      setS({ ...s, split: true, categoryId: null, lines: [first, blankLine()] });
    } else if (s.split) {
      const firstUsed = s.lines.find((l) => l.accountId);
      setS({ ...s, split: false, categoryId: firstUsed?.accountId ?? null, lines: [blankLine(), blankLine()] });
    } else {
      set("split", true);
    }
  };

  const setLine = (key: number, patch: Partial<SplitLine>) =>
    set(
      "lines",
      s.lines.map((l) => (l.key === key ? { ...l, ...patch } : l)),
    );

  const isVoid = editing?.status === "VOID";
  const [repeat, setRepeat] = useState(false);

  return (
    <Paper withBorder p="md" radius="md" bg={editing ? "yellow.0" : undefined}>
      <ScheduleModal schedule={null} fromTxn={repeat && editing ? { id: editing.id, date: editing.date, payee: editing.payee } : null} onClose={() => setRepeat(false)} />
      <form onSubmit={submit} aria-label="Transaction">
        <Stack gap="sm">
          <Group justify="space-between">
            <Text fw={600}>{editing ? (isVoid ? "Voided transaction" : "Edit transaction") : "New transaction"}</Text>
            {locked && (
              <Text size="sm" c="dimmed">
                Reconciled: the date and amount are fixed; category, payee and memo can change
              </Text>
            )}
          </Group>
          {error && (
            <Alert color="red" role="alert" py="xs">
              {error}
            </Alert>
          )}
          <Group grow align="flex-start" wrap="wrap">
            <DateField label="Date" required value={s.date} onChange={(v) => set("date", v)} maw={170} disabled={locked} />
            <TextInput label="Ref / cheque no." value={s.reference} onChange={(e) => set("reference", e.currentTarget.value)} maw={150} />
            <Autocomplete
              label="Payee"
              placeholder="Who was paid, or who paid you"
              data={payees.data?.map((p) => p.name) ?? []}
              value={s.payee}
              onChange={onPayee}
              limit={10}
              miw={220}
            />
            {!s.split && (
              <Select
                label="Category"
                placeholder="Category or transfer"
                data={options}
                value={s.categoryId}
                onChange={(v) => set("categoryId", v)}
                searchable
                limit={50}
                miw={240}
                nothingFoundMessage="No match"
              />
            )}
          </Group>
          <Group grow align="flex-start" wrap="wrap">
            <TextInput
              label={fx ? `${labels.out} (${account.currency})` : labels.out}
              placeholder="0.00"
              inputMode="decimal"
              value={s.outAmount}
              disabled={locked}
              onChange={(e) => set("outAmount", e.currentTarget.value)}
              maw={170}
              styles={{ input: { textAlign: "right" } }}
            />
            <TextInput
              label={fx ? `${labels.in} (${account.currency})` : labels.in}
              placeholder="0.00"
              inputMode="decimal"
              value={s.inAmount}
              disabled={locked}
              onChange={(e) => set("inAmount", e.currentTarget.value)}
              maw={170}
              styles={{ input: { textAlign: "right" } }}
            />
            {fx && (
              <TextInput
                label={`Rate (RM per ${account.currency})`}
                inputMode="decimal"
                value={s.rate}
                disabled={locked}
                onChange={(e) => set("rate", e.currentTarget.value)}
                maw={150}
                description={
                  net && Number(s.rate) > 0 ? `= RM ${formatAmount(centsToString(Math.round(Math.abs(net) * Number(s.rate))))}` : "From the rate table"
                }
              />
            )}
            {needOtherFx && (
              <TextInput
                label={`Amount in ${otherAcc!.currency}`}
                inputMode="decimal"
                value={s.otherFx}
                onChange={(e) => set("otherFx", e.currentTarget.value)}
                maw={150}
                description={`as it shows in ${otherAcc!.name}`}
              />
            )}
            <TextInput label="Memo" value={s.memo} onChange={(e) => set("memo", e.currentTarget.value)} miw={200} />
            <TagsInput label="Tags" data={tags.data ?? []} value={s.tags} onChange={(v) => set("tags", v)} clearable miw={180} />
          </Group>

          {s.split && (
            <Stack gap={4}>
              <Table withRowBorders={false} verticalSpacing={4} horizontalSpacing={4}>
                <Table.Thead>
                  <Table.Tr>
                    <Table.Th>Split category</Table.Th>
                    <Table.Th>Memo</Table.Th>
                    <Table.Th w={150} ta="right">
                      Amount
                    </Table.Th>
                    <Table.Th w={40} />
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {s.lines.map((l, i) => (
                    <Table.Tr key={l.key}>
                      <Table.Td>
                        <Select
                          aria-label={`Split ${i + 1} category`}
                          data={options}
                          value={l.accountId}
                          onChange={(v) => setLine(l.key, { accountId: v })}
                          searchable
                          limit={50}
                          placeholder="Category or transfer"
                        />
                      </Table.Td>
                      <Table.Td>
                        <TextInput aria-label={`Split ${i + 1} memo`} value={l.memo} onChange={(e) => setLine(l.key, { memo: e.currentTarget.value })} />
                      </Table.Td>
                      <Table.Td>
                        <TextInput
                          aria-label={`Split ${i + 1} amount`}
                          inputMode="decimal"
                          placeholder="0.00"
                          value={l.amount}
                          onChange={(e) => setLine(l.key, { amount: e.currentTarget.value })}
                          styles={{ input: { textAlign: "right" } }}
                          error={l.amount !== "" && parseCents(l.amount) === null}
                        />
                      </Table.Td>
                      <Table.Td>
                        <Tooltip label="Remove line">
                          <ActionIcon
                            variant="subtle"
                            color="gray"
                            aria-label="Remove line"
                            onClick={() => set("lines", s.lines.length > 1 ? s.lines.filter((x) => x.key !== l.key) : [blankLine()])}
                          >
                            ×
                          </ActionIcon>
                        </Tooltip>
                      </Table.Td>
                    </Table.Tr>
                  ))}
                </Table.Tbody>
              </Table>
              <Group justify="space-between">
                <Button variant="subtle" size="xs" onClick={() => set("lines", [...s.lines, blankLine()])}>
                  + Add line
                </Button>
                <Text size="sm" c={remaining === 0 ? "teal" : "red"} fw={500}>
                  {remaining === null
                    ? "Enter the total first"
                    : remaining === 0
                      ? "Fully assigned"
                      : `Unassigned: ${formatAmount(centsToString(remaining))}`}
                </Text>
              </Group>
              <Text size="xs" c="dimmed">
                Each line is a portion of the total. Use a negative amount for a deduction, e.g. EPF or PCB taken out of a
                salary deposit.
              </Text>
            </Stack>
          )}

          {editing && <TxnAttachments txnId={editing.id} />}

          <Group justify="space-between">
            <Group>
              <Checkbox label="Cleared" checked={s.cleared} onChange={(e) => set("cleared", e.currentTarget.checked)} />
              <Button variant="default" size="xs" onClick={toggleSplit}>
                {s.split ? "Remove split" : "Split"}
              </Button>
            </Group>
            <Group>
              {editing && !locked && (
                <>
                  {!isVoid && (
                    <Button variant="default" color="orange" onClick={() => voidTxn.mutate()} loading={voidTxn.isPending}>
                      Void
                    </Button>
                  )}
                  <Button
                    variant="default"
                    color="red"
                    onClick={() => {
                      if (window.confirm("Delete this transaction? It will be kept in the audit log only.")) del.mutate();
                    }}
                    loading={del.isPending}
                  >
                    Delete
                  </Button>
                </>
              )}
              {editing && !isVoid && (
                <Button variant="default" onClick={() => setRepeat(true)}>
                  Repeat…
                </Button>
              )}
              {editing && (
                <Button variant="default" onClick={onDone}>
                  Cancel
                </Button>
              )}
              {!isVoid && (
                <Button type="submit" loading={save.isPending}>
                  {editing ? "Save changes" : "Record"}
                </Button>
              )}
            </Group>
          </Group>
        </Stack>
      </form>
    </Paper>
  );
}
