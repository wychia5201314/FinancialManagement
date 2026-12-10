import {
  Alert,
  Anchor,
  Button,
  Center,
  Code,
  Paper,
  PasswordInput,
  PinInput,
  Stack,
  Text,
  TextInput,
  Title,
} from "@mantine/core";
import { QRCodeSVG } from "qrcode.react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";

import { authApi } from "../api/client";
import { useAuth } from "../auth";
import { RecoveryCodes } from "../components/RecoveryCodes";
import { secretFromOtpauth } from "../lib";

type Step = "password" | "totp" | "totp_setup" | "recovery";

export function LoginPage() {
  const [step, setStep] = useState<Step>("password");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [recoveryCodes, setRecoveryCodes] = useState<string[]>([]);
  const { refresh } = useAuth();
  const navigate = useNavigate();

  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Something went wrong.");
    } finally {
      setBusy(false);
    }
  };

  const finish = async () => {
    await refresh();
    navigate("/", { replace: true });
  };

  const verify = (code: string) =>
    run(async () => {
      const { recovery_codes } = await authApi.totpVerify(code);
      if (recovery_codes) {
        setRecoveryCodes(recovery_codes);
        setStep("recovery");
      } else {
        await finish();
      }
    });

  return (
    <Center mih="100vh" bg="gray.0" p="md">
      <Paper withBorder shadow="sm" p="xl" radius="md" w={420}>
        <Stack>
          <Title order={2}>Financial Management</Title>
          {error && (
            <Alert color="red" role="alert">
              {error}
            </Alert>
          )}
          {step === "password" && (
            <PasswordStep busy={busy} onSubmit={(u, p) => run(async () => setStep((await authApi.login(u, p)).next))} />
          )}
          {step === "totp_setup" && <TotpSetupStep busy={busy} onSubmit={verify} onError={setError} />}
          {step === "totp" && <TotpStep busy={busy} onSubmit={verify} />}
          {step === "recovery" && <RecoveryCodes codes={recoveryCodes} onDone={() => void finish()} />}
        </Stack>
      </Paper>
    </Center>
  );
}

function PasswordStep({ busy, onSubmit }: { busy: boolean; onSubmit: (u: string, p: string) => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const submit = (e: FormEvent) => {
    e.preventDefault();
    onSubmit(username, password);
  };
  return (
    <form onSubmit={submit}>
      <Stack>
        <TextInput
          label="Username"
          autoComplete="username"
          required
          autoFocus
          value={username}
          onChange={(e) => setUsername(e.currentTarget.value)}
        />
        <PasswordInput
          label="Password"
          autoComplete="current-password"
          required
          value={password}
          onChange={(e) => setPassword(e.currentTarget.value)}
        />
        <Button type="submit" loading={busy}>
          Continue
        </Button>
      </Stack>
    </form>
  );
}

function TotpSetupStep({
  busy,
  onSubmit,
  onError,
}: {
  busy: boolean;
  onSubmit: (code: string) => void;
  onError: (msg: string) => void;
}) {
  const [uri, setUri] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const requested = useRef(false);

  useEffect(() => {
    // Each call creates a new secret, so call exactly once (StrictMode runs effects twice).
    if (requested.current) return;
    requested.current = true;
    authApi
      .totpSetup()
      .then((r) => setUri(r.otpauth_uri))
      .catch((e: Error) => onError(e.message));
  }, [onError]);

  return (
    <Stack>
      <Text fw={500}>Set up two-factor authentication</Text>
      <Text size="sm">
        Scan this QR code with an authenticator app (Google Authenticator, Microsoft Authenticator, 1Password,
        Authy…), then enter the 6-digit code it shows.
      </Text>
      {uri && (
        <>
          <Center bg="white" p="sm">
            <QRCodeSVG value={uri} size={200} aria-label="Authenticator QR code" />
          </Center>
          <Text size="xs" c="dimmed">
            Can&apos;t scan? Enter this key manually: <Code>{secretFromOtpauth(uri)}</Code>
          </Text>
        </>
      )}
      <CodeForm busy={busy} code={code} setCode={setCode} onSubmit={onSubmit} />
    </Stack>
  );
}

function TotpStep({ busy, onSubmit }: { busy: boolean; onSubmit: (code: string) => void }) {
  const [code, setCode] = useState("");
  const [useRecovery, setUseRecovery] = useState(false);
  return (
    <Stack>
      <Text fw={500}>{useRecovery ? "Enter a recovery code" : "Enter the code from your authenticator app"}</Text>
      {useRecovery ? (
        <form
          onSubmit={(e) => {
            e.preventDefault();
            onSubmit(code);
          }}
        >
          <Stack>
            <TextInput
              label="Recovery code"
              placeholder="XXXX-XXXX-XXXX"
              autoFocus
              required
              value={code}
              onChange={(e) => setCode(e.currentTarget.value)}
            />
            <Button type="submit" loading={busy}>
              Sign in
            </Button>
          </Stack>
        </form>
      ) : (
        <CodeForm busy={busy} code={code} setCode={setCode} onSubmit={onSubmit} />
      )}
      <Anchor
        component="button"
        type="button"
        size="sm"
        onClick={() => {
          setUseRecovery(!useRecovery);
          setCode("");
        }}
      >
        {useRecovery ? "Use authenticator app instead" : "Lost your phone? Use a recovery code"}
      </Anchor>
    </Stack>
  );
}

function CodeForm({
  busy,
  code,
  setCode,
  onSubmit,
}: {
  busy: boolean;
  code: string;
  setCode: (c: string) => void;
  onSubmit: (code: string) => void;
}) {
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit(code);
      }}
    >
      <Stack align="center">
        <PinInput
          length={6}
          type="number"
          oneTimeCode
          autoFocus
          value={code}
          onChange={setCode}
          onComplete={onSubmit}
          aria-label="6-digit code"
        />
        <Button type="submit" loading={busy} disabled={code.length !== 6} fullWidth>
          Verify
        </Button>
      </Stack>
    </form>
  );
}
