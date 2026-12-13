import { ActionIcon, Alert, Anchor, Button, Card, Center, FileButton, Group, Loader, Modal, Progress, ScrollArea, Select, SimpleGrid, Stack, Table, Text, TextInput, Textarea, Tooltip } from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Fragment, useEffect, useState } from "react";

import { csvUrl, reportsApi, type ReliefRow, type TaxMapping } from "../api/reports";
import { attachmentsApi, fileUrl, uploadAttachment } from "../api/attachments";
import { ledgerApi } from "../api/ledger";
import { ACCEPT } from "../components/Attachments";
import { shrinkImage } from "../image";
import { Money } from "../components/Money";
import { VIZ } from "../components/charts";
import { centsToString, formatAmount, formatDate, formatMoney, parseCents, todayMY } from "../lib";
import { ReportHeader } from "./ReportsPage";

const num = { fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" } as const;

export function TaxReliefReport() {
  const qc = useQueryClient();
  const years = useQuery({ queryKey: ["tax-years"], queryFn: reportsApi.taxYears });
  const [ya, setYa] = useState<number | null>(null);
  useEffect(() => {
    if (ya === null && years.data?.length) {
      const last = Number(todayMY().slice(0, 4)) - 1; // YA is usually filed for last year
      setYa(years.data.includes(last) ? last : years.data[0]);
    }
  }, [years.data, ya]);
  const report = useQuery({ queryKey: ["tax", ya], queryFn: () => reportsApi.taxReport(ya!), enabled: ya !== null });
  const [open, setOpen] = useState<string | null>(null);
  const [editing, setEditing] = useState<ReliefRow | null>(null);
  const [error, setError] = useState<string | null>(null);
  const next = years.data?.length ? Math.max(...years.data) + 1 : null;
  const copy = useMutation({
    mutationFn: () => reportsApi.copyTaxYear(next!, next! - 1),
    onSuccess: async () => {
      await qc.invalidateQueries();
      setYa(next);
    },
    onError: (e: Error) => setError(e.message),
  });

  const r = report.data;
  return (
    <Stack>
      <ReportHeader
        title={`Tax reliefs, YA ${ya ?? ""}`}
        subtitle={ya ? `Income year 1 Jan to 31 Dec ${ya}` : ""}
        csv={ya ? csvUrl(`/tax/${ya}/report`, {}) : undefined}
        extra={
          <>
            <Select
              size="xs"
              w={110}
              data={(years.data ?? []).map((y) => ({ value: String(y), label: `YA ${y}` }))}
              value={ya ? String(ya) : null}
              onChange={(v) => v && setYa(Number(v))}
              aria-label="Year of assessment"
              allowDeselect={false}
            />
            {next && (
              <Button size="xs" variant="default" loading={copy.isPending} onClick={() => copy.mutate()}>
                Start YA {next}
              </Button>
            )}
          </>
        }
      />
      {error && (
        <Alert color="red" withCloseButton onClose={() => setError(null)}>
          {error}
        </Alert>
      )}
      {!r ? (
        <Center py="xl">{report.error ? <Text c="red">{report.error.message}</Text> : <Loader />}</Center>
      ) : (
        <>
          <SimpleGrid cols={{ base: 1, sm: 3 }}>
            <Card withBorder>
              <Text size="sm" c="dimmed">
                Total reliefs you can claim
              </Text>
              <Money value={r.total_claimable} fz={26} fw={700} />
              <Text size="xs" c="dimmed">
                Deducted from total income before tax is worked out.
              </Text>
            </Card>
            <Card withBorder>
              <Text size="sm" c="dimmed">
                Receipts kept
              </Text>
              <Text fz={26} fw={700} style={num}>
                {r.evidence.with_receipt} of {r.evidence.transactions}
              </Text>
              <Progress
                value={r.evidence.transactions ? (r.evidence.with_receipt / r.evidence.transactions) * 100 : 0}
                size="sm"
                radius="xl"
                color={r.evidence.missing ? VIZ.warning : VIZ.good}
                aria-label="Share of claims with a receipt"
              />
              <Group justify="space-between" mt={6} className="no-print">
                <Text size="xs" c="dimmed">
                  {r.evidence.missing ? `${r.evidence.missing} without a receipt` : "Every claim has a receipt"}
                </Text>
                <Button size="compact-xs" variant="light" component="a" href={`/api/tax/${r.ya}/receipts.zip`}>
                  Download all (ZIP)
                </Button>
              </Group>
            </Card>
            <Card withBorder>
              <Text size="sm" fw={600}>
                Before you file
              </Text>
              <Text size="xs" c="dimmed">
                The caps are editable defaults taken from published YA {r.ya} guides; check each against LHDN's official relief list for YA {r.ya} (the
                Budget changes them). Keep receipts for 7 years. Click a relief to see the transactions behind it. EPF (employee share) and your
                children's reliefs are entered by hand below.
              </Text>
            </Card>
          </SimpleGrid>
          <Card withBorder p={0}>
            <ScrollArea>
              <Table verticalSpacing={4} miw={820} highlightOnHover>
                <Table.Thead>
                  <Table.Tr>
                    <Table.Th>Relief</Table.Th>
                    <Table.Th ta="right">Cap</Table.Th>
                    <Table.Th ta="right">From spending</Table.Th>
                    <Table.Th ta="right">From accounts</Table.Th>
                    <Table.Th ta="right">By hand</Table.Th>
                    <Table.Th ta="right">Claimable</Table.Th>
                    <Table.Th w={150}>Used of cap</Table.Th>
                    <Table.Th ta="center">Receipts</Table.Th>
                    <Table.Th w={40} className="no-print" />
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {r.reliefs.map((x) => {
                    const cap = x.cap === null ? null : Number(x.cap);
                    const pct = cap ? Math.min((Number(x.claimable) / cap) * 100, 100) : null;
                    const over = x.over_cap !== null && Number(x.over_cap) > 0;
                    const hasDetail = x.receipts.length > 0;
                    return (
                      <Fragment key={x.code}>
                        <Table.Tr
                          onClick={() => hasDetail && setOpen(open === x.code ? null : x.code)}
                          style={{ cursor: hasDetail ? "pointer" : undefined }}
                          aria-expanded={hasDetail ? open === x.code : undefined}
                        >
                          <Table.Td>
                            <Group gap={6} wrap="nowrap" pl={x.parent_code ? 20 : 0}>
                              {hasDetail && (
                                <Text size="xs" c="dimmed" w={10} className="no-print">
                                  {open === x.code ? "▾" : "▸"}
                                </Text>
                              )}
                              <div>
                                <Text size="sm" fw={x.parent_code ? 400 : 500}>
                                  {x.name}
                                </Text>
                                {x.kind === "AUTO" && (
                                  <Text size="xs" c="dimmed">
                                    Given automatically
                                  </Text>
                                )}
                                {x.parent_code && (
                                  <Text size="xs" c="dimmed">
                                    Sub-limit within the relief above
                                  </Text>
                                )}
                              </div>
                            </Group>
                          </Table.Td>
                          <Table.Td ta="right">
                            <Text size="sm" style={num} c="dimmed">
                              {x.cap === null ? "no limit" : formatAmount(x.cap)}
                            </Text>
                          </Table.Td>
                          <Table.Td ta="right">{cell(x.from_spending)}</Table.Td>
                          <Table.Td ta="right">{cell(x.from_accounts)}</Table.Td>
                          <Table.Td ta="right">{cell(x.manual)}</Table.Td>
                          <Table.Td ta="right">
                            <Text size="sm" fw={700} style={num}>
                              {Number(x.claimable) ? formatAmount(x.claimable) : "–"}
                            </Text>
                          </Table.Td>
                          <Table.Td>
                            {pct !== null && x.kind !== "AUTO" && Number(x.claimed) > 0 && (
                              <Stack gap={2}>
                                <Progress value={pct} size="sm" radius="xl" color={over ? VIZ.warning : VIZ.series1} aria-label={`${pct.toFixed(0)}% of cap`} />
                                <Text size="xs" c="dimmed">
                                  {over ? (
                                    <>
                                      <Text span c={VIZ.warning} fw={700}>
                                        ●
                                      </Text>{" "}
                                      Cap reached; {formatMoney(x.over_cap!)} not claimable
                                    </>
                                  ) : (
                                    `${formatMoney(x.unused!)} left`
                                  )}
                                </Text>
                              </Stack>
                            )}
                          </Table.Td>
                          <Table.Td ta="center">
                            {x.receipts.length > 0 && (
                              <Text size="xs" style={num} c={x.missing_receipts ? "orange.8" : "teal.8"} fw={600}>
                                {x.missing_receipts ? `${x.with_receipt}/${x.receipts.length}` : "✓ all"}
                              </Text>
                            )}
                          </Table.Td>
                          <Table.Td className="no-print">
                            <Tooltip label="Edit name, cap or note">
                              <ActionIcon
                                variant="subtle"
                                color="gray"
                                aria-label={`Edit ${x.name}`}
                                onClick={(e) => {
                                  e.stopPropagation();
                                  setEditing(x);
                                }}
                              >
                                ✎
                              </ActionIcon>
                            </Tooltip>
                          </Table.Td>
                        </Table.Tr>
                        {open === x.code && (
                          <Table.Tr>
                            <Table.Td colSpan={9} bg="gray.0">
                              <Table verticalSpacing={2} fz="xs">
                                <Table.Tbody>
                                  {x.receipts.map((rc, i) => (
                                    <Table.Tr key={i}>
                                      <Table.Td w={100}>{formatDate(rc.date)}</Table.Td>
                                      <Table.Td>{rc.payee}</Table.Td>
                                      <Table.Td c="dimmed">{rc.category}</Table.Td>
                                      <Table.Td c="dimmed">{[rc.memo, rc.reference].filter(Boolean).join(" · ")}</Table.Td>
                                      <Table.Td ta="right" style={num}>
                                        {formatAmount(rc.amount)}
                                      </Table.Td>
                                      <Table.Td w={150} className="no-print">
                                        <ReceiptCell txnId={rc.txn_id} count={rc.attachments} />
                                      </Table.Td>
                                    </Table.Tr>
                                  ))}
                                </Table.Tbody>
                              </Table>
                            </Table.Td>
                          </Table.Tr>
                        )}
                      </Fragment>
                    );
                  })}
                </Table.Tbody>
              </Table>
            </ScrollArea>
          </Card>
          <SimpleGrid cols={{ base: 1, lg: 2 }} className="no-print">
            <ManualClaims ya={r.ya} reliefs={r.reliefs} claims={r.claims} />
            <Links reliefs={r.reliefs} />
          </SimpleGrid>
        </>
      )}
      <EditRelief ya={ya} relief={editing} onClose={() => setEditing(null)} />
    </Stack>
  );
}

/** A claim's receipt: a link to it, or a button to attach one now. */
function ReceiptCell({ txnId, count }: { txnId: number; count: number }) {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["attachments", txnId], queryFn: () => attachmentsApi.forTxn(txnId), enabled: count > 0 });
  const add = useMutation({
    mutationFn: async (f: File) => {
      const { blob, name } = await shrinkImage(f);
      await uploadAttachment(blob, name, { txnId, read: false });
    },
    onSuccess: () => qc.invalidateQueries(),
  });
  if (count > 0)
    return (
      <Group gap={4}>
        {(list.data ?? []).map((a) => (
          <Anchor key={a.id} href={fileUrl(a.id)} target="_blank" rel="noopener" size="xs">
            📎 {a.content_type === "application/pdf" ? "PDF" : "photo"}
          </Anchor>
        ))}
      </Group>
    );
  return (
    <Group gap={6} wrap="nowrap">
      <Text size="xs" c="orange.8">
        missing
      </Text>
      <FileButton onChange={(f) => f && add.mutate(f)} accept={ACCEPT}>
        {(props) => (
          <Button {...props} size="compact-xs" variant="subtle" loading={add.isPending}>
            Attach
          </Button>
        )}
      </FileButton>
    </Group>
  );
}

function cell(v: string) {
  return (
    <Text size="sm" style={num} c={Number(v) ? undefined : "dimmed"}>
      {Number(v) ? formatAmount(v) : "–"}
    </Text>
  );
}

function ManualClaims({ ya, reliefs, claims }: { ya: number; reliefs: ReliefRow[]; claims: { id: number; relief_code: string; amount: string; note: string | null }[] }) {
  const qc = useQueryClient();
  const [code, setCode] = useState<string | null>("EPF");
  const [amount, setAmount] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  const names = new Map(reliefs.map((r) => [r.code, r.name]));
  const add = useMutation({
    mutationFn: () => reportsApi.addClaim(ya, { relief_code: code!, amount: centsToString(parseCents(amount)!), note: note.trim() || null }),
    onSuccess: async () => {
      setAmount("");
      setNote("");
      setError(null);
      await qc.invalidateQueries({ queryKey: ["tax"] });
    },
    onError: (e: Error) => setError(e.message),
  });
  const del = useMutation({ mutationFn: reportsApi.deleteClaim, onSuccess: () => qc.invalidateQueries({ queryKey: ["tax"] }) });
  const ok = !!code && parseCents(amount) !== null && parseCents(amount)! > 0;
  return (
    <Card withBorder>
      <Text fw={600}>Entered by hand</Text>
      <Text size="xs" c="dimmed" mb="xs">
        For reliefs that don't come from your transactions: EPF from your EA form, each child, spouse, disability.
      </Text>
      {error && (
        <Alert color="red" py={4} mb="xs">
          {error}
        </Alert>
      )}
      <Group align="flex-end" wrap="wrap" gap="xs">
        <Select
          label="Relief"
          size="xs"
          w={220}
          data={reliefs.filter((r) => r.kind === "CLAIM").map((r) => ({ value: r.code, label: r.name }))}
          value={code}
          onChange={setCode}
          searchable
        />
        <TextInput label="Amount" size="xs" w={110} value={amount} onChange={(e) => setAmount(e.currentTarget.value)} />
        <TextInput label="Note" size="xs" w={150} placeholder="e.g. EA form, child's name" value={note} onChange={(e) => setNote(e.currentTarget.value)} />
        <Button size="xs" disabled={!ok} loading={add.isPending} onClick={() => add.mutate()}>
          Add
        </Button>
      </Group>
      <Table verticalSpacing={2} mt="sm" fz="sm">
        <Table.Tbody>
          {claims.map((c) => (
            <Table.Tr key={c.id}>
              <Table.Td>{names.get(c.relief_code) ?? c.relief_code}</Table.Td>
              <Table.Td c="dimmed">{c.note}</Table.Td>
              <Table.Td ta="right" style={num}>
                {formatAmount(c.amount)}
              </Table.Td>
              <Table.Td w={30}>
                <ActionIcon size="sm" variant="subtle" color="red" aria-label={`Remove ${c.note ?? c.relief_code}`} onClick={() => del.mutate(c.id)}>
                  ✕
                </ActionIcon>
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Card>
  );
}

function Links({ reliefs }: { reliefs: ReliefRow[] }) {
  const qc = useQueryClient();
  const maps = useQuery({ queryKey: ["tax-maps"], queryFn: reportsApi.mappings });
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: ledgerApi.accounts });
  const tags = useQuery({ queryKey: ["tags-detail"], queryFn: reportsApi.tagsDetail });
  const [kind, setKind] = useState<TaxMapping["kind"]>("category");
  const [source, setSource] = useState<string | null>(null);
  const [code, setCode] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const names = new Map(reliefs.map((r) => [r.code, r.name]));
  const set = useMutation({
    mutationFn: ({ k, id, c }: { k: TaxMapping["kind"]; id: number; c: string | null }) => reportsApi.setMapping(k, id, c),
    onSuccess: async () => {
      setSource(null);
      setError(null);
      await qc.invalidateQueries({ queryKey: ["tax-maps"] });
      await qc.invalidateQueries({ queryKey: ["tax"] });
    },
    onError: (e: Error) => setError(e.message),
  });
  const sources =
    kind === "tag"
      ? (tags.data ?? []).map((t) => ({ value: String(t.id), label: t.name }))
      : (accounts.data ?? [])
          .filter((a) => (kind === "category" ? a.type === "EXPENSE" : a.type === "ASSET" && !a.is_system))
          .sort((a, b) => a.full_name.localeCompare(b.full_name))
          .map((a) => ({ value: String(a.id), label: a.full_name }));
  return (
    <Card withBorder>
      <Text fw={600}>What counts towards each relief</Text>
      <Text size="xs" c="dimmed" mb="xs">
        Spending in a linked category (and its subcategories) counts. A tag overrides the category, e.g. tag a phone bought under Personal as
        "Lifestyle relief". Deposits into PRS and SSPN accounts count on their own (SSPN net of withdrawals).
      </Text>
      {error && (
        <Alert color="red" py={4} mb="xs">
          {error}
        </Alert>
      )}
      <Group align="flex-end" wrap="wrap" gap="xs">
        <Select
          label="Link a"
          size="xs"
          w={110}
          data={[
            { value: "category", label: "Category" },
            { value: "tag", label: "Tag" },
            { value: "account", label: "Account" },
          ]}
          value={kind}
          onChange={(v) => {
            if (v) setKind(v as TaxMapping["kind"]);
            setSource(null);
          }}
          allowDeselect={false}
        />
        <Select label="Which" size="xs" w={200} data={sources} value={source} onChange={setSource} searchable />
        <Select label="To relief" size="xs" w={200} data={reliefs.filter((r) => r.kind === "CLAIM").map((r) => ({ value: r.code, label: r.name }))} value={code} onChange={setCode} searchable />
        <Button size="xs" disabled={!source || !code} loading={set.isPending} onClick={() => set.mutate({ k: kind, id: Number(source), c: code })}>
          Link
        </Button>
      </Group>
      <Table verticalSpacing={2} mt="sm" fz="sm">
        <Table.Tbody>
          {(maps.data ?? []).map((m) => (
            <Table.Tr key={m.id}>
              <Table.Td>
                <Text size="xs" c="dimmed" span>
                  {m.kind}{" "}
                </Text>
                {m.label}
              </Table.Td>
              <Table.Td c="dimmed">→ {names.get(m.relief_code) ?? m.relief_code}</Table.Td>
              <Table.Td w={30}>
                <ActionIcon size="sm" variant="subtle" color="red" aria-label={`Unlink ${m.label}`} onClick={() => set.mutate({ k: m.kind, id: m.source_id, c: null })}>
                  ✕
                </ActionIcon>
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Card>
  );
}

function EditRelief({ ya, relief, onClose }: { ya: number | null; relief: ReliefRow | null; onClose: () => void }) {
  const qc = useQueryClient();
  const [name, setName] = useState("");
  const [cap, setCap] = useState("");
  const [note, setNote] = useState("");
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!relief) return;
    setName(relief.name);
    setCap(relief.cap ?? "");
    setNote(relief.note ?? "");
    setError(null);
  }, [relief]);
  const capCents = cap.trim() === "" ? null : parseCents(cap);
  const save = useMutation({
    mutationFn: () =>
      reportsApi.updateRelief(ya!, relief!.code, {
        name: name.trim(),
        cap: capCents === null ? null : centsToString(capCents),
        note: note.trim() || null,
      }),
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["tax"] });
      onClose();
    },
    onError: (e: Error) => setError(e.message),
  });
  return (
    <Modal opened={!!relief} onClose={onClose} title={relief ? `YA ${ya}: ${relief.code}` : ""}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <Stack>
          {error && <Alert color="red">{error}</Alert>}
          <TextInput label="Name" value={name} onChange={(e) => setName(e.currentTarget.value)} required />
          <TextInput
            label="Cap (RM)"
            description="Leave empty for no limit. Changing this year's cap leaves other years alone."
            value={cap}
            onChange={(e) => setCap(e.currentTarget.value)}
            error={cap.trim() !== "" && capCents === null ? "Enter an amount, e.g. 2,500" : undefined}
          />
          <Textarea label="Note" value={note} onChange={(e) => setNote(e.currentTarget.value)} autosize minRows={2} />
          <Group justify="flex-end">
            <Button variant="default" onClick={onClose}>
              Cancel
            </Button>
            <Button type="submit" loading={save.isPending} disabled={cap.trim() !== "" && capCents === null}>
              Save
            </Button>
          </Group>
        </Stack>
      </form>
    </Modal>
  );
}
