import { Alert, Badge, Button, Card, Checkbox, FileButton, Group, List, SegmentedControl, Select, SimpleGrid, Stack, Table, Text, TextInput, Title } from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";

import { commuteApi, readScreens, type CommuteSettings, type ReadResult, type Trip } from "../api/commute";
import { ledgerApi } from "../api/ledger";
import { SpendingBars } from "../components/charts";
import { formatDate, formatMoney, monthLabel, todayMY } from "../lib";

const num = { fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" } as const;
const sgd = (v: string | number) => `S$ ${Number(v).toLocaleString("en-MY", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

export function CommutePage() {
  const q = useQuery({ queryKey: ["commute"], queryFn: commuteApi.report });
  const [editing, setEditing] = useState(false);
  const r = q.data;
  if (!r) return <Text c="dimmed">Loading…</Text>;
  const ready = !!r.card && !!r.settings.fare_category_id;
  return (
    <Stack>
      <Group justify="space-between">
        <Title order={2}>Commute</Title>
        {ready && (
          <Button size="xs" variant="default" onClick={() => setEditing((e) => !e)}>
            {editing ? "Close settings" : "Settings"}
          </Button>
        )}
      </Group>
      <Text size="sm" c="dimmed" maw={780}>
        Your SimplyGo card's bus and MRT trips. In the SimplyGo app, open your card's transaction history and take screenshots (it keeps
        180 days); upload them here. Your server reads each trip; you check them, and they're recorded in the card's account in SGD at the
        day's exchange rate. The same trip is never recorded twice, so overlapping screenshots are fine.
      </Text>
      {(!ready || editing) && <Setup current={r.settings} onDone={() => setEditing(false)} />}
      {ready && (
        <>
          <Upload />
          <Report />
        </>
      )}
    </Stack>
  );
}

function Setup({ current, onDone }: { current: CommuteSettings; onDone: () => void }) {
  const qc = useQueryClient();
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: ledgerApi.accounts });
  const [s, setS] = useState<CommuteSettings>(current);
  const [error, setError] = useState<string | null>(null);
  const list = accounts.data ?? [];
  useEffect(() => {
    if (!s.fare_category_id) {
      const pt = list.find((a) => a.type === "EXPENSE" && /public transport/i.test(a.full_name));
      if (pt) setS((x) => ({ ...x, fare_category_id: pt.id }));
    }
    if (!s.card_account_id) {
      const card = list.find((a) => a.type === "ASSET" && /simplygo|ez-?link/i.test(a.name));
      if (card) setS((x) => ({ ...x, card_account_id: card.id }));
    }
  }, [list, s.fare_category_id, s.card_account_id]);
  const create = useMutation({
    mutationFn: () => ledgerApi.createAccount({ name: "SimplyGo card", type: "ASSET", subtype: "EWALLET", currency: "SGD" }),
    onSuccess: async (a) => {
      setS((x) => ({ ...x, card_account_id: a.id }));
      await qc.invalidateQueries({ queryKey: ["accounts"] });
    },
    onError: (e: Error) => setError(e.message),
  });
  const save = useMutation({
    mutationFn: () => commuteApi.saveSettings(s),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["commute"] });
      onDone();
    },
    onError: (e: Error) => setError(e.message),
  });
  const opt = (pred: (a: (typeof list)[number]) => boolean) =>
    list.filter((a) => pred(a) && !a.is_closed).map((a) => ({ value: String(a.id), label: `${a.full_name}${a.currency !== "MYR" ? ` (${a.currency})` : ""}` }));
  return (
    <Card withBorder>
      <Stack gap="xs">
        <Text fw={600}>Set up</Text>
        {error && <Alert color="red">{error}</Alert>}
        <Group align="flex-end">
          <Select
            label="Your SimplyGo / EZ-Link card"
            data={opt((a) => a.type === "ASSET")}
            value={s.card_account_id ? String(s.card_account_id) : null}
            onChange={(v) => setS({ ...s, card_account_id: v ? Number(v) : null })}
            searchable
            w={300}
          />
          {!s.card_account_id && (
            <Button variant="light" loading={create.isPending} onClick={() => create.mutate()}>
              Create "SimplyGo card" (SGD)
            </Button>
          )}
        </Group>
        <Text size="xs" c="dimmed">
          Set its opening balance on the Accounts page to the card balance SimplyGo shows before your first screenshot, so the balances agree.
        </Text>
        <Group grow>
          <Select
            label="Fares go to"
            data={opt((a) => a.type === "EXPENSE")}
            value={s.fare_category_id ? String(s.fare_category_id) : null}
            onChange={(v) => setS({ ...s, fare_category_id: v ? Number(v) : null })}
            searchable
          />
          <Select
            label="Top-ups paid from"
            data={opt((a) => (a.type === "ASSET" || a.type === "LIABILITY") && a.id !== s.card_account_id)}
            value={s.topup_account_id ? String(s.topup_account_id) : null}
            onChange={(v) => setS({ ...s, topup_account_id: v ? Number(v) : null })}
            searchable
            clearable
          />
        </Group>
        <SegmentedControl
          value={s.group}
          onChange={(v) => setS({ ...s, group: v as CommuteSettings["group"] })}
          data={[
            { value: "day", label: "One transaction a day (trips in the memo)" },
            { value: "trip", label: "One transaction per trip" },
          ]}
        />
        <Group justify="flex-end">
          <Button onClick={() => save.mutate()} loading={save.isPending} disabled={!s.card_account_id || !s.fare_category_id}>
            Save
          </Button>
        </Group>
      </Stack>
    </Card>
  );
}

function Upload() {
  const qc = useQueryClient();
  const [result, setResult] = useState<ReadResult | null>(null);
  const [rows, setRows] = useState<(Trip & { include: boolean })[]>([]);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const read = useMutation({
    mutationFn: readScreens,
    onSuccess: (r) => {
      setResult(r);
      setRows(r.trips.map((t) => ({ ...t, include: !t.recorded })));
      setMsg(null);
    },
    onError: (e: Error) => setMsg({ ok: false, text: e.message }),
  });
  const record = useMutation({
    mutationFn: () => commuteApi.record(rows.filter((r) => r.include)),
    onSuccess: async (r) => {
      setMsg({ ok: true, text: `Recorded ${r.fares} trip${r.fares === 1 ? "" : "s"} and ${r.topups} top-up${r.topups === 1 ? "" : "s"}${r.skipped ? ` (${r.skipped} already recorded)` : ""}.` });
      setResult(null);
      setRows([]);
      await qc.invalidateQueries();
    },
    onError: (e: Error) => setMsg({ ok: false, text: e.message }),
  });
  const chosen = rows.filter((r) => r.include);
  const after = useMemo(() => {
    if (!result?.ledger_balance) return null;
    return chosen.reduce((b, t) => b + (t.kind === "TOPUP" ? 1 : -1) * Number(t.amount), Number(result.ledger_balance));
  }, [chosen, result]);
  const set = (i: number, patch: Partial<Trip & { include: boolean }>) => setRows(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  return (
    <Card withBorder>
      <Group justify="space-between">
        <Text fw={600}>Add trips from screenshots</Text>
        <FileButton onChange={(f) => f.length && read.mutate(f)} accept="image/*" multiple>
          {(props) => (
            <Button {...props} loading={read.isPending}>
              Choose screenshots
            </Button>
          )}
        </FileButton>
      </Group>
      {msg && (
        <Alert color={msg.ok ? "green" : "red"} mt="xs" py={6} withCloseButton onClose={() => setMsg(null)}>
          {msg.text}
        </Alert>
      )}
      {result && (
        <Stack gap="xs" mt="sm">
          {result.problems.length > 0 && (
            <Alert color="orange" py={6}>
              <List size="sm">
                {result.problems.map((p) => (
                  <List.Item key={p}>{p}</List.Item>
                ))}
              </List>
            </Alert>
          )}
          {result.balance && after !== null && (
            <Alert color={Math.abs(after - Number(result.balance)) < 0.005 ? "green" : "orange"} py={6}>
              SimplyGo shows a card balance of <b>{sgd(result.balance)}</b>; after recording these, the app will show <b>{sgd(after)}</b>.
              {Math.abs(after - Number(result.balance)) >= 0.005 &&
                " The difference is trips or top-ups not in these screenshots (or a different opening balance)."}
            </Alert>
          )}
          <Table verticalSpacing={3} fz="sm">
            <Table.Thead>
              <Table.Tr>
                <Table.Th w={30} />
                <Table.Th>Date</Table.Th>
                <Table.Th>Time</Table.Th>
                <Table.Th>Mode</Table.Th>
                <Table.Th>Route</Table.Th>
                <Table.Th ta="right">Amount</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {rows.map((t, i) => (
                <Table.Tr key={`${t.ref}-${i}`} style={{ opacity: t.include ? 1 : 0.55 }}>
                  <Table.Td>
                    <Checkbox checked={t.include} disabled={t.recorded} onChange={(e) => set(i, { include: e.currentTarget.checked })} aria-label="Include" />
                  </Table.Td>
                  <Table.Td style={num}>{formatDate(t.date)}</Table.Td>
                  <Table.Td style={num}>{t.time ?? ""}</Table.Td>
                  <Table.Td>
                    {t.kind === "TOPUP" ? (
                      <Badge variant="light" color="teal">
                        Top-up
                      </Badge>
                    ) : (
                      t.mode
                    )}
                    {t.recorded && (
                      <Text span size="xs" c="dimmed">
                        {" "}
                        already recorded
                      </Text>
                    )}
                  </Table.Td>
                  <Table.Td>
                    <TextInput size="xs" variant="unstyled" value={t.route ?? ""} onChange={(e) => set(i, { route: e.currentTarget.value || null })} aria-label="Route" />
                  </Table.Td>
                  <Table.Td ta="right" style={num} c={t.kind === "TOPUP" ? "teal.8" : undefined}>
                    {t.kind === "TOPUP" ? "+" : "−"}
                    {sgd(t.amount)}
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
          <Group justify="space-between">
            <Text size="xs" c="dimmed">
              Check the amounts against the screenshots; untick anything that was read wrongly and enter it by hand instead.
            </Text>
            <Button onClick={() => record.mutate()} loading={record.isPending} disabled={chosen.length === 0}>
              Record {chosen.length}
            </Button>
          </Group>
        </Stack>
      )}
    </Card>
  );
}

function Report() {
  const q = useQuery({ queryKey: ["commute"], queryFn: commuteApi.report });
  const r = q.data!;
  const stale = r.last_trip && (Date.parse(todayMY()) - Date.parse(r.last_trip)) / 86400000 > 14;
  return (
    <Stack>
      {stale && (
        <Alert color="blue" py={6}>
          The last trip recorded is from {formatDate(r.last_trip!)}. SimplyGo keeps 180 days of history: upload new screenshots now and then.
        </Alert>
      )}
      <SimpleGrid cols={{ base: 2, md: 4 }}>
        <Tile label={`${monthLabel(r.this_month.month)} so far`} value={sgd(r.this_month.cost)} note={formatMoney(r.this_month.myr)} />
        <Tile label="Trips this month" value={String(r.this_month.trips)} note={r.average_fare ? `${sgd(r.average_fare)} a trip on average` : ""} />
        <Tile label="Card balance" value={r.card ? sgd(r.card.balance) : "–"} note={r.card?.name ?? ""} />
        <Tile
          label="Last 6 months"
          value={sgd(r.months.reduce((s, m) => s + Number(m.cost), 0))}
          note={`${formatMoney(r.months.reduce((s, m) => s + Number(m.myr), 0).toFixed(2))}, ${r.months.reduce((s, m) => s + m.trips, 0)} trips`}
        />
      </SimpleGrid>
      <SimpleGrid cols={{ base: 1, md: 2 }}>
        <Card withBorder>
          <Text fw={600} mb="xs">
            Fares by month (S$)
          </Text>
          <SpendingBars data={r.months.map((m) => ({ name: monthLabel(m.month, true), actual: Number(m.cost), budget: 0 }))} />
        </Card>
        <Card withBorder>
          <Text fw={600} mb="xs">
            How you travel
          </Text>
          <Table verticalSpacing={3} fz="sm">
            <Table.Tbody>
              {r.modes.map((m) => (
                <Table.Tr key={m.mode}>
                  <Table.Td>{m.mode}</Table.Td>
                  <Table.Td ta="right">
                    {m.trips} trip{m.trips === 1 ? "" : "s"}
                  </Table.Td>
                  <Table.Td ta="right" style={num}>
                    {sgd(m.cost)}
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
          <Text fw={600} mt="sm" mb={4}>
            Most frequent routes
          </Text>
          <Table verticalSpacing={3} fz="sm">
            <Table.Tbody>
              {r.routes.map((x) => (
                <Table.Tr key={x.route}>
                  <Table.Td>{x.route}</Table.Td>
                  <Table.Td ta="right">{x.trips}×</Table.Td>
                  <Table.Td ta="right" style={num}>
                    {sgd(x.cost)}
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Card>
      </SimpleGrid>
      <Card withBorder p={0}>
        <Text fw={600} p="sm" pb={0}>
          Recent trips
        </Text>
        <Table verticalSpacing={3} fz="sm">
          <Table.Tbody>
            {r.recent.map((t, i) => (
              <Table.Tr key={i}>
                <Table.Td style={num}>{formatDate(t.date)}</Table.Td>
                <Table.Td style={num}>{t.time ?? ""}</Table.Td>
                <Table.Td>{t.kind === "TOPUP" ? "Top-up" : t.mode}</Table.Td>
                <Table.Td c="dimmed">{t.route}</Table.Td>
                <Table.Td ta="right" style={num} c={t.kind === "TOPUP" ? "teal.8" : undefined}>
                  {t.kind === "TOPUP" ? "+" : "−"}
                  {sgd(t.amount)}
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Card>
    </Stack>
  );
}

function Tile({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <Card withBorder>
      <Text size="sm" c="dimmed">
        {label}
      </Text>
      <Text fz={22} fw={700} style={num}>
        {value}
      </Text>
      {note && (
        <Text size="xs" c="dimmed">
          {note}
        </Text>
      )}
    </Card>
  );
}
