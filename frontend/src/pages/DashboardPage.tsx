import { Card, SimpleGrid, Stack, Text, Title } from "@mantine/core";

import { useAuth } from "../auth";
import { formatMoney } from "../lib";

const TILES = [
  { title: "Net worth", note: "Assets minus liabilities, from Phase 1" },
  { title: "Spent this month", note: "Against budget, from Phase 3" },
  { title: "Income this month", note: "From Phase 1" },
  { title: "Savings rate", note: "From Phase 4", percent: true },
];

export function DashboardPage() {
  const { me } = useAuth();
  return (
    <Stack>
      <Title order={2}>Dashboard</Title>
      <Text c="dimmed">
        Signed in as {me?.username}. Base currency {me?.base_currency}, time zone {me?.timezone}.
      </Text>
      <SimpleGrid cols={{ base: 1, sm: 2, lg: 4 }}>
        {TILES.map((t) => (
          <Card key={t.title} withBorder>
            <Text size="sm" c="dimmed">
              {t.title}
            </Text>
            <Text fz={28} fw={700} c="gray.4">
              {t.percent ? "0.0%" : formatMoney(0, me?.base_currency)}
            </Text>
            <Text size="xs" c="dimmed">
              {t.note}
            </Text>
          </Card>
        ))}
      </SimpleGrid>
    </Stack>
  );
}
