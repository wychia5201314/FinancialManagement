import { ActionIcon, Anchor, Button, FileButton, Group, Image, Paper, Stack, Text, Tooltip } from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { attachmentsApi, fileUrl, uploadAttachment, type Attachment } from "../api/attachments";
import { shrinkImage } from "../image";

export const ACCEPT = "image/jpeg,image/png,image/webp,image/heic,image/heif,application/pdf";

export function Thumb({ a, size = 56 }: { a: Attachment; size?: number }) {
  return (
    <Anchor href={fileUrl(a.id)} target="_blank" rel="noopener" aria-label={`Open ${a.filename}`}>
      {a.content_type.startsWith("image/") ? (
        <Image src={fileUrl(a.id)} w={size} h={size} fit="cover" radius="sm" alt={a.filename} />
      ) : (
        <Paper withBorder w={size} h={size} radius="sm" style={{ display: "grid", placeItems: "center" }}>
          <Text size="xs" fw={700} c="red.7">
            PDF
          </Text>
        </Paper>
      )}
    </Anchor>
  );
}

/** Receipts on one transaction: thumbnails, add, remove. */
export function TxnAttachments({ txnId }: { txnId: number }) {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["attachments", txnId], queryFn: () => attachmentsApi.forTxn(txnId) });
  const add = useMutation({
    mutationFn: async (files: File[]) => {
      for (const f of files) {
        const { blob, name } = await shrinkImage(f);
        await uploadAttachment(blob, name, { txnId, read: false });
      }
    },
    onSuccess: () => qc.invalidateQueries(),
  });
  const del = useMutation({ mutationFn: attachmentsApi.remove, onSuccess: () => qc.invalidateQueries() });
  return (
    <Stack gap={4}>
      <Group gap="xs" align="center">
        <Text size="sm" fw={500}>
          Receipts
        </Text>
        {(list.data ?? []).map((a) => (
          <Group key={a.id} gap={2} align="flex-start">
            <Thumb a={a} size={44} />
            <Tooltip label="Remove">
              <ActionIcon size="xs" variant="subtle" color="red" aria-label={`Remove ${a.filename}`} onClick={() => window.confirm(`Remove ${a.filename}?`) && del.mutate(a.id)}>
                ✕
              </ActionIcon>
            </Tooltip>
          </Group>
        ))}
        <FileButton onChange={(f) => f.length && add.mutate(f)} accept={ACCEPT} multiple>
          {(props) => (
            <Button {...props} size="compact-xs" variant="light" loading={add.isPending}>
              Attach receipt
            </Button>
          )}
        </FileButton>
      </Group>
      {add.isError && (
        <Text size="xs" c="red.7">
          {(add.error as Error).message}
        </Text>
      )}
    </Stack>
  );
}
