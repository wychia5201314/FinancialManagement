import { Alert, Badge, Button, Card, FileButton, Group, Modal, SimpleGrid, Stack, Text, Title } from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { attachmentsApi, uploadAttachment, type Attachment } from "../api/attachments";
import { ACCEPT, Thumb } from "../components/Attachments";
import { QuickEntry } from "../components/QuickEntry";
import { shrinkImage } from "../image";
import { formatDate, formatMoney } from "../lib";

export function ReceiptsPage() {
  const qc = useQueryClient();
  const status = useQuery({ queryKey: ["attachments-status"], queryFn: attachmentsApi.status });
  const inbox = useQuery({ queryKey: ["attachments", "inbox"], queryFn: attachmentsApi.inbox });
  const recent = useQuery({ queryKey: ["attachments", "recent"], queryFn: attachmentsApi.recent });
  const [entry, setEntry] = useState<Attachment | null>(null);
  const [progress, setProgress] = useState<string | null>(null);
  const add = useMutation({
    mutationFn: async (files: File[]) => {
      for (const [i, f] of files.entries()) {
        setProgress(`Reading ${i + 1} of ${files.length}…`);
        const { blob, name } = await shrinkImage(f);
        await uploadAttachment(blob, name);
      }
    },
    onSettled: async () => {
      setProgress(null);
      await qc.invalidateQueries();
    },
  });
  const attached = (recent.data ?? []).filter((a) => a.txn_id !== null).slice(0, 24);
  return (
    <Stack>
      <Group justify="space-between">
        <Title order={2}>Receipts</Title>
        <FileButton onChange={(f) => f.length && add.mutate(f)} accept={ACCEPT} multiple>
          {(props) => (
            <Button {...props} loading={add.isPending}>
              Add receipts
            </Button>
          )}
        </FileButton>
      </Group>
      <Text size="sm" c="dimmed" maw={760}>
        Photos or PDFs of receipts and bills. Each one is read on your server to find the shop, date and total, then matched to a
        transaction with the same amount, or used to create one. Keep receipts for tax reliefs for 7 years: they are part of your backups.
      </Text>
      {status.data && !status.data.ocr && (
        <Alert color="orange">Reading receipts isn't available on this server (Tesseract isn't installed); you can still attach them.</Alert>
      )}
      {progress && <Alert color="blue">{progress}</Alert>}
      {add.isError && <Alert color="red">{(add.error as Error).message}</Alert>}

      <Group gap={6}>
        <Text fw={600}>To sort</Text>
        {inbox.data && inbox.data.length > 0 && <Badge>{inbox.data.length}</Badge>}
      </Group>
      {inbox.data && inbox.data.length === 0 && (
        <Text size="sm" c="dimmed">
          Nothing to sort. Add receipts here, or take a photo with Capture on your phone.
        </Text>
      )}
      <SimpleGrid cols={{ base: 1, md: 2 }}>
        {(inbox.data ?? []).map((a) => (
          <InboxCard key={a.id} a={a} onCreate={() => setEntry(a)} />
        ))}
      </SimpleGrid>

      {attached.length > 0 && (
        <>
          <Text fw={600} mt="md">
            Recently attached
          </Text>
          <Group gap="sm">
            {attached.map((a) => (
              <Stack key={a.id} gap={2} align="center" w={84}>
                <Thumb a={a} size={72} />
                <Text size="xs" c="dimmed" truncate w={84} ta="center">
                  {a.fields?.merchant ?? a.filename}
                </Text>
              </Stack>
            ))}
          </Group>
        </>
      )}
      <Modal opened={entry !== null} onClose={() => setEntry(null)} title="New transaction from receipt">
        {entry && <QuickEntry fields={entry.fields} attachmentId={entry.id} onSaved={() => setEntry(null)} submitLabel="Record and attach" />}
      </Modal>
    </Stack>
  );
}

function InboxCard({ a, onCreate }: { a: Attachment; onCreate: () => void }) {
  const qc = useQueryClient();
  const m = useQuery({ queryKey: ["receipt-matches", a.id], queryFn: () => attachmentsApi.matches(a.id), enabled: !!a.fields?.total });
  const link = useMutation({ mutationFn: (txnId: number) => attachmentsApi.link(a.id, txnId), onSuccess: () => qc.invalidateQueries() });
  const del = useMutation({ mutationFn: () => attachmentsApi.remove(a.id), onSuccess: () => qc.invalidateQueries() });
  const reread = useMutation({ mutationFn: () => attachmentsApi.reread(a.id), onSuccess: () => qc.invalidateQueries() });
  const f = a.fields;
  return (
    <Card withBorder>
      <Group align="flex-start" wrap="nowrap">
        <Thumb a={a} size={96} />
        <Stack gap={2} style={{ flex: 1, minWidth: 0 }}>
          <Text fw={600} truncate>
            {f?.merchant ?? a.filename}
          </Text>
          {f?.error ? (
            <Text size="sm" c="orange.8">
              {f.error}
            </Text>
          ) : f ? (
            <Text size="sm">
              {f.total ? <b>{formatMoney(f.total)}</b> : <Text span c="dimmed">no total found</Text>}
              {" · "}
              {f.date ? formatDate(f.date) : <Text span c="dimmed">no date found</Text>}
            </Text>
          ) : (
            <Text size="sm" c="dimmed">
              Not read yet
            </Text>
          )}
          {(m.data ?? []).length > 0 && (
            <Stack gap={2} mt={4}>
              <Text size="xs" c="dimmed">
                Same amount in your registers:
              </Text>
              {m.data!.slice(0, 3).map((x) => (
                <Group key={x.txn_id} gap="xs" wrap="nowrap">
                  <Text size="xs" truncate>
                    {formatDate(x.date)} · {x.payee ?? "(no payee)"} · {x.account}
                  </Text>
                  <Button size="compact-xs" variant="light" onClick={() => link.mutate(x.txn_id)} loading={link.isPending}>
                    Attach here
                  </Button>
                </Group>
              ))}
            </Stack>
          )}
        </Stack>
      </Group>
      <Group justify="flex-end" mt="sm" gap="xs">
        <Button size="compact-sm" variant="subtle" color="red" onClick={() => window.confirm("Delete this receipt?") && del.mutate()}>
          Delete
        </Button>
        {(!f || f.error) && (
          <Button size="compact-sm" variant="default" onClick={() => reread.mutate()} loading={reread.isPending}>
            Read again
          </Button>
        )}
        <Button size="compact-sm" onClick={onCreate}>
          New transaction
        </Button>
      </Group>
    </Card>
  );
}
