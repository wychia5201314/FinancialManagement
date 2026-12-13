import { ActionIcon, Anchor, Button, Group, Indicator, Popover, ScrollArea, Stack, Text } from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate } from "react-router-dom";

import { alertsApi, type Notice } from "../api/alerts";

function ago(iso: string | null): string {
  if (!iso) return "";
  const mins = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (mins < 60) return `${Math.max(mins, 1)} min ago`;
  if (mins < 60 * 24) return `${Math.round(mins / 60)} h ago`;
  return new Date(iso).toLocaleDateString("en-MY", { day: "numeric", month: "short" });
}

/** The bell in the header: alerts the server has noticed, newest first. */
export function Bell() {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const q = useQuery({ queryKey: ["notifications"], queryFn: alertsApi.notifications, refetchInterval: 120_000 });
  const read = useMutation({ mutationFn: alertsApi.markRead, onSuccess: () => qc.invalidateQueries({ queryKey: ["notifications"] }) });
  const unread = q.data?.unread ?? 0;
  const go = (n: Notice) => {
    if (!n.read) read.mutate([n.id]);
    setOpen(false);
    if (n.url) navigate(n.url);
  };
  return (
    <Popover opened={open} onChange={setOpen} width={360} position="bottom-end" shadow="md">
      <Popover.Target>
        <Indicator label={unread > 9 ? "9+" : unread} size={16} disabled={unread === 0} color="red" offset={4}>
          <ActionIcon variant="subtle" color="gray" size="lg" aria-label={`Alerts${unread ? `, ${unread} unread` : ""}`} onClick={() => setOpen((o) => !o)}>
            <span style={{ fontSize: 18 }} aria-hidden>
              🔔
            </span>
          </ActionIcon>
        </Indicator>
      </Popover.Target>
      <Popover.Dropdown p="xs">
        <Group justify="space-between" mb={6} px={4}>
          <Text fw={600} size="sm">
            Alerts
          </Text>
          <Group gap="xs">
            {unread > 0 && (
              <Button size="compact-xs" variant="subtle" onClick={() => read.mutate(undefined)}>
                Mark all read
              </Button>
            )}
            <Anchor
              size="xs"
              onClick={() => {
                setOpen(false);
                navigate("/settings#alerts");
              }}
            >
              Settings
            </Anchor>
          </Group>
        </Group>
        <ScrollArea.Autosize mah={420}>
          {(q.data?.items ?? []).length === 0 ? (
            <Text size="sm" c="dimmed" p="sm">
              Nothing yet. Bills coming due, budgets running out, large payments and backup problems show up here and on your phone.
            </Text>
          ) : (
            <Stack gap={2}>
              {q.data!.items.map((n) => (
                <Stack
                  key={n.id}
                  gap={0}
                  p={6}
                  style={{ borderRadius: 6, cursor: "pointer", background: n.read ? undefined : "var(--mantine-color-teal-0)" }}
                  onClick={() => go(n)}
                >
                  <Group justify="space-between" wrap="nowrap" gap="xs">
                    <Text size="sm" fw={n.read ? 400 : 600} lineClamp={1}>
                      {n.title}
                    </Text>
                    <Text size="xs" c="dimmed" style={{ whiteSpace: "nowrap" }}>
                      {ago(n.created_at)}
                    </Text>
                  </Group>
                  <Text size="xs" c="dimmed" lineClamp={2}>
                    {n.body}
                  </Text>
                </Stack>
              ))}
            </Stack>
          )}
        </ScrollArea.Autosize>
      </Popover.Dropdown>
    </Popover>
  );
}
