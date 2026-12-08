import { Alert, Button, Card, PasswordInput, PinInput, Stack, Text, Title } from "@mantine/core";
import { useState, type FormEvent } from "react";

import { authApi } from "../api/client";
import { RecoveryCodes } from "../components/RecoveryCodes";

export function SettingsPage() {
  return (
    <Stack maw={520}>
      <Title order={2}>Settings</Title>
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
