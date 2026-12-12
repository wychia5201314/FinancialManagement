import { Alert, Badge, Button, Card, Group, Image, Loader, Stack, Text, Title } from "@mantine/core";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";

import { uploadAttachment, type Attachment } from "../api/attachments";
import { QuickEntry } from "../components/QuickEntry";
import { shrinkImage } from "../image";
import { formatMoney } from "../lib";
import { flushQueue, isNetworkError, queue } from "../offline";

type Step = "start" | "reading" | "entry";

/** Phone-first: photograph a receipt (or just type) and record the spending in seconds. */
export function CapturePage() {
  const qc = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const [step, setStep] = useState<Step>("start");
  const [photo, setPhoto] = useState<{ blob: Blob; name: string; url: string } | null>(null);
  const [attachment, setAttachment] = useState<Attachment | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [online, setOnline] = useState(navigator.onLine);
  const pending = useQuery({ queryKey: ["offline-queue"], queryFn: () => queue.all().catch(() => []) });

  useEffect(() => {
    const up = async () => {
      setOnline(navigator.onLine);
      const n = await flushQueue();
      if (n) {
        setDone(`${n} entr${n === 1 ? "y" : "ies"} made offline sent.`);
        await qc.invalidateQueries();
      }
    };
    const down = () => setOnline(false);
    window.addEventListener("online", up);
    window.addEventListener("offline", down);
    void up();
    return () => {
      window.removeEventListener("online", up);
      window.removeEventListener("offline", down);
    };
  }, [qc]);

  const reset = () => {
    if (photo) URL.revokeObjectURL(photo.url);
    setPhoto(null);
    setAttachment(null);
    setStep("start");
  };

  const onFile = async (file: File | undefined) => {
    if (!file) return;
    setDone(null);
    const { blob, name } = await shrinkImage(file);
    setPhoto({ blob, name, url: URL.createObjectURL(blob) });
    setStep("reading");
    try {
      setAttachment(await uploadAttachment(blob, name));
    } catch (e) {
      if (!isNetworkError(e)) setDone(`The photo couldn't be read: ${(e as Error).message}`);
    }
    setStep("entry");
  };

  const f = attachment?.fields;
  return (
    <Stack maw={520} mx="auto">
      <Group justify="space-between">
        <Title order={2}>Capture</Title>
        {!online && (
          <Badge color="orange" variant="light">
            Offline
          </Badge>
        )}
      </Group>
      {done && (
        <Alert color={done.startsWith("The photo") ? "orange" : "green"} withCloseButton onClose={() => setDone(null)}>
          {done}
        </Alert>
      )}
      {(pending.data ?? []).length > 0 && (
        <Alert color="blue">
          {pending.data!.length} entr{pending.data!.length === 1 ? "y is" : "ies are"} waiting on this phone and will be sent when it is back online.
        </Alert>
      )}
      <input ref={input} type="file" accept="image/*" capture="environment" hidden onChange={(e) => void onFile(e.currentTarget.files?.[0])} aria-label="Receipt photo" />

      {step === "start" && (
        <>
          <Button size="xl" h={120} onClick={() => input.current?.click()}>
            📷 Photo of receipt
          </Button>
          <Button size="lg" variant="default" onClick={() => setStep("entry")}>
            Type it in
          </Button>
          <Text size="xs" c="dimmed" ta="center">
            The receipt is read on your own server; the photo is kept with the transaction for your records.
            {!online && " Without a connection, the entry and photo wait on this phone until it is back online."}
          </Text>
          <Group justify="center" gap="lg">
            <Text component={Link} to="/receipts" size="sm" c="teal">
              Receipts to sort
            </Text>
            <Text component={Link} to="/" size="sm" c="teal">
              Dashboard
            </Text>
          </Group>
        </>
      )}

      {step === "reading" && (
        <Card withBorder>
          <Group>
            <Loader size="sm" />
            <Text>Reading the receipt…</Text>
          </Group>
        </Card>
      )}

      {step === "entry" && (
        <Card withBorder>
          {photo && (
            <Group mb="sm" align="flex-start" wrap="nowrap">
              <Image src={photo.url} w={72} h={96} fit="cover" radius="sm" alt="Receipt" />
              <Text size="sm" c="dimmed">
                {f?.total
                  ? `Found ${formatMoney(f.total)}${f.merchant ? ` at ${f.merchant}` : ""}. Check it below.`
                  : attachment
                    ? "No total found on the receipt: enter it below."
                    : "Saved on this phone: it will be attached when the entry is sent."}
              </Text>
            </Group>
          )}
          <QuickEntry
            big
            fields={f}
            attachmentId={attachment?.id}
            photo={attachment ? null : photo}
            submitLabel="Record"
            onSaved={async (id) => {
              setDone(id ? "Recorded." : "Saved on this phone; it will be sent when you're back online.");
              await pending.refetch();
              reset();
            }}
          />
          <Button variant="subtle" color="gray" fullWidth mt="xs" onClick={reset}>
            Cancel
          </Button>
        </Card>
      )}
    </Stack>
  );
}
