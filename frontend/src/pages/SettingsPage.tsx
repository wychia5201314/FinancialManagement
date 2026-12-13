import { Alert, Button, Card, Group, PasswordInput, PinInput, Stack, Text, Title } from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";

import { authApi } from "../api/client";
import { controlApi } from "../api/control";
import { AlertsCard } from "../components/AlertsCard";
import { DateField } from "../components/DateField";
import { formatDate } from "../lib";
import { RecoveryCodes } from "../components/RecoveryCodes";

export function SettingsPage() {
  return (
    <Stack maw={520}>
      <Title order={2}>Settings</Title>
      <SystemCard />
      <AlertsCard />
      <PeriodLock />
      <ChangePassword />
      <NewRecoveryCodes />
    </Stack>
  );
}

function ChangePassword() {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (next !== confirm) {
      setMsg({ ok: false, text: "The new passwords do not match." });
      return;
    }
    setBusy(true);
    try {
      await authApi.changePassword(current, next);
      setMsg({ ok: true, text: "Password changed. Other sessions have been signed out." });
      setCurrent("");
      setNext("");
      setConfirm("");
    } catch (err) {
      setMsg({ ok: false, text: (err as Error).message });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card withBorder>
      <form onSubmit={submit}>
        <Stack>
          <Text fw={600}>Change password</Text>
          {msg && <Alert color={msg.ok ? "green" : "red"}>{msg.text}</Alert>}
          <PasswordInput
            label="Current password"
            autoComplete="current-password"
            required
            value={current}
            onChange={(e) => setCurrent(e.currentTarget.value)}
          />
          <PasswordInput
            label="New password"
            description="At least 12 characters. A passphrase of several words works well."
            autoComplete="new-password"
            required
            value={next}
            onChange={(e) => setNext(e.currentTarget.value)}
          />
          <PasswordInput
            label="Repeat new password"
            autoComplete="new-password"
            required
            value={confirm}
            onChange={(e) => setConfirm(e.currentTarget.value)}
          />
          <Button type="submit" loading={busy}>
            Change password
          </Button>
        </Stack>
      </form>
    </Card>
  );
}

function NewRecoveryCodes() {
  const [code, setCode] = useState("");
  const [codes, setCodes] = useState<string[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const submit = async (value: string) => {
    setError(null);
    try {
      setCodes((await authApi.regenerateRecoveryCodes(value)).recovery_codes);
    } catch (err) {
      setError((err as Error).message);
    }
    setCode("");
  };

  return (
    <Card withBorder>
      <Stack>
        <Text fw={600}>Recovery codes</Text>
        {codes ? (
          <RecoveryCodes codes={codes} onDone={() => setCodes(null)} />
        ) : (
          <>
            <Text size="sm">
              Generate a new set of recovery codes. Your old codes stop working. Enter the current code from your
              authenticator app to confirm.
            </Text>
            {error && <Alert color="red">{error}</Alert>}
            <PinInput length={6} type="number" value={code} onChange={setCode} onComplete={submit} oneTimeCode />
          </>
        )}
      </Stack>
    </Card>
  );
}

/** Close the books up to a date, e.g. after each year is checked against the statements. */
function PeriodLock() {
  const qc = useQueryClient();
  const lock = useQuery({ queryKey: ["lock"], queryFn: controlApi.lock });
  const [when, setWhen] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  useEffect(() => setWhen(lock.data?.lock_date ?? ""), [lock.data]);
  const save = useMutation({
    mutationFn: (d: string | null) => controlApi.setLock(d),
    onSuccess: async (r) => {
      setMsg({ ok: true, text: r.lock_date ? `Locked up to ${formatDate(r.lock_date)}.` : "Unlocked." });
      await qc.invalidateQueries();
    },
    onError: (e: Error) => setMsg({ ok: false, text: e.message }),
  });
  const current = lock.data?.lock_date;
  return (
    <Card withBorder>
      <Stack gap="xs">
        <Text fw={600}>Lock the books</Text>
        <Text size="sm" c="dimmed">
          Nothing dated on or before the lock date can be added, changed, voided or deleted, by hand or by an import. Lock each month or year
          once it is reconciled and checked{current ? `. Now locked up to ${formatDate(current)}.` : "."}
        </Text>
        {msg && (
          <Alert color={msg.ok ? "green" : "red"} py={4}>
            {msg.text}
          </Alert>
        )}
        <Group align="flex-end">
          <DateField label="Locked up to and including" value={when} onChange={setWhen} w={220} />
          <Button disabled={!when || when === current} loading={save.isPending} onClick={() => save.mutate(when)}>
            Lock
          </Button>
          {current && (
            <Button variant="default" onClick={() => save.mutate(null)}>
              Unlock
            </Button>
          )}
        </Group>
      </Stack>
    </Card>
  );
}

function SystemCard() {
  const q = useQuery({ queryKey: ["system"], queryFn: controlApi.systemStatus });
  const s = q.data;
  if (!s) return null;
  const b = s.backup;
  const mb = (s.database_bytes / 1024 / 1024).toFixed(1);
  return (
    <Card withBorder>
      <Stack gap={4}>
        <Text fw={600}>System</Text>
        <Text size="sm">
          Version <b>{s.version}</b> · database {mb} MB · {s.transactions.toLocaleString("en-MY")} transactions
        </Text>
        {b === null ? (
          <Text size="sm" c="dimmed">
            No backup information here (backups run on the server).
          </Text>
        ) : (
          <>
            <Text size="sm">
              <Text span fw={700} c={b.ok ? "green.7" : "orange.7"} aria-hidden>
                {b.ok ? "✓ " : "● "}
              </Text>
              Last backup {b.time ? new Date(b.time).toLocaleString("en-MY", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kuala_Lumpur" }) : "unknown"}
              {b.size ? ` (${(b.size / 1024 / 1024).toFixed(1)} MB)` : ""}
              {" · off-site copy: "}
              {b.offsite === "ok" ? "encrypted and stored" : b.offsite === "failed" ? "FAILED" : "not set up"}
            </Text>
            {b.problem && (
              <Alert color="orange" py={4}>
                {b.problem}
              </Alert>
            )}
          </>
        )}
      </Stack>
    </Card>
  );
}
