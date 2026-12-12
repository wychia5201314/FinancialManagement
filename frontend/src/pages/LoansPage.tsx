import {
  ActionIcon,
  Alert,
  Anchor,
  Badge,
  Button,
  Card,
  Group,
  Modal,
  NumberInput,
  Progress,
  ScrollArea,
  SegmentedControl,
  Select,
  SimpleGrid,
  Stack,
  Table,
  Tabs,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import { ledgerApi, type Account } from "../api/ledger";
import { loansApi, type Loan, type LoanDetail, type LoanInput, type ScheduleRow } from "../api/loans";
import { LoanChart } from "../components/charts";
import { DateField } from "../components/DateField";
import { Money } from "../components/Money";
import { formatDate, formatMoney, todayMY } from "../lib";

const LOAN_SUBTYPES = ["LOAN", "MORTGAGE", "HIRE_PURCHASE", "STUDY_LOAN", "OTHER_LIABILITY"];
const num = { fontVariantNumeric: "tabular-nums" } as const;

function years(months: number): string {
  const y = Math.floor(months / 12);
  const m = months % 12;
  return [y ? `${y} yr` : "", m ? `${m} mo` : ""].filter(Boolean).join(" ") || "0 mo";
}

export function LoansPage() {
  const { loanId } = useParams();
  return loanId ? <LoanDetailView id={Number(loanId)} /> : <LoanList />;
}

// --------------------------------------------------------------------------- list

function LoanList() {
  const loans = useQuery({ queryKey: ["loans"], queryFn: loansApi.list });
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: ledgerApi.accounts });
  const [adding, setAdding] = useState<number | "new" | null>(null);
  const withLoan = new Set((loans.data ?? []).map((l) => l.account_id));
  const missing = (accounts.data ?? []).filter((a) => a.type === "LIABILITY" && LOAN_SUBTYPES.includes(a.subtype) && !a.is_closed && !withLoan.has(a.id));
  return (
    <Stack>
      <Group justify="space-between">
        <Title order={2}>Loans</Title>
        <Button onClick={() => setAdding("new")}>Add loan details</Button>
      </Group>
      <Text size="sm" c="dimmed" maw={760}>
        Add the terms of a home loan, hire purchase or personal loan to see its schedule and payoff date, and to split each instalment
        into principal and interest automatically. What you owe always comes from the loan account's register.
      </Text>
      {missing.length > 0 && (
        <Alert color="blue" py="xs">
          <Group gap="xs">
            <Text size="sm">Loan accounts without details:</Text>
            {missing.map((a) => (
              <Button key={a.id} size="compact-sm" variant="light" onClick={() => setAdding(a.id)}>
                {a.name}
              </Button>
            ))}
          </Group>
        </Alert>
      )}
      <SimpleGrid cols={{ base: 1, md: 2 }}>
        {(loans.data ?? []).map((l) => (
          <LoanCard key={l.id} loan={l} />
        ))}
      </SimpleGrid>
      {loans.data && loans.data.length === 0 && missing.length === 0 && (
        <Alert color="gray">No loans yet. Add a loan account on the Accounts page (kind: home loan, hire purchase, personal loan or PTPTN) first.</Alert>
      )}
      <LoanModal opened={adding !== null} accountId={typeof adding === "number" ? adding : null} loan={null} onClose={() => setAdding(null)} />
    </Stack>
  );
}

function LoanCard({ loan: l }: { loan: Loan }) {
  return (
    <Card withBorder component={Link} to={`/loans/${l.id}`} style={{ textDecoration: "none", color: "inherit" }}>
      <Group justify="space-between" align="flex-start">
        <div>
          <Text fw={600}>{l.account}</Text>
          <Text size="xs" c="dimmed">
            {l.lender ? `${l.lender} · ` : ""}
            {l.method === "FLAT" ? "Flat rate (hire purchase)" : `Reducing balance, ${l.interest_basis === "DAILY" ? "daily" : "monthly"} rest`} ·{" "}
            {Number(l.rate_now)}% a year
          </Text>
        </div>
        <div style={{ textAlign: "right" }}>
          <Money value={l.owed} fw={700} fz={20} />
          <Text size="xs" c="dimmed">
            owed
          </Text>
        </div>
      </Group>
      <Progress value={l.paid_off_pct} mt="sm" radius="xl" aria-label={`${l.paid_off_pct}% paid off`} />
      <Group justify="space-between" mt={6}>
        <Text size="xs" c="dimmed">
          {l.paid_off_pct}% of {formatMoney(l.principal)} paid off
        </Text>
        <Text size="xs" c="dimmed">
          {l.payoff_date ? `Paid off ${formatDate(l.payoff_date)} (${years(l.months_left)} left)` : "Paid off"}
        </Text>
      </Group>
      <Group gap="lg" mt="xs">
        <Text size="sm">
          Instalment <b style={num}>{l.instalment_now ? formatMoney(l.instalment_now) : "–"}</b>
        </Text>
        <Text size="sm">
          Interest this year <b style={num}>{formatMoney(l.interest_paid_year)}</b>
        </Text>
      </Group>
      {l.problem && (
        <Alert color="orange" mt="xs" py={4}>
          {l.problem}
        </Alert>
      )}
    </Card>
  );
}

// --------------------------------------------------------------------------- detail

function LoanDetailView({ id }: { id: number }) {
  const q = useQuery({ queryKey: ["loan", id], queryFn: () => loansApi.get(id) });
  const [editing, setEditing] = useState(false);
  const l = q.data;
  if (!l) return <Text c="dimmed">{q.isError ? (q.error as Error).message : "Loading…"}</Text>;
  const toPoints = (rows: ScheduleRow[]) => rows.map((r) => ({ date: r.date, value: Number(r.balance) }));
  const original = [{ date: l.original[0]?.date ?? l.first_payment, value: Number(l.principal) }, ...toPoints(l.original)];
  const actual = l.history.map((h) => ({ date: h.date, value: Number(h.owed) }));
  const ahead = actual.length ? [actual[actual.length - 1], ...toPoints(l.ahead)] : toPoints(l.ahead);
  return (
    <Stack>
      <Group justify="space-between">
        <div>
          <Anchor component={Link} to="/loans" size="sm">
            ‹ Loans
          </Anchor>
          <Title order={2}>{l.account}</Title>
          <Text size="sm" c="dimmed">
            {l.lender ? `${l.lender} · ` : ""}
            {formatMoney(l.principal)} over {years(l.term_months)} from {formatDate(l.first_payment)} ·{" "}
            {l.method === "FLAT" ? "flat rate, Rule of 78" : `reducing balance, ${l.interest_basis === "DAILY" ? "daily" : "monthly"} rest`}
          </Text>
        </div>
        <Group>
          <Button variant="default" component={Link} to={`/accounts/${l.account_id}`}>
            Open register
          </Button>
          <Button variant="default" onClick={() => setEditing(true)}>
            Edit terms
          </Button>
        </Group>
      </Group>
      {l.problem && <Alert color="orange">{l.problem}</Alert>}
      <SimpleGrid cols={{ base: 2, md: 5 }}>
        <Stat label="Owed now" value={formatMoney(l.owed)} note={`${l.paid_off_pct}% paid off`} />
        <Stat label="Rate now" value={`${Number(l.rate_now)}%`} note={l.rate_changes.length ? `${l.rate_changes.length} rate change(s)` : "a year"} />
        <Stat label="Instalment" value={l.instalment_now ? formatMoney(l.instalment_now) : "–"} note={l.next_date ? `next ${formatDate(l.next_date)}` : ""} />
        <Stat label="Paid off" value={l.payoff_date ? formatDate(l.payoff_date) : "Done"} note={l.months_left ? `${years(l.months_left)} to go` : ""} />
        <Stat label="Interest" value={formatMoney(l.interest_left)} note={`still to pay · ${formatMoney(l.interest_paid)} paid so far`} />
      </SimpleGrid>
      {l.settlement && (
        <Alert color="gray" py="xs">
          Settling in full today: about <b>{formatMoney(l.settlement.amount)}</b>, after a Rule of 78 rebate of {formatMoney(l.settlement.rebate)} on
          interest not yet earned. Ask the lender for the exact figure.
        </Alert>
      )}
      <Card withBorder>
        <Text fw={600} mb="xs">
          What you owe over time
        </Text>
        <LoanChart original={original} actual={actual} ahead={ahead} />
      </Card>
      <SimpleGrid cols={{ base: 1, md: 2 }}>
        <PayCard loan={l} />
        <WhatIfCard loan={l} />
        <RatesCard loan={l} />
        <ScheduleCard loan={l} />
      </SimpleGrid>
      <Card withBorder p={0}>
        <Tabs defaultValue="ahead">
          <Tabs.List px="sm">
            <Tabs.Tab value="ahead">From today ({l.ahead.length})</Tabs.Tab>
            <Tabs.Tab value="original">Original schedule ({l.original.length})</Tabs.Tab>
          </Tabs.List>
          <Tabs.Panel value="ahead">
            <ScheduleTable rows={l.ahead} />
          </Tabs.Panel>
          <Tabs.Panel value="original">
            <ScheduleTable rows={l.original} />
          </Tabs.Panel>
        </Tabs>
      </Card>
      <LoanModal opened={editing} accountId={l.account_id} loan={l} onClose={() => setEditing(false)} />
    </Stack>
  );
}

function Stat({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <Card withBorder>
      <Text size="sm" c="dimmed">
        {label}
      </Text>
      <Text fz={20} fw={700} style={num}>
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

function ScheduleTable({ rows }: { rows: ScheduleRow[] }) {
  return (
    <ScrollArea h={380}>
      <Table verticalSpacing={2} fz="sm" stickyHeader>
        <Table.Thead>
          <Table.Tr>
            <Table.Th>#</Table.Th>
            <Table.Th>Date</Table.Th>
            <Table.Th ta="right">Rate</Table.Th>
            <Table.Th ta="right">Instalment</Table.Th>
            <Table.Th ta="right">Interest</Table.Th>
            <Table.Th ta="right">Principal</Table.Th>
            <Table.Th ta="right">Owed after</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {rows.map((r) => (
            <Table.Tr key={`${r.n}-${r.date}`}>
              <Table.Td>{r.n}</Table.Td>
              <Table.Td>{formatDate(r.date)}</Table.Td>
              <Table.Td ta="right" style={num}>
                {Number(r.rate)}%
              </Table.Td>
              <Table.Td ta="right" style={num}>
                {formatMoney(r.payment)}
              </Table.Td>
              <Table.Td ta="right" style={num}>
                {formatMoney(r.interest)}
              </Table.Td>
              <Table.Td ta="right" style={num}>
                {formatMoney(r.principal)}
              </Table.Td>
              <Table.Td ta="right" style={num}>
                {formatMoney(r.balance)}
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </ScrollArea>
  );
}

function moneyAccounts(accounts: Account[] | undefined, exclude?: number) {
  return (accounts ?? [])
    .filter((a) => (a.type === "ASSET" || a.type === "LIABILITY") && !a.is_closed && a.id !== exclude)
    .map((a) => ({ value: String(a.id), label: a.full_name }));
}

function PayCard({ loan }: { loan: LoanDetail }) {
  const qc = useQueryClient();
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: ledgerApi.accounts });
  const [when, setWhen] = useState(loan.next_date && loan.next_date <= todayMY() ? loan.next_date : todayMY());
  const [amount, setAmount] = useState("");
  const [from, setFrom] = useState<string | null>(loan.payment_account_id ? String(loan.payment_account_id) : null);
  const [done, setDone] = useState<string | null>(null);
  const preview = useQuery({
    queryKey: ["loan-split", loan.id, when, amount, loan.owed],
    queryFn: () => loansApi.split(loan.id, when, amount.trim() || undefined),
    enabled: !!when && Number(loan.owed) > 0,
    retry: false,
  });
  const pay = useMutation({
    mutationFn: () => loansApi.pay(loan.id, { date: when, amount: amount.trim() || null, from_account_id: from ? Number(from) : null }),
    onSuccess: async (r) => {
      setDone(`Recorded ${formatMoney(r.amount)}: principal ${formatMoney(r.principal)}, interest ${formatMoney(r.interest)}.`);
      setAmount("");
      await qc.invalidateQueries();
    },
  });
  const s = preview.data;
  return (
    <Card withBorder>
      <Text fw={600}>Record an instalment</Text>
      <Text size="xs" c="dimmed" mb="xs">
        Splits the payment into principal and interest from what is owed on that day.
      </Text>
      <Group grow align="flex-end">
        <DateField label="Paid on" value={when} onChange={(v) => v && setWhen(v)} />
        <TextInput label="Amount" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.currentTarget.value)} placeholder={s?.amount ?? loan.instalment_now ?? ""} />
      </Group>
      <Select label="Paid from" data={moneyAccounts(accounts.data, loan.account_id)} value={from} onChange={setFrom} searchable mt="xs" />
      {s && (
        <Text size="sm" mt="xs" style={num}>
          Instalment {s.instalment_no}: principal <b>{formatMoney(s.principal)}</b> + interest <b>{formatMoney(s.interest)}</b> ={" "}
          {formatMoney(s.amount)} · owed after {formatMoney(s.owed_after)}
        </Text>
      )}
      {preview.isError && (
        <Text size="sm" c="red.7" mt="xs">
          {(preview.error as Error).message}
        </Text>
      )}
      {pay.isError && (
        <Alert color="red" mt="xs" py={4}>
          {(pay.error as Error).message}
        </Alert>
      )}
      {done && (
        <Alert color="green" mt="xs" py={4}>
          {done}
        </Alert>
      )}
      <Group justify="flex-end" mt="sm">
        <Button onClick={() => pay.mutate()} loading={pay.isPending} disabled={!s || !from}>
          Record instalment
        </Button>
      </Group>
    </Card>
  );
}

function WhatIfCard({ loan }: { loan: LoanDetail }) {
  const [extra, setExtra] = useState("");
  const [lump, setLump] = useState("");
  const [args, setArgs] = useState({ extra: "", lump: "" });
  useEffect(() => {
    const t = setTimeout(() => setArgs({ extra, lump }), 400);
    return () => clearTimeout(t);
  }, [extra, lump]);
  const w = useQuery({
    queryKey: ["what-if", loan.id, args, loan.owed],
    queryFn: () => loansApi.whatIf(loan.id, args.extra, args.lump),
    enabled: Number(loan.owed) > 0 && (Number(args.extra) > 0 || Number(args.lump) > 0),
    retry: false,
  });
  const r = w.data;
  return (
    <Card withBorder>
      <Text fw={600}>What if I pay more?</Text>
      <Text size="xs" c="dimmed" mb="xs">
        Extra paid on a reducing-balance loan goes straight to principal, so you pay less interest and finish sooner.
      </Text>
      <Group grow>
        <TextInput label="Extra each month (RM)" inputMode="decimal" value={extra} onChange={(e) => setExtra(e.currentTarget.value)} placeholder="e.g. 500" />
        <TextInput label="One-off payment now (RM)" inputMode="decimal" value={lump} onChange={(e) => setLump(e.currentTarget.value)} placeholder="e.g. 20000" />
      </Group>
      {r && (
        <Stack gap={2} mt="sm">
          <Text size="sm">
            Paid off <b>{formatDate(r.new_payoff_date)}</b> instead of {r.payoff_date ? formatDate(r.payoff_date) : "–"}:{" "}
            <b>{years(r.months_saved)} sooner</b>.
          </Text>
          <Text size="sm">
            Interest still to pay {formatMoney(r.new_interest_left)} instead of {formatMoney(r.interest_left)}: <b>{formatMoney(r.interest_saved)} saved</b>.
          </Text>
          {r.note && (
            <Text size="xs" c="dimmed">
              {r.note}
            </Text>
          )}
          <Text size="xs" c="dimmed">
            Check your loan agreement first: some home loans charge a fee for early settlement in the first few years (lock-in period).
          </Text>
        </Stack>
      )}
      {w.isError && (
        <Text size="sm" c="red.7" mt="xs">
          {(w.error as Error).message}
        </Text>
      )}
    </Card>
  );
}

function RatesCard({ loan }: { loan: LoanDetail }) {
  const qc = useQueryClient();
  const [effective, setEffective] = useState(todayMY());
  const [rate, setRate] = useState("");
  const [inst, setInst] = useState("");
  const add = useMutation({
    mutationFn: () => loansApi.addRate(loan.id, { effective, annual_rate: rate, instalment: inst.trim() || null }),
    onSuccess: async () => {
      setRate("");
      setInst("");
      await qc.invalidateQueries();
    },
  });
  const del = useMutation({ mutationFn: (rid: number) => loansApi.removeRate(loan.id, rid), onSuccess: () => qc.invalidateQueries() });
  if (loan.method === "FLAT") {
    return (
      <Card withBorder>
        <Text fw={600}>Interest rate</Text>
        <Text size="sm" c="dimmed" mt="xs">
          A flat-rate loan keeps {Number(loan.annual_rate)}% for the whole term: total interest is fixed when the loan starts.
        </Text>
      </Card>
    );
  }
  return (
    <Card withBorder>
      <Text fw={600}>Rate changes</Text>
      <Text size="xs" c="dimmed" mb="xs">
        When the bank changes its base rate (after an OPR change), record the new rate. Leave the instalment empty to recalculate it to the
        original end date, or enter the new instalment from the bank's letter.
      </Text>
      <Stack gap={2}>
        <Text size="sm" style={num}>
          From {formatDate(loan.first_payment)}: {Number(loan.annual_rate)}%{loan.instalment ? `, instalment ${formatMoney(loan.instalment)}` : ""}
        </Text>
        {loan.rate_changes.map((c) => (
          <Group key={c.id} gap="xs">
            <Text size="sm" style={num}>
              From {formatDate(c.effective)}: {Number(c.annual_rate)}%{c.instalment ? `, instalment ${formatMoney(c.instalment)}` : ""}
            </Text>
            <ActionIcon size="sm" variant="subtle" color="red" aria-label={`Remove rate from ${formatDate(c.effective)}`} onClick={() => del.mutate(c.id)}>
              ✕
            </ActionIcon>
          </Group>
        ))}
      </Stack>
      <Group grow align="flex-end" mt="sm">
        <DateField label="From" value={effective} onChange={(v) => v && setEffective(v)} />
        <TextInput label="New rate (%)" inputMode="decimal" value={rate} onChange={(e) => setRate(e.currentTarget.value)} />
        <TextInput label="New instalment" inputMode="decimal" value={inst} onChange={(e) => setInst(e.currentTarget.value)} placeholder="optional" />
      </Group>
      {add.isError && (
        <Text size="sm" c="red.7" mt="xs">
          {(add.error as Error).message}
        </Text>
      )}
      <Group justify="flex-end" mt="xs">
        <Button size="xs" variant="light" onClick={() => add.mutate()} disabled={!rate.trim()} loading={add.isPending}>
          Add rate change
        </Button>
      </Group>
    </Card>
  );
}

function ScheduleCard({ loan }: { loan: LoanDetail }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [mode, setMode] = useState("reminder");
  const make = useMutation({
    mutationFn: () => loansApi.makeSchedule(loan.id, { auto_post: mode === "auto", remind_days: 5 }),
    onSuccess: () => qc.invalidateQueries(),
  });
  return (
    <Card withBorder>
      <Text fw={600}>Every month</Text>
      {loan.schedule_id ? (
        <>
          <Text size="sm" mt="xs">
            This loan's instalment is on your scheduled transactions. Each one is split into principal and interest when it is recorded.
          </Text>
          <Group justify="flex-end" mt="sm">
            <Button size="xs" variant="default" onClick={() => navigate("/schedules")}>
              Open scheduled transactions
            </Button>
          </Group>
        </>
      ) : (
        <>
          <Text size="xs" c="dimmed" mb="xs">
            Add the instalment to your scheduled transactions, so you never forget to record it.
          </Text>
          <SegmentedControl
            fullWidth
            value={mode}
            onChange={setMode}
            data={[
              { value: "reminder", label: "Remind me (dashboard)" },
              { value: "auto", label: "Record it automatically" },
            ]}
          />
          {make.isError && (
            <Text size="sm" c="red.7" mt="xs">
              {(make.error as Error).message}
            </Text>
          )}
          <Group justify="flex-end" mt="sm">
            <Button size="xs" onClick={() => make.mutate()} loading={make.isPending} disabled={!loan.payment_account_id || Number(loan.owed) <= 0}>
              Add to schedule
            </Button>
          </Group>
          {!loan.payment_account_id && (
            <Text size="xs" c="dimmed">
              Set the account it's paid from (Edit terms) first.
            </Text>
          )}
        </>
      )}
    </Card>
  );
}

// --------------------------------------------------------------------------- terms

function LoanModal({ opened, accountId, loan, onClose }: { opened: boolean; accountId: number | null; loan: Loan | null; onClose: () => void }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: ledgerApi.accounts });
  const blank: LoanInput = {
    account_id: 0,
    method: "REDUCING",
    interest_basis: "DAILY",
    principal: "",
    annual_rate: "",
    term_months: 360,
    first_payment: todayMY(),
    instalment: null,
    payment_account_id: null,
    interest_category_id: 0,
    lender: null,
    note: null,
  };
  const [f, setF] = useState<LoanInput>(blank);
  const [error, setError] = useState<string | null>(null);
  const loanAccounts = useMemo(
    () => (accounts.data ?? []).filter((a) => a.type === "LIABILITY" && LOAN_SUBTYPES.includes(a.subtype)),
    [accounts.data],
  );
  useEffect(() => {
    if (!opened) return;
    setError(null);
    if (loan) {
      const { account_id, method, interest_basis, principal, annual_rate, term_months, first_payment, instalment, payment_account_id, interest_category_id, lender, note } = loan;
      setF({ account_id, method, interest_basis, principal, annual_rate, term_months, first_payment, instalment, payment_account_id, interest_category_id, lender, note });
    } else {
      const acc = loanAccounts.find((a) => a.id === accountId);
      const interest = (accounts.data ?? []).find((a) => a.type === "EXPENSE" && /interest/i.test(a.full_name));
      setF({
        ...blank,
        account_id: accountId ?? 0,
        method: acc?.subtype === "HIRE_PURCHASE" || acc?.subtype === "STUDY_LOAN" ? "FLAT" : "REDUCING",
        interest_basis: acc?.subtype === "HIRE_PURCHASE" ? "MONTHLY" : "DAILY",
        principal: acc ? String(Math.abs(Number(acc.balance))) : "",
        term_months: acc?.subtype === "HIRE_PURCHASE" ? 108 : acc?.subtype === "MORTGAGE" ? 420 : 60,
        interest_category_id: interest?.id ?? 0,
      });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [opened, loan, accountId, accounts.data]);
  const save = useMutation({
    mutationFn: () => (loan ? loansApi.update(loan.id, f) : loansApi.create(f)),
    onSuccess: async (r) => {
      await qc.invalidateQueries();
      onClose();
      if (!loan) navigate(`/loans/${r.id}`);
    },
    onError: (e: Error) => setError(e.message),
  });
  const del = useMutation({
    mutationFn: () => loansApi.remove(loan!.id),
    onSuccess: async () => {
      await qc.invalidateQueries();
      onClose();
      navigate("/loans");
    },
  });
  const expense = (accounts.data ?? []).filter((a) => a.type === "EXPENSE" && !a.is_closed).map((a) => ({ value: String(a.id), label: a.full_name }));
  return (
    <Modal opened={opened} onClose={onClose} title={loan ? "Loan terms" : "Add loan details"} size="lg">
      <form
        onSubmit={(e) => {
          e.preventDefault();
          save.mutate();
        }}
      >
        <Stack>
          {error && <Alert color="red">{error}</Alert>}
          <Select
            label="Loan account"
            required
            data={loanAccounts.map((a) => ({ value: String(a.id), label: a.full_name }))}
            value={f.account_id ? String(f.account_id) : null}
            onChange={(v) => setF({ ...f, account_id: Number(v) })}
            disabled={!!loan}
          />
          <SegmentedControl
            value={f.method}
            onChange={(v) => setF({ ...f, method: v as LoanInput["method"], interest_basis: v === "FLAT" ? "MONTHLY" : f.interest_basis })}
            data={[
              { value: "REDUCING", label: "Reducing balance (home, personal loan)" },
              { value: "FLAT", label: "Flat rate (hire purchase, PTPTN)" },
            ]}
          />
          {f.method === "REDUCING" && (
            <Select
              label="Interest charged on"
              data={[
                { value: "DAILY", label: "Daily rest: balance × rate × days ÷ 365 (most home loans)" },
                { value: "MONTHLY", label: "Monthly rest: balance × rate ÷ 12" },
              ]}
              value={f.interest_basis}
              onChange={(v) => v && setF({ ...f, interest_basis: v as LoanInput["interest_basis"] })}
              allowDeselect={false}
            />
          )}
          <Group grow>
            <TextInput label="Amount borrowed (RM)" required inputMode="decimal" value={f.principal} onChange={(e) => setF({ ...f, principal: e.currentTarget.value })} />
            <TextInput label="Interest rate (% a year)" required inputMode="decimal" value={f.annual_rate} onChange={(e) => setF({ ...f, annual_rate: e.currentTarget.value })} />
            <NumberInput label="Term (months)" required min={1} max={600} value={f.term_months} onChange={(v) => setF({ ...f, term_months: Number(v) || 1 })} />
          </Group>
          <Group grow align="flex-end">
            <DateField label="First instalment" value={f.first_payment} onChange={(v) => v && setF({ ...f, first_payment: v })} />
            <TextInput
              label="Instalment from the bank (RM)"
              inputMode="decimal"
              value={f.instalment ?? ""}
              onChange={(e) => setF({ ...f, instalment: e.currentTarget.value.trim() || null })}
              placeholder="worked out if empty"
            />
          </Group>
          <Group grow>
            <Select
              label="Paid from"
              data={moneyAccounts(accounts.data, f.account_id)}
              value={f.payment_account_id ? String(f.payment_account_id) : null}
              onChange={(v) => setF({ ...f, payment_account_id: v ? Number(v) : null })}
              searchable
              clearable
            />
            <Select
              label="Interest category"
              required
              data={expense}
              value={f.interest_category_id ? String(f.interest_category_id) : null}
              onChange={(v) => setF({ ...f, interest_category_id: Number(v) })}
              searchable
            />
          </Group>
          <TextInput label="Lender" value={f.lender ?? ""} onChange={(e) => setF({ ...f, lender: e.currentTarget.value || null })} placeholder="e.g. Maybank, Public Bank" />
          <Group justify="space-between">
            {loan ? (
              <Button variant="subtle" color="red" onClick={() => window.confirm("Remove these loan details? The account and its transactions stay.") && del.mutate()}>
                Remove details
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
          {f.method === "FLAT" && (
            <Badge variant="light" color="gray" style={{ alignSelf: "flex-start" }}>
              Total interest = amount × rate × years, spread by the Rule of 78
            </Badge>
          )}
        </Stack>
      </form>
    </Modal>
  );
}
