import { Alert, Button, Card, Checkbox, Group, NumberInput, SimpleGrid, Stack, Text, TextInput } from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { alertsApi, enablePush, type AlertSettings } from "../api/alerts";

/** Settings › Alerts: what to be told about, and where (phone, email). */
export function AlertsCard() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["alert-settings"], queryFn: alertsApi.settings });
  const [s, setS] = useState<AlertSettings | null>(null);
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  useEffect(() => {
    if (q.data) setS(q.data);
  }, [q.data]);
  const save = useMutation({
    mutationFn: (next: AlertSettings) => alertsApi.save(next),
    onSuccess: (r) => qc.setQueryData(["alert-settings"], r),
    onError: (e: Error) => setMsg({ ok: false, text: e.message }),
  });
  const push = useMutation({
    mutationFn: enablePush,
    onSuccess: async (problem) => {
      setMsg(problem ? { ok: false, text: problem } : { ok: true, text: "This device will now receive alerts." });
      await qc.invalidateQueries({ queryKey: ["alert-settings"] });
    },
    onError: (e: Error) => setMsg({ ok: false, text: e.message }),
  });
  const test = useMutation({
    mutationFn: alertsApi.test,
    onSuccess: (r) => {
      const d = r.delivery ?? {};
      const parts = [];
      if (typeof d.push === "number" && d.push > 0) parts.push(`${d.push} device${d.push === 1 ? "" : "s"}`);
      if (d.email === true) parts.push("email");
      setMsg({ ok: true, text: parts.length ? `Test alert sent to ${parts.join(" and ")}.` : "Test alert added to the bell (no device or email set up yet)." });
      qc.invalidateQueries({ queryKey: ["notifications"] });
    },
    onError: (e: Error) => setMsg({ ok: false, text: e.message }),
  });
  const remove = useMutation({ mutationFn: alertsApi.unsubscribe, onSuccess: () => qc.invalidateQueries({ queryKey: ["alert-settings"] }) });
  if (!s) return null;
  const set = (patch: Partial<AlertSettings>) => {
    const next = { ...s, ...patch };
    setS(next);
    save.mutate(next);
  };
  return (
    <Card withBorder id="alerts">
      <Stack gap="xs">
        <Text fw={600}>Alerts</Text>
        <Text size="sm" c="dimmed">
          The server checks every few minutes and tells you once about each thing: in the bell at the top, on your phone and computer
          (turn notifications on for each device below) and, if set up, by email. Nothing is sent during quiet hours; it waits until
          morning.
        </Text>
        {msg && (
          <Alert color={msg.ok ? "green" : "orange"} py={4} withCloseButton onClose={() => setMsg(null)}>
            {msg.text}
          </Alert>
        )}
        <SimpleGrid cols={1} spacing="xs" verticalSpacing={6}>
          <Group gap="xs" wrap="nowrap">
            <Checkbox label="Bills and instalments due within" checked={s.bills.on} onChange={(e) => set({ bills: { ...s.bills, on: e.currentTarget.checked } })} />
            <NumberInput size="xs" w={60} min={0} max={30} value={s.bills.days} onChange={(v) => set({ bills: { ...s.bills, days: Number(v) || 0 } })} aria-label="Days" />
            <Text size="sm">days</Text>
          </Group>
          <Group gap="xs" wrap="nowrap">
            <Checkbox label="A budget passes" checked={s.budget.on} onChange={(e) => set({ budget: { ...s.budget, on: e.currentTarget.checked } })} />
            <NumberInput size="xs" w={64} min={50} max={100} value={s.budget.near} onChange={(v) => set({ budget: { ...s.budget, near: Number(v) || 90 } })} aria-label="Per cent" />
            <Text size="sm">% and 100%</Text>
          </Group>
          <Group gap="xs" wrap="nowrap">
            <Checkbox label="A payment over RM" checked={s.large.on} onChange={(e) => set({ large: { ...s.large, on: e.currentTarget.checked } })} />
            <NumberInput size="xs" w={90} min={0} value={s.large.amount} thousandSeparator="," onChange={(v) => set({ large: { ...s.large, amount: Number(v) || 0 } })} aria-label="Amount" />
          </Group>
          <Checkbox label="A payment far above what that place usually costs" checked={s.unusual.on} onChange={(e) => set({ unusual: { on: e.currentTarget.checked } })} />
          <Checkbox label="A subscription or bill goes up in price" checked={s.price_rise.on} onChange={(e) => set({ price_rise: { on: e.currentTarget.checked } })} />
          <Group gap="xs" wrap="nowrap">
            <Checkbox label="A bank account falls below RM" checked={s.low_balance.on} onChange={(e) => set({ low_balance: { ...s.low_balance, on: e.currentTarget.checked } })} />
            <NumberInput size="xs" w={90} min={0} value={s.low_balance.amount} thousandSeparator="," onChange={(v) => set({ low_balance: { ...s.low_balance, amount: Number(v) || 0 } })} aria-label="Amount" />
          </Group>
          <Checkbox label="Backups or price updates fail" checked={s.system.on} onChange={(e) => set({ system: { on: e.currentTarget.checked } })} />
          <Group gap="xs" wrap="nowrap">
            <Text size="sm">Quiet from</Text>
            <TextInput size="xs" w={70} value={s.quiet.from} onChange={(e) => setS({ ...s, quiet: { ...s.quiet, from: e.currentTarget.value } })} onBlur={() => set({})} aria-label="Quiet from" />
            <Text size="sm">to</Text>
            <TextInput size="xs" w={70} value={s.quiet.to} onChange={(e) => setS({ ...s, quiet: { ...s.quiet, to: e.currentTarget.value } })} onBlur={() => set({})} aria-label="Quiet until" />
          </Group>
        </SimpleGrid>
        <Text fw={600} size="sm" mt="xs">
          Where
        </Text>
        <Group gap="xs">
          <Checkbox label="Phone and computer notifications" checked={s.push} onChange={(e) => set({ push: e.currentTarget.checked })} />
          <Button size="compact-sm" variant="light" loading={push.isPending} onClick={() => push.mutate()}>
            Turn on for this device
          </Button>
        </Group>
        {(s.devices ?? []).length > 0 && (
          <Group gap="xs">
            {s.devices!.map((d) => (
              <Button key={d.id} size="compact-xs" variant="default" rightSection="✕" onClick={() => window.confirm(`Stop alerts to ${d.label ?? "this device"}?`) && remove.mutate(d.id)}>
                {d.label ?? "Device"}
              </Button>
            ))}
          </Group>
        )}
        <Checkbox
          label={s.email_configured ? "Email" : "Email (set SMTP_HOST and ALERT_EMAIL_TO in the server's .env to use it)"}
          checked={s.email}
          disabled={!s.email_configured}
          onChange={(e) => set({ email: e.currentTarget.checked })}
        />
        <Group justify="flex-end">
          <Button size="xs" variant="default" loading={test.isPending} onClick={() => test.mutate()}>
            Send a test alert
          </Button>
        </Group>
      </Stack>
    </Card>
  );
}
