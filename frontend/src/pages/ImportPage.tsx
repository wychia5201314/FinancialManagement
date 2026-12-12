import { Alert, Anchor, Badge, Button, Card, FileInput, Group, List, PasswordInput, Select, Stack, Table, Tabs, Text, Title } from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import { ApiError } from "../api/client";
import { importsApi, type BatchListItem } from "../api/imports";
import { ledgerApi } from "../api/ledger";
import { isMoneyAccount } from "../accountKinds";

const STATUS_COLOR: Record<string, string> = { STAGED: "yellow", COMMITTED: "green", UNDONE: "gray" };
const STATUS_LABEL: Record<string, string> = { STAGED: "Waiting for review", COMMITTED: "Imported", UNDONE: "Undone" };

function when(iso: string | null): string {
  if (!iso) return "";
  return new Date(iso).toLocaleString("en-MY", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kuala_Lumpur" });
}

export function ImportPage() {
  return (
    <Stack maw={1000}>
      <Group justify="space-between">
        <Title order={2}>Import</Title>
        <Anchor component={Link} to="/rules" size="sm">
          Categorisation rules
        </Anchor>
      </Group>
      <Tabs defaultValue="qif" keepMounted={false}>
        <Tabs.List>
          <Tabs.Tab value="qif">Quicken (QIF)</Tabs.Tab>
          <Tabs.Tab value="csv">Bank statement (CSV or PDF)</Tabs.Tab>
          <Tabs.Tab value="history">History</Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value="qif" pt="md">
          <QifUpload />
        </Tabs.Panel>
        <Tabs.Panel value="csv" pt="md">
          <CsvUpload />
        </Tabs.Panel>
        <Tabs.Panel value="history" pt="md">
          <History />
        </Tabs.Panel>
      </Tabs>
    </Stack>
  );
}

function QifUpload() {
  const navigate = useNavigate();
  const [file, setFile] = useState<File | null>(null);
  const upload = useMutation({
    mutationFn: (f: File) => importsApi.uploadQif(f),
    onSuccess: (b) => navigate(`/import/${b.id}`),
  });
  return (
    <Stack>
      <Card withBorder>
        <Text fw={600} mb="xs">
          Export from Quicken for Windows
        </Text>
        <List type="ordered" size="sm" spacing={4}>
          <List.Item>In Quicken, choose File › Export › QIF File.</List.Item>
          <List.Item>
            For "Quicken account to export from", choose <b>&lt;All Accounts&gt;</b>, and the full date range (all 10 years).
          </List.Item>
          <List.Item>Tick Transactions, Account list, Category list and Classes. Memorized payees are not needed.</List.Item>
          <List.Item>Save the .QIF file, then choose it below. Nothing is written until you review and press Import.</List.Item>
        </List>
        <Text size="sm" c="dimmed" mt="xs">
          Investment accounts are listed but their holdings arrive in Phase 5; money moved in and out of them is kept.
        </Text>
      </Card>
      {upload.error && (
        <Alert color="red" role="alert">
          {upload.error.message}
        </Alert>
      )}
      <Group align="flex-end">
        <FileInput label="QIF file" placeholder="Choose a .qif file" accept=".qif,.QIF" value={file} onChange={setFile} w={360} clearable />
        <Button disabled={!file} loading={upload.isPending} onClick={() => file && upload.mutate(file)}>
          Read file
        </Button>
      </Group>
    </Stack>
  );
}

function CsvUpload() {
  const navigate = useNavigate();
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: ledgerApi.accounts });
  const profiles = useQuery({ queryKey: ["csv-profiles"], queryFn: importsApi.profiles });
  const [file, setFile] = useState<File | null>(null);
  const [accountId, setAccountId] = useState<string | null>(null);
  const [profileId, setProfileId] = useState<string | null>(null);
  const [password, setPassword] = useState("");
  const isPdf = !!file && /\.pdf$/i.test(file.name);
  const upload = useMutation({
    mutationFn: () =>
      isPdf
        ? importsApi.uploadPdf(file!, Number(accountId), password)
        : importsApi.uploadCsv(file!, Number(accountId), profileId ? Number(profileId) : null),
    onSuccess: (b) => {
      setPassword("");
      navigate(`/import/${b.id}`);
    },
  });
  const needsPassword = isPdf && upload.error instanceof ApiError && upload.error.status === 422;
  const options = (accounts.data ?? [])
    .filter((a) => isMoneyAccount(a) && !a.is_closed)
    .map((a) => ({ value: String(a.id), label: a.name }));
  return (
    <Stack>
      <Text size="sm" c="dimmed">
        Download a statement as CSV from your bank's online banking (Maybank2u, CIMB Clicks, Public Bank PBe and others). The
        first time, you match up the columns; save the layout as a profile and next month it is one click. The PDF e-statement the bank
        emails you works too: its transaction lines are read and checked against its opening and closing balance. If the PDF has a
        password (often your IC number or date of birth), you'll be asked for it; it isn't saved, and neither is the PDF.
      </Text>
      {upload.error && (
        <Alert color="red" role="alert">
          {upload.error.message}
        </Alert>
      )}
      <Group align="flex-end" wrap="wrap">
        <Select label="Into account" data={options} value={accountId} onChange={setAccountId} searchable w={240} placeholder="Choose account" />
        {!isPdf && (
          <Select
            label="Column layout"
            data={(profiles.data ?? []).map((p) => ({ value: String(p.id), label: p.name }))}
            value={profileId}
            onChange={setProfileId}
            clearable
            placeholder="Work it out"
            w={200}
          />
        )}
        <FileInput
          label="Statement file"
          placeholder="Choose a .csv or .pdf file"
          accept=".csv,.CSV,.txt,.pdf,.PDF,application/pdf"
          value={file}
          onChange={(f) => {
            setFile(f);
            upload.reset();
          }}
          w={280}
          clearable
        />
        {needsPassword && (
          <PasswordInput label="PDF password" value={password} onChange={(e) => setPassword(e.currentTarget.value)} w={200} autoComplete="off" />
        )}
        <Button disabled={!file || !accountId} loading={upload.isPending} onClick={() => upload.mutate()}>
          Read file
        </Button>
      </Group>
    </Stack>
  );
}

function History() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const list = useQuery({ queryKey: ["imports"], queryFn: importsApi.list });
  const [error, setError] = useState<string | null>(null);
  const undo = useMutation({
    mutationFn: (id: number) => importsApi.undo(id),
    onSuccess: () => qc.invalidateQueries(),
    onError: (e: Error) => setError(e.message),
  });
  const discard = useMutation({
    mutationFn: (id: number) => importsApi.discard(id),
    onSuccess: () => qc.invalidateQueries(),
    onError: (e: Error) => setError(e.message),
  });
  const summary = (b: BatchListItem) => {
    const r = b.result ?? {};
    if (b.status === "STAGED") return "";
    const parts = [`${r.transactions ?? 0} transactions`];
    if (r.transfers_completed) parts.push(`${r.transfers_completed} transfers completed`);
    if (r.accounts_created) parts.push(`${r.accounts_created} accounts`);
    return parts.join(", ");
  };
  return (
    <Stack>
      {error && (
        <Alert color="red" role="alert">
          {error}
        </Alert>
      )}
      <Card withBorder p={0}>
        <Table verticalSpacing={6}>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>File</Table.Th>
              <Table.Th>Kind</Table.Th>
              <Table.Th>Status</Table.Th>
              <Table.Th>When</Table.Th>
              <Table.Th>Result</Table.Th>
              <Table.Th />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {(list.data ?? []).map((b) => (
              <Table.Tr key={b.id}>
                <Table.Td>
                  <Anchor component={Link} to={`/import/${b.id}`} size="sm">
                    {b.filename}
                  </Anchor>
                </Table.Td>
                <Table.Td>{b.kind === "CSV" && /\.pdf$/i.test(b.filename) ? "PDF" : b.kind}</Table.Td>
                <Table.Td>
                  <Badge color={STATUS_COLOR[b.status]} variant="light">
                    {STATUS_LABEL[b.status]}
                  </Badge>
                </Table.Td>
                <Table.Td>
                  <Text size="sm">{when(b.undone_at ?? b.committed_at ?? b.created_at)}</Text>
                </Table.Td>
                <Table.Td>
                  <Text size="sm" c="dimmed">
                    {summary(b)}
                  </Text>
                </Table.Td>
                <Table.Td>
                  <Group gap="xs" justify="flex-end" wrap="nowrap">
                    {b.status === "STAGED" && (
                      <>
                        <Button size="xs" onClick={() => navigate(`/import/${b.id}`)}>
                          Review
                        </Button>
                        <Button size="xs" variant="default" onClick={() => discard.mutate(b.id)}>
                          Discard
                        </Button>
                      </>
                    )}
                    {b.status === "COMMITTED" && (
                      <Button
                        size="xs"
                        variant="default"
                        color="red"
                        loading={undo.isPending && undo.variables === b.id}
                        onClick={() => {
                          if (window.confirm(`Undo the import of ${b.filename}? Its transactions are removed.`)) undo.mutate(b.id);
                        }}
                      >
                        Undo
                      </Button>
                    )}
                  </Group>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
        {list.isSuccess && list.data.length === 0 && (
          <Text c="dimmed" ta="center" py="md">
            Nothing imported yet.
          </Text>
        )}
      </Card>
    </Stack>
  );
}
