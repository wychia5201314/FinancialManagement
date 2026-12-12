import {
  Alert,
  Badge,
  Button,
  Card,
  Center,
  Checkbox,
  Group,
  Loader,
  MultiSelect,
  NumberInput,
  ScrollArea,
  SegmentedControl,
  Select,
  SimpleGrid,
  Spoiler,
  Stack,
  Table,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { importsApi, type CsvBatch, type CsvOptions, type QifAccountMap, type QifBatch, type QifOptions } from "../api/imports";
import { ledgerApi, type Account } from "../api/ledger";
import { KIND_GROUPS, isMoneyAccount, kindOf } from "../accountKinds";
import { Money } from "../components/Money";
import { categoryOptions } from "../components/categoryOptions";
import { formatAmount, formatDate } from "../lib";

export function ImportReviewPage() {
  const { batchId } = useParams();
  const id = Number(batchId);
  const batch = useQuery({ queryKey: ["import", id], queryFn: () => importsApi.get<QifBatch | CsvBatch>(id) });
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: ledgerApi.accounts });
  if (batch.error)
    return (
      <Alert color="red" role="alert">
        {batch.error.message}
      </Alert>
    );
  if (!batch.data || !accounts.data)
    return (
      <Center py="xl">
        <Loader />
      </Center>
    );
  return batch.data.kind === "QIF" ? (
    <QifReview batch={batch.data as QifBatch} accounts={accounts.data} />
  ) : (
    <CsvReview batch={batch.data as CsvBatch} accounts={accounts.data} />
  );
}

function StatusBadge({ status }: { status: string }) {
  const map: Record<string, [string, string]> = {
    STAGED: ["yellow", "Waiting for review"],
    COMMITTED: ["green", "Imported"],
    UNDONE: ["gray", "Undone"],
  };
  const [color, label] = map[status] ?? ["gray", status];
  return (
    <Badge color={color} variant="light">
      {label}
    </Badge>
  );
}

function Stat({ label, value, color }: { label: string; value: number | string | undefined; color?: string }) {
  return (
    <Card withBorder padding="xs">
      <Text size="xs" c="dimmed">
        {label}
      </Text>
      <Text fw={700} c={color}>
        {(value ?? 0).toLocaleString("en-MY")}
      </Text>
    </Card>
  );
}

function useBatchMutation<T>(id: number, fn: (arg: T) => Promise<unknown>) {
  const qc = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const m = useMutation({
    mutationFn: fn,
    onSuccess: async (data) => {
      setError(null);
      if (data && typeof data === "object" && "id" in data) qc.setQueryData(["import", id], data);
      await qc.invalidateQueries();
    },
    onError: (e: Error) => setError(e.message),
  });
  return { m, error };
}

const n = (v: unknown) => Number(v ?? 0).toLocaleString("en-MY");

// ------------------------------------------------------------------------ Quicken

const KIND_SELECT = KIND_GROUPS.map((g) => ({
  group: g.group,
  items: g.kinds.map((k) => ({ value: k.subtype, label: k.label })),
}));

function QifReview({ batch, accounts }: { batch: QifBatch; accounts: Account[] }) {
  const navigate = useNavigate();
  const s = batch.staged;
  const o = batch.options;
  const staged = batch.status === "STAGED";
  const setOpts = useBatchMutation(batch.id, (body: Partial<QifOptions>) => importsApi.setQifOptions(batch.id, body));
  const commit = useBatchMutation(batch.id, () => importsApi.commit(batch.id));
  const undo = useBatchMutation(batch.id, () => importsApi.undo(batch.id));
  const discard = useBatchMutation(batch.id, () => importsApi.discard(batch.id).then(() => navigate("/import")));
  const error = setOpts.error ?? commit.error ?? undo.error ?? discard.error;
  const busy = setOpts.m.isPending;

  const moneyAccounts = accounts.filter((a) => isMoneyAccount(a) && !a.is_system);
  const catSelect = useMemo(() => {
    const cats = categoryOptions(accounts.filter((a) => a.type === "EXPENSE" || a.type === "INCOME"));
    return [
      {
        group: "New category",
        items: [
          { value: "new:EXPENSE", label: "Create as expense category" },
          { value: "new:INCOME", label: "Create as income category" },
        ],
      },
      ...cats,
    ];
  }, [accounts]);

  const yearEnds = useMemo(() => {
    const all = new Set<string>();
    s.accounts.forEach((a) => Object.keys(a.year_ends).forEach((d) => all.add(d)));
    return [...all].sort();
  }, [s.accounts]);

  const accountChoice = (name: string, m: QifAccountMap) => {
    const value = m.action === "existing" ? `existing:${m.account_id}` : m.action === "skip" ? "skip" : `create:${m.subtype}`;
    const data = [
      { group: "Create new account as", items: KIND_SELECT.flatMap((g) => g.items.map((i) => ({ value: `create:${i.value}`, label: `New: ${i.label}` }))) },
      { group: "Import into my account", items: moneyAccounts.map((a) => ({ value: `existing:${a.id}`, label: a.name })) },
      { group: "Leave out", items: [{ value: "skip", label: "Don't import this account" }] },
    ].filter((g) => g.items.length);
    return (
      <Select
        size="xs"
        data={data}
        value={value}
        disabled={!staged || busy}
        searchable
        aria-label={`What to do with ${name}`}
        onChange={(v) => {
          if (!v) return;
          let change: QifAccountMap;
          if (v === "skip") change = { action: "skip", account_id: null };
          else if (v.startsWith("existing:")) change = { action: "existing", account_id: Number(v.slice(9)) };
          else {
            const subtype = v.slice(7);
            change = { action: "create", account_id: null, subtype, type: kindOf(subtype)?.type as "ASSET" | "LIABILITY" };
          }
          setOpts.m.mutate({ accounts: { [name]: change } });
        }}
      />
    );
  };

  return (
    <Stack maw={1200}>
      <Group justify="space-between">
        <div>
          <Title order={2}>Quicken import</Title>
          <Text size="sm" c="dimmed">
            {batch.filename}
            {s.first_date && s.last_date && ` · ${formatDate(s.first_date)} to ${formatDate(s.last_date)}`}
          </Text>
        </div>
        <Group>
          <StatusBadge status={batch.status} />
          <Button variant="default" component={Link} to="/import">
            Back
          </Button>
        </Group>
      </Group>

      {error && (
        <Alert color="red" role="alert">
          {error}
        </Alert>
      )}

      {batch.status === "COMMITTED" && <QifDone batch={batch} onUndo={() => undo.m.mutate(undefined)} undoing={undo.m.isPending} />}
      {batch.status === "UNDONE" && <Alert color="gray">This import was undone. Its transactions, and the accounts and categories it created, were removed.</Alert>}

      {staged && (
        <Card withBorder>
          <Group justify="space-between" align="flex-start">
            <div>
              <Text fw={600}>Date order</Text>
              <Text size="sm" c="dimmed">
                {s.date_order_conflict
                  ? "The file mixes day-first and month-first dates. Choose how to read them."
                  : s.date_order_detected
                    ? `The dates read as ${s.date_order === "MDY" ? "month/day/year (Quicken's US setting)" : "day/month/year"}.`
                    : "Every date in this file could be read either way. Check the samples and confirm."}
              </Text>
              {s.date_samples && s.date_samples.length > 0 && (
                <Text size="xs" c="dimmed">
                  Samples as written by Quicken: {s.date_samples.join(", ")}
                </Text>
              )}
            </div>
            <SegmentedControl
              value={o.date_order ?? s.date_order}
              disabled={busy}
              onChange={(v) => setOpts.m.mutate({ date_order: v as "DMY" | "MDY" })}
              data={[
                { value: "DMY", label: "Day first (31/12)" },
                { value: "MDY", label: "Month first (12/31)" },
              ]}
            />
          </Group>
        </Card>
      )}

      {!s.date_order_conflict && (
        <>
          <SimpleGrid cols={{ base: 2, sm: 4, md: 8 }} spacing="xs">
            <Stat label="Transactions" value={s.counts.transactions} />
            <Stat label="Transfers paired" value={s.counts.transfers_matched} />
            <Stat label="Unpaired transfers" value={s.counts.transfers_unmatched} color={s.counts.transfers_unmatched ? "orange" : undefined} />
            <Stat label="Investment actions" value={s.counts.investment_actions} />
            <Stat label="Already in ledger" value={s.counts.duplicates} color={s.counts.duplicates ? "orange" : undefined} />
            <Stat label="Uncategorised" value={s.counts.uncategorised} />
            <Stat label="Voids skipped" value={s.counts.voids_skipped} />
            <Stat label="New payees" value={s.counts.new_payees} />
          </SimpleGrid>

          {s.warnings.length > 0 && (
            <Alert color="orange" title={`${s.warnings.length} thing${s.warnings.length > 1 ? "s" : ""} to check`}>
              <Spoiler maxHeight={90} showLabel="Show all" hideLabel="Show fewer">
                <Stack gap={2}>
                  {s.warnings.map((w, i) => (
                    <Text size="sm" key={i}>
                      {w}
                    </Text>
                  ))}
                </Stack>
              </Spoiler>
            </Alert>
          )}

          <Card withBorder p={0}>
            <Text fw={600} p="sm">
              Accounts
            </Text>
            <ScrollArea>
              <Table verticalSpacing={6} miw={820}>
                <Table.Thead>
                  <Table.Tr>
                    <Table.Th>In Quicken</Table.Th>
                    <Table.Th ta="right">Entries</Table.Th>
                    <Table.Th>Dates</Table.Th>
                    <Table.Th ta="right">Balance at end</Table.Th>
                    <Table.Th w={300}>In this app</Table.Th>
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {s.accounts.map((a) => (
                    <Table.Tr key={a.qif_name}>
                      <Table.Td>
                        <Text size="sm" fw={500}>
                          {a.qif_name}
                        </Text>
                        <Text size="xs" c="dimmed">
                          Quicken type: {a.qif_type}
                          {!a.in_file && " · no register in the file"}
                          {a.duplicates > 0 && ` · ${a.duplicates} already in the ledger`}
                        </Text>
                      </Table.Td>
                      <Table.Td ta="right">{a.txn_count.toLocaleString("en-MY")}</Table.Td>
                      <Table.Td>
                        <Text size="xs">{a.first_date ? `${formatDate(a.first_date)} – ${formatDate(a.last_date!)}` : ""}</Text>
                      </Table.Td>
                      <Table.Td ta="right">
                        <Money value={a.ending_balance} symbol={false} size="sm" />
                      </Table.Td>
                      <Table.Td>{o.accounts[a.qif_name] && accountChoice(a.qif_name, o.accounts[a.qif_name])}</Table.Td>
                    </Table.Tr>
                  ))}
                  {s.accounts
                    .filter((a) => a.holdings && a.holdings.length > 0)
                    .map((a) => (
                      <Table.Tr key={`${a.qif_name}-holdings`} bg="gray.0">
                        <Table.Td colSpan={5}>
                          <Group justify="space-between" align="flex-start">
                            <div>
                              <Text size="sm" fw={600}>
                                {a.qif_name}: holdings after import
                              </Text>
                              <Text size="xs" c="dimmed">
                                Compare with Quicken's Portfolio view (units and cost basis). Cash: {formatAmount(a.cash ?? "0")}
                              </Text>
                            </div>
                            <Select
                              size="xs"
                              w={240}
                              label="Cost of units sold"
                              data={[
                                { value: "AVERAGE", label: "Average cost (Malaysian practice)" },
                                { value: "FIFO", label: "FIFO (Quicken's default)" },
                              ]}
                              value={o.accounts[a.qif_name]?.cost_method ?? "AVERAGE"}
                              disabled={!staged || busy}
                              allowDeselect={false}
                              onChange={(v) => v && setOpts.m.mutate({ accounts: { [a.qif_name]: { ...o.accounts[a.qif_name], cost_method: v as "AVERAGE" | "FIFO" } } })}
                            />
                          </Group>
                          <Table fz="xs" verticalSpacing={1} mt={4} maw={560}>
                            <Table.Thead>
                              <Table.Tr>
                                <Table.Th>Security</Table.Th>
                                <Table.Th ta="right">Units</Table.Th>
                                <Table.Th ta="right">Cost</Table.Th>
                              </Table.Tr>
                            </Table.Thead>
                            <Table.Tbody>
                              {a.holdings!.map((h) => (
                                <Table.Tr key={h.security}>
                                  <Table.Td>{h.security}</Table.Td>
                                  <Table.Td ta="right">{Number(h.units).toLocaleString("en-MY", { maximumFractionDigits: 4 })}</Table.Td>
                                  <Table.Td ta="right">{formatAmount(h.cost)}</Table.Td>
                                </Table.Tr>
                              ))}
                            </Table.Tbody>
                          </Table>
                        </Table.Td>
                      </Table.Tr>
                    ))}
                </Table.Tbody>
              </Table>
            </ScrollArea>
          </Card>

          <Card withBorder p={0}>
            <Group justify="space-between" p="sm">
              <Text fw={600}>Categories</Text>
              <Text size="xs" c="dimmed">
                Quicken's names were matched to this app's categories where they mean the same thing. Change any you disagree with.
              </Text>
            </Group>
            <ScrollArea h={420}>
              <Table verticalSpacing={4} stickyHeader miw={700}>
                <Table.Thead>
                  <Table.Tr>
                    <Table.Th>In Quicken</Table.Th>
                    <Table.Th ta="right">Used</Table.Th>
                    <Table.Th ta="right">Total</Table.Th>
                    <Table.Th w={340}>In this app</Table.Th>
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {s.categories.map((c) => {
                    const m = o.categories[c.path];
                    if (!m) return null;
                    const value = m.action === "existing" ? String(m.account_id) : `new:${m.type}`;
                    return (
                      <Table.Tr key={c.path}>
                        <Table.Td>
                          <Text size="sm" pl={(c.path.split(":").length - 1) * 16}>
                            {c.path.split(":").pop()}
                          </Text>
                        </Table.Td>
                        <Table.Td ta="right">
                          <Text size="sm" c="dimmed">
                            {c.count || ""}
                          </Text>
                        </Table.Td>
                        <Table.Td ta="right">{c.count > 0 && <Money value={c.total} symbol={false} size="sm" />}</Table.Td>
                        <Table.Td>
                          <Select
                            size="xs"
                            data={catSelect}
                            value={value}
                            searchable
                            disabled={!staged || busy}
                            aria-label={`Category for ${c.path}`}
                            onChange={(v) => {
                              if (!v) return;
                              const change = v.startsWith("new:")
                                ? { action: "create" as const, account_id: null, type: v.slice(4) as "INCOME" | "EXPENSE" }
                                : { action: "existing" as const, account_id: Number(v), type: m.type };
                              setOpts.m.mutate({ categories: { [c.path]: change } });
                            }}
                          />
                        </Table.Td>
                      </Table.Tr>
                    );
                  })}
                </Table.Tbody>
              </Table>
            </ScrollArea>
          </Card>

          <Card withBorder p={0}>
            <Group justify="space-between" p="sm">
              <Text fw={600}>Balances at each year-end, after import</Text>
              <Text size="xs" c="dimmed">
                Compare with Quicken's Account Balances report as of 31 December of each year.
              </Text>
            </Group>
            <ScrollArea>
              <Table verticalSpacing={4} striped withColumnBorders style={{ fontSize: 13 }}>
                <Table.Thead>
                  <Table.Tr>
                    <Table.Th>Account</Table.Th>
                    {yearEnds.map((d) => (
                      <Table.Th key={d} ta="right">
                        {d.slice(0, 4)}
                      </Table.Th>
                    ))}
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {s.accounts.map((a) => (
                    <Table.Tr key={a.qif_name}>
                      <Table.Td style={{ whiteSpace: "nowrap" }}>{a.qif_name}</Table.Td>
                      {yearEnds.map((d) => (
                        <Table.Td key={d} ta="right">
                          <Money value={a.year_ends[d] ?? "0"} symbol={false} size="xs" />
                        </Table.Td>
                      ))}
                    </Table.Tr>
                  ))}
                </Table.Tbody>
              </Table>
            </ScrollArea>
          </Card>

          {staged && (
            <Group justify="space-between">
              <Checkbox
                label="Leave out transactions that are already in the ledger"
                checked={o.skip_duplicates}
                disabled={busy}
                onChange={(e) => setOpts.m.mutate({ skip_duplicates: e.currentTarget.checked })}
              />
              <Group>
                <Button variant="default" onClick={() => discard.m.mutate(undefined)} loading={discard.m.isPending}>
                  Discard
                </Button>
                <Button
                  loading={commit.m.isPending}
                  disabled={busy}
                  onClick={() => {
                    if (window.confirm(`Import ${s.counts.transactions.toLocaleString("en-MY")} transactions? You can undo the whole import later.`))
                      commit.m.mutate(undefined);
                  }}
                >
                  Import {s.counts.transactions.toLocaleString("en-MY")} transactions
                </Button>
              </Group>
            </Group>
          )}
        </>
      )}
    </Stack>
  );
}

function QifDone({ batch, onUndo, undoing }: { batch: QifBatch; onUndo: () => void; undoing: boolean }) {
  const qc = useQueryClient();
  const r = batch.result ?? {};
  const v = useQuery({ queryKey: ["verification", batch.id], queryFn: () => importsApi.verification(batch.id) });
  const [typed, setTyped] = useState<Record<string, Record<string, string>>>({});
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!v.data) return;
    const init: Record<string, Record<string, string>> = {};
    v.data.accounts.forEach((a) => (init[a.qif_name] = Object.fromEntries(a.years.map((y) => [y.date, y.quicken ?? ""]))));
    setTyped(init);
  }, [v.data]);
  const save = useMutation({
    mutationFn: () => importsApi.setVerification(batch.id, typed),
    onSuccess: (data) => {
      setError(null);
      qc.setQueryData(["verification", batch.id], data);
    },
    onError: (e: Error) => setError(e.message),
  });
  const years = v.data?.accounts[0]?.years.map((y) => y.date) ?? [];
  const checked = v.data?.accounts.flatMap((a) => a.years).filter((y) => y.difference !== null) ?? [];
  const off = checked.filter((y) => Number(y.difference) !== 0);

  return (
    <Stack>
      <Alert color="green" title="Imported">
        {n(r.transactions)} transactions, {n(r.accounts_created)} new accounts, {n(r.categories_created)} new categories and{" "}
        {n(r.payees_created)} new payees.
        {Number(r.duplicates_skipped) > 0 && ` ${r.duplicates_skipped} already in the ledger were left out.`}
      </Alert>
      <Card withBorder p={0}>
        <Group justify="space-between" p="sm">
          <div>
            <Text fw={600}>Check against Quicken</Text>
            <Text size="xs" c="dimmed">
              In Quicken, run Reports › Net Worth & Balances › Account Balances as of 31 Dec of each year, and type the figures in. Each
              figure should match to the sen. Investment accounts show cash plus cost here (Quicken shows market value); check their
              units and cost basis against Quicken's Portfolio view on the Investments page instead.
            </Text>
          </div>
          <Group>
            {checked.length > 0 && (
              <Badge color={off.length ? "red" : "green"} variant="light">
                {off.length ? `${off.length} of ${checked.length} differ` : `${checked.length} checked, all match`}
              </Badge>
            )}
            <Button size="xs" onClick={() => save.mutate()} loading={save.isPending}>
              Save and compare
            </Button>
          </Group>
        </Group>
        {error && (
          <Alert color="red" mx="sm" mb="sm">
            {error}
          </Alert>
        )}
        <ScrollArea>
          <Table verticalSpacing={4} withColumnBorders miw={900}>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Account</Table.Th>
                {years.map((d) => (
                  <Table.Th key={d} ta="right" miw={120}>
                    31/12/{d.slice(0, 4)}
                  </Table.Th>
                ))}
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {(v.data?.accounts ?? []).map((a) => (
                <Table.Tr key={a.qif_name}>
                  <Table.Td style={{ whiteSpace: "nowrap" }}>
                    <Text size="sm">{a.account_name}</Text>
                  </Table.Td>
                  {a.years.map((y) => {
                    const diff = y.difference === null ? null : Number(y.difference);
                    return (
                      <Table.Td key={y.date} ta="right">
                        <Money value={y.app} symbol={false} size="xs" />
                        <TextInput
                          size="xs"
                          mt={2}
                          placeholder="Quicken"
                          aria-label={`Quicken balance of ${a.account_name} on ${formatDate(y.date)}`}
                          value={typed[a.qif_name]?.[y.date] ?? ""}
                          styles={{ input: { textAlign: "right" } }}
                          error={diff !== null && diff !== 0}
                          onChange={(e) => {
                            const val = e.currentTarget.value;
                            setTyped((t) => ({ ...t, [a.qif_name]: { ...t[a.qif_name], [y.date]: val } }));
                          }}
                        />
                        {diff !== null && (
                          <Text size="xs" c={diff === 0 ? "green" : "red"}>
                            {diff === 0 ? "✓ matches" : `off by ${formatAmount(y.difference!)}`}
                          </Text>
                        )}
                      </Table.Td>
                    );
                  })}
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </ScrollArea>
      </Card>
      <Group justify="flex-end">
        <Button
          color="red"
          variant="default"
          loading={undoing}
          onClick={() => {
            if (window.confirm("Undo this whole import? Its transactions, and the accounts, categories and payees it created, are removed."))
              onUndo();
          }}
        >
          Undo this import
        </Button>
      </Group>
    </Stack>
  );
}

// ------------------------------------------------------------------------ bank statement CSV

type RowChoice = { include?: boolean; payee?: string; account_id?: number };

function CsvReview({ batch, accounts }: { batch: CsvBatch; accounts: Account[] }) {
  // A PDF statement was read into fixed columns: nothing to map.
  const fromPdf = /\.pdf$/i.test(batch.filename);
  const navigate = useNavigate();
  const s = batch.staged;
  const staged = batch.status === "STAGED";
  const [opts, setOpts] = useState<CsvOptions>(batch.options);
  const [profileName, setProfileName] = useState("");
  const [choices, setChoices] = useState<Record<string, RowChoice>>({});
  useEffect(() => setOpts(batch.options), [batch.options]);

  const apply = useBatchMutation(batch.id, (body: CsvOptions) => importsApi.setCsvOptions(batch.id, body));
  const commit = useBatchMutation(batch.id, () => importsApi.commit(batch.id, choices));
  const undo = useBatchMutation(batch.id, () => importsApi.undo(batch.id));
  const discard = useBatchMutation(batch.id, () => importsApi.discard(batch.id).then(() => navigate("/import")));
  const error = apply.error ?? commit.error ?? undo.error ?? discard.error;

  const account = accounts.find((a) => a.id === batch.account_id);
  const cats = useMemo(() => categoryOptions(accounts, batch.account_id ?? undefined), [accounts, batch.account_id]);
  const cols = s.columns.map((c, i) => ({ value: String(i), label: c }));
  const colSelect = (label: string, key: keyof CsvOptions) => (
    <Select
      size="xs"
      label={label}
      data={cols}
      value={opts[key] === null || opts[key] === undefined ? null : String(opts[key])}
      onChange={(v) => setOpts({ ...opts, [key]: v === null ? null : Number(v) })}
      clearable
      disabled={!staged}
    />
  );
  const rowValue = <K extends keyof RowChoice>(row: number, key: K, fallback: NonNullable<RowChoice[K]>) =>
    (choices[String(row)]?.[key] ?? fallback) as NonNullable<RowChoice[K]>;
  const choose = (row: number, patch: RowChoice) => setChoices((c) => ({ ...c, [String(row)]: { ...c[String(row)], ...patch } }));
  const included = s.rows.filter((r) => rowValue(r.row, "include", r.include)).length;
  const r = batch.result ?? {};

  return (
    <Stack maw={1200}>
      <Group justify="space-between">
        <div>
          <Title order={2}>Statement import</Title>
          <Text size="sm" c="dimmed">
            {batch.filename} into {account?.name ?? "(account removed)"}
            {s.first_date && s.last_date && ` · ${formatDate(s.first_date)} to ${formatDate(s.last_date)}`}
          </Text>
        </div>
        <Group>
          <StatusBadge status={batch.status} />
          <Button variant="default" component={Link} to="/import">
            Back
          </Button>
        </Group>
      </Group>
      {error && (
        <Alert color="red" role="alert">
          {error}
        </Alert>
      )}
      {batch.status === "COMMITTED" && (
        <Alert color="green" title="Imported">
          {String(r.transactions ?? 0)} transactions added, {String(r.transfers_completed ?? 0)} transfers completed, {String(r.skipped ?? 0)}{" "}
          rows left out.
          <Group mt="xs">
            <Button size="xs" variant="default" onClick={() => account && navigate(`/accounts/${account.id}`)}>
              Open register
            </Button>
            <Button
              size="xs"
              variant="default"
              color="red"
              loading={undo.m.isPending}
              onClick={() => window.confirm("Undo this statement import?") && undo.m.mutate(undefined)}
            >
              Undo
            </Button>
          </Group>
        </Alert>
      )}
      {batch.status === "UNDONE" && <Alert color="gray">This import was undone.</Alert>}

      {staged && !fromPdf && (
        <Card withBorder>
          <Text fw={600} mb="xs">
            Columns
          </Text>
          <SimpleGrid cols={{ base: 2, sm: 3, md: 6 }} spacing="xs">
            <Select
              size="xs"
              label="Separator"
              data={[
                { value: ",", label: "Comma ," },
                { value: ";", label: "Semicolon ;" },
                { value: "\t", label: "Tab" },
                { value: "|", label: "Bar |" },
              ]}
              value={opts.delimiter}
              onChange={(v) => v && setOpts({ ...opts, delimiter: v })}
            />
            <NumberInput size="xs" label="Lines before header" min={0} max={100} value={opts.skip_rows} onChange={(v) => setOpts({ ...opts, skip_rows: Number(v) || 0 })} />
            {colSelect("Date", "date_col")}
            <Select
              size="xs"
              label="Date order"
              data={[
                { value: "DMY", label: "Day/Month/Year" },
                { value: "MDY", label: "Month/Day/Year" },
                { value: "YMD", label: "Year-Month-Day" },
              ]}
              value={opts.date_order}
              onChange={(v) => v && setOpts({ ...opts, date_order: v as CsvOptions["date_order"] })}
            />
            <MultiSelect
              size="xs"
              label="Description"
              data={cols}
              value={opts.description_cols.map(String)}
              onChange={(v) => setOpts({ ...opts, description_cols: v.map(Number) })}
            />
            {colSelect("Reference", "reference_col")}
          </SimpleGrid>
          <Group mt="sm" align="flex-end" wrap="wrap">
            <SegmentedControl
              size="xs"
              value={opts.amount_mode}
              onChange={(v) => setOpts({ ...opts, amount_mode: v as "single" | "split" })}
              data={[
                { value: "single", label: "One amount column" },
                { value: "split", label: "Debit and credit columns" },
              ]}
            />
            {opts.amount_mode === "single" ? (
              colSelect("Amount", "amount_col")
            ) : (
              <>
                {colSelect("Debit (money out)", "debit_col")}
                {colSelect("Credit (money in)", "credit_col")}
              </>
            )}
            <Checkbox label="Flip signs (card statements)" checked={opts.negate} onChange={(e) => setOpts({ ...opts, negate: e.currentTarget.checked })} />
            <Checkbox label="First line is a header" checked={opts.has_header} onChange={(e) => setOpts({ ...opts, has_header: e.currentTarget.checked })} />
          </Group>
          <Group mt="sm" align="flex-end">
            <TextInput size="xs" label="Save this layout as" placeholder="e.g. Maybank2u" value={profileName} onChange={(e) => setProfileName(e.currentTarget.value)} />
            <Button size="xs" loading={apply.m.isPending} onClick={() => apply.m.mutate({ ...opts, save_profile: profileName.trim() || null })}>
              Apply
            </Button>
          </Group>
          <ScrollArea mt="sm">
            <Table withColumnBorders verticalSpacing={2} style={{ fontSize: 12 }}>
              <Table.Thead>
                <Table.Tr>
                  {s.columns.map((c, i) => (
                    <Table.Th key={i}>{c}</Table.Th>
                  ))}
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {s.preview.slice(0, 5).map((row, i) => (
                  <Table.Tr key={i}>
                    {s.columns.map((_, j) => (
                      <Table.Td key={j}>{row[j] ?? ""}</Table.Td>
                    ))}
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </ScrollArea>
        </Card>
      )}

      {s.warnings.filter((w) => w.startsWith("Checked:")).map((w) => (
        <Alert color="green" key={w}>
          {w}
        </Alert>
      ))}
      {s.warnings.some((w) => !w.startsWith("Checked:")) && (
        <Alert color="orange">
          {s.warnings
            .filter((w) => !w.startsWith("Checked:"))
            .map((w, i) => (
              <Text size="sm" key={i}>
                {w}
              </Text>
            ))}
        </Alert>
      )}

      <SimpleGrid cols={{ base: 2, sm: 5 }} spacing="xs">
        <Stat label="Rows" value={s.counts.rows} />
        <Stat label="New" value={s.counts.new} />
        <Stat label="Completes a transfer" value={s.counts.transfer} />
        <Stat label="Already in ledger" value={s.counts.duplicate} color={Number(s.counts.duplicate) ? "orange" : undefined} />
        <Card withBorder padding="xs">
          <Text size="xs" c="dimmed">
            In / out
          </Text>
          <Group gap={6}>
            <Money value={String(s.counts.money_in ?? "0")} symbol={false} fw={700} size="sm" />
            <Money value={String(s.counts.money_out ?? "0")} symbol={false} fw={700} size="sm" />
          </Group>
        </Card>
      </SimpleGrid>

      {s.rows.length > 0 && (
        <Card withBorder p={0}>
          <ScrollArea>
            <Table verticalSpacing={4} miw={980}>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th w={40} />
                  <Table.Th w={110}>Date</Table.Th>
                  <Table.Th>Bank description</Table.Th>
                  <Table.Th ta="right" w={110}>
                    Amount
                  </Table.Th>
                  <Table.Th w={220}>Payee</Table.Th>
                  <Table.Th w={260}>Category</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {s.rows.map((row) => {
                  const include = rowValue(row.row, "include", row.include);
                  return (
                    <Table.Tr key={row.row} opacity={include ? 1 : 0.5}>
                      <Table.Td>
                        <Checkbox
                          checked={include}
                          disabled={!staged}
                          aria-label={`Import row ${row.row}`}
                          onChange={(e) => choose(row.row, { include: e.currentTarget.checked })}
                        />
                      </Table.Td>
                      <Table.Td style={{ whiteSpace: "nowrap" }}>
                        <Text size="sm">{formatDate(row.date)}</Text>
                      </Table.Td>
                      <Table.Td>
                        <Text size="sm">{row.description}</Text>
                        {row.status !== "new" && (
                          <Badge size="xs" variant="light" color={row.status === "duplicate" ? "orange" : "blue"}>
                            {row.status === "duplicate" ? "Already in ledger" : "Transfer"}
                          </Badge>
                        )}{" "}
                        {row.note && (
                          <Text span size="xs" c="dimmed">
                            {row.note}
                          </Text>
                        )}
                        {row.rule_id && (
                          <Badge size="xs" variant="outline" ml={4}>
                            rule
                          </Badge>
                        )}
                      </Table.Td>
                      <Table.Td ta="right">
                        <Money value={row.amount} symbol={false} size="sm" />
                      </Table.Td>
                      <Table.Td>
                        {row.status === "transfer" && !choices[String(row.row)]?.account_id ? (
                          <Text size="xs" c="dimmed">
                            (from the other side)
                          </Text>
                        ) : (
                          <TextInput
                            size="xs"
                            disabled={!staged}
                            value={rowValue(row.row, "payee", row.payee)}
                            aria-label={`Payee for row ${row.row}`}
                            onChange={(e) => choose(row.row, { payee: e.currentTarget.value })}
                          />
                        )}
                      </Table.Td>
                      <Table.Td>
                        <Select
                          size="xs"
                          data={cats}
                          searchable
                          disabled={!staged}
                          placeholder={row.status === "transfer" ? "Completes the transfer" : undefined}
                          value={row.status === "transfer" && !choices[String(row.row)]?.account_id ? null : String(rowValue(row.row, "account_id", row.account_id))}
                          aria-label={`Category for row ${row.row}`}
                          onChange={(v) => v && choose(row.row, { account_id: Number(v) })}
                        />
                      </Table.Td>
                    </Table.Tr>
                  );
                })}
              </Table.Tbody>
            </Table>
          </ScrollArea>
        </Card>
      )}

      {staged && (
        <Group justify="flex-end">
          <Button variant="default" onClick={() => discard.m.mutate(undefined)}>
            Discard
          </Button>
          <Button loading={commit.m.isPending} disabled={!s.rows.length} onClick={() => commit.m.mutate(undefined)}>
            Import {included} rows
          </Button>
        </Group>
      )}
    </Stack>
  );
}
