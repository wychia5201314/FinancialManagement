import { Alert, Badge, Button, Card, Grid, Group, NumberInput, Progress, SegmentedControl, SimpleGrid, Stack, Table, Text, Title } from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";

import { forecastApi, type Assumptions, type Forecast, type GoalOutlook } from "../api/forecast";
import { ForecastChart, VIZ } from "../components/charts";
import { formatDate, formatMoney } from "../lib";

const num = { fontVariantNumeric: "tabular-nums", whiteSpace: "nowrap" } as const;
const rm = (v: number) => `RM ${Math.round(v).toLocaleString("en-MY")}`;
const whole = (v: number) => Math.round(v).toLocaleString("en-MY");

export function ForecastPage() {
  const qc = useQueryClient();
  const saved = useQuery({ queryKey: ["forecast"], queryFn: forecastApi.get });
  const goals = useQuery({ queryKey: ["forecast-goals"], queryFn: forecastApi.goals });
  const [a, setA] = useState<Assumptions | null>(null);
  const [result, setResult] = useState<Forecast | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [real, setReal] = useState("today");
  const [dirty, setDirty] = useState(false);

  useEffect(() => {
    if (saved.data && a === null) {
      setA(saved.data.assumptions);
      if (!saved.data.needs_birth_year) setResult(saved.data);
    }
  }, [saved.data, a]);

  // Recalculate (without saving) a moment after a change.
  useEffect(() => {
    if (!a || !dirty || !a.birth_year) return;
    const t = setTimeout(() => {
      forecastApi
        .run(a)
        .then((r) => {
          setResult(r);
          setError(null);
        })
        .catch((e: Error) => setError(e.message));
    }, 400);
    return () => clearTimeout(t);
  }, [a, dirty]);

  const save = useMutation({
    mutationFn: () => forecastApi.save(a!),
    onSuccess: async () => {
      setDirty(false);
      await qc.invalidateQueries({ queryKey: ["forecast"] });
    },
    onError: (e: Error) => setError(e.message),
  });

  const set = (patch: Partial<Assumptions>) => {
    setA((x) => (x ? { ...x, ...patch } : x));
    setDirty(true);
  };
  const setRet = (k: keyof Assumptions["returns"], v: number) => set({ returns: { ...a!.returns, [k]: v } });

  const pace = (result ?? saved.data)?.pace;
  const points = useMemo(
    () =>
      (result?.years ?? []).map((y) => {
        const f = real === "today" ? Number(y.deflator) : 1;
        return { age: y.age, year: y.year, epf: Number(y.epf) / f, invest: Number(y.invest) / f, cash: Number(y.cash) / f, netWorth: Number(y.net_worth) / f };
      }),
    [result, real],
  );
  if (!a) return <Text c="dimmed">Loading…</Text>;
  const r = result;
  const toReal = (v: string | undefined, row?: { deflator: string } | null) => (v === undefined ? 0 : Number(v) / (real === "today" && row ? Number(row.deflator) : 1));
  const last = r?.years?.[r.years.length - 1];

  return (
    <Stack>
      <Group justify="space-between">
        <Title order={2}>Retirement & goals</Title>
        <Group>
          <SegmentedControl
            size="xs"
            value={real}
            onChange={setReal}
            data={[
              { value: "today", label: "In today's ringgit" },
              { value: "future", label: "In future ringgit" },
            ]}
          />
          <Button size="xs" onClick={() => save.mutate()} disabled={!dirty} loading={save.isPending}>
            Save assumptions
          </Button>
        </Group>
      </Group>
      <Text size="sm" c="dimmed" maw={820}>
        A projection from today's balances and the last 12 months' pace, year by year to the age you plan for. It is a guide, not a promise:
        returns and inflation vary. "Today's ringgit" takes inflation out, so amounts compare with prices now.
      </Text>
      {error && <Alert color="red">{error}</Alert>}
      <Grid>
        <Grid.Col span={{ base: 12, md: 4 }}>
          <Card withBorder>
            <Stack gap="xs">
              <Text fw={600}>You</Text>
              <Group grow>
                <NumberInput label="Year of birth" value={a.birth_year ?? ""} onChange={(v) => set({ birth_year: v === "" ? null : Number(v) })} min={1920} max={2020} required />
                <NumberInput label="Retire at" value={a.retire_age} onChange={(v) => set({ retire_age: Number(v) || 60 })} min={40} max={80} />
                <NumberInput label="Plan to age" value={a.plan_to_age} onChange={(v) => set({ plan_to_age: Number(v) || 90 })} min={60} max={110} />
              </Group>
              <Text fw={600} mt="xs">
                Each month
              </Text>
              <MoneyField
                label="EPF contributions"
                value={a.epf_monthly}
                fallback={pace?.epf}
                onChange={(v) => set({ epf_monthly: v })}
              />
              <MoneyField label="Other savings" value={a.savings_monthly} fallback={pace?.other_savings} onChange={(v) => set({ savings_monthly: v })} />
              <MoneyField
                label="Spending in retirement (today's ringgit)"
                value={a.retirement_spending_monthly}
                fallback={pace?.spending}
                onChange={(v) => set({ retirement_spending_monthly: v })}
              />
              {pace && (
                <Text size="xs" c="dimmed">
                  Last 12 months: income {formatMoney(pace.income)}, spending {formatMoney(pace.spending)}, EPF {formatMoney(pace.epf)}, loan principal{" "}
                  {formatMoney(pace.loan_principal)} a month. Empty fields use these.
                </Text>
              )}
              <Text fw={600} mt="xs">
                Rates a year (%)
              </Text>
              <SimpleGrid cols={3} spacing="xs">
                <Pct label="Inflation" value={a.inflation} onChange={(v) => set({ inflation: v })} />
                <Pct label="Salary growth" value={a.salary_growth} onChange={(v) => set({ salary_growth: v })} />
                <Pct label="EPF dividend" value={a.returns.epf} onChange={(v) => setRet("epf", v)} />
                <Pct label="Investments" value={a.returns.invest} onChange={(v) => setRet("invest", v)} />
                <Pct label="Cash, FD" value={a.returns.cash} onChange={(v) => setRet("cash", v)} />
                <Pct label="Property" value={a.returns.property} onChange={(v) => setRet("property", v)} />
              </SimpleGrid>
              <NumberInput
                label="Share of new savings invested (%)"
                value={a.invest_share}
                onChange={(v) => set({ invest_share: Number(v) })}
                min={0}
                max={100}
                size="xs"
              />
            </Stack>
          </Card>
        </Grid.Col>
        <Grid.Col span={{ base: 12, md: 8 }}>
          {!r?.years ? (
            <Alert color="blue">Enter your year of birth to see the forecast.</Alert>
          ) : (
            <Stack>
              <SimpleGrid cols={{ base: 1, sm: 3 }}>
                <Card withBorder>
                  <Text size="sm" c="dimmed">
                    At retirement ({a.retire_age})
                  </Text>
                  <Text fz={22} fw={700} style={num}>
                    {rm(toReal(r.at_retirement?.liquid, r.at_retirement))}
                  </Text>
                  <Text size="xs" c="dimmed">
                    EPF, investments and cash
                  </Text>
                </Card>
                <Card withBorder>
                  <Text size="sm" c="dimmed">
                    Lasts until
                  </Text>
                  <Text fz={22} fw={700} c={r.runs_out_at ? "red.7" : "teal.8"}>
                    {r.runs_out_at ? `Age ${r.runs_out_at}` : `Beyond ${a.plan_to_age}`}
                  </Text>
                  <Text size="xs" c="dimmed">
                    {r.runs_out_at
                      ? `Short by ${rm(Number(r.shortfall))} (future ringgit) by ${a.plan_to_age}`
                      : `${rm(toReal(last?.liquid, last))} left at ${a.plan_to_age}`}
                  </Text>
                </Card>
                <Card withBorder>
                  <Text size="sm" c="dimmed">
                    To make it last
                  </Text>
                  {r.extra_monthly_needed ? (
                    <>
                      <Text fz={22} fw={700} style={num}>
                        +{formatMoney(r.extra_monthly_needed)}
                      </Text>
                      <Text size="xs" c="dimmed">
                        more saved each month from now (rising with salary)
                      </Text>
                    </>
                  ) : (
                    <>
                      <Text fz={22} fw={700} c="teal.8">
                        On track
                      </Text>
                      <Text size="xs" c="dimmed">
                        {r.runs_out_at ? "Retire later or spend less: saving more alone isn't enough" : "At this pace and these rates"}
                      </Text>
                    </>
                  )}
                </Card>
              </SimpleGrid>
              <Card withBorder>
                <ForecastChart data={points} retireAge={a.retire_age} />
              </Card>
              {r.epf_benchmark && (
                <Card withBorder>
                  <Group justify="space-between">
                    <Text fw={600}>EPF at 55 against KWSP's retirement savings benchmarks</Text>
                    <Text size="sm" style={num}>
                      Projected {rm(Number(r.epf_benchmark.projected_today_money))} <Text span c="dimmed" size="xs">(today's ringgit)</Text>
                    </Text>
                  </Group>
                  <Stack gap={4} mt="xs">
                    {r.epf_benchmark.levels.map((l) => {
                      const pct = Math.min((Number(r.epf_benchmark!.projected_today_money) / Number(l.amount)) * 100, 100);
                      return (
                        <Group key={l.name} wrap="nowrap">
                          <Text size="sm" w={80}>
                            {l.name}
                          </Text>
                          <Progress value={pct} style={{ flex: 1 }} color={l.reached ? VIZ.good : VIZ.series1} aria-label={`${pct.toFixed(0)}% of ${l.name}`} />
                          <Text size="sm" w={140} ta="right" style={num}>
                            {l.reached ? "✓ " : ""}
                            {rm(Number(l.amount))}
                          </Text>
                        </Group>
                      );
                    })}
                  </Stack>
                  <Text size="xs" c="dimmed" mt={6}>
                    Benchmark amounts are editable defaults; check the current figures on KWSP's website.
                  </Text>
                </Card>
              )}
              <Card withBorder p={0}>
                <Text size="xs" c="dimmed" px="sm" pt="xs">
                  Ringgit, {real === "today" ? "in today's money" : "in future money"}; every 5 years, and the year you retire.
                </Text>
                <Table verticalSpacing={3} fz="sm">
                  <Table.Thead>
                    <Table.Tr>
                      <Table.Th>Age</Table.Th>
                      <Table.Th>Year</Table.Th>
                      <Table.Th ta="right">EPF</Table.Th>
                      <Table.Th ta="right">Investments</Table.Th>
                      <Table.Th ta="right">Cash</Table.Th>
                      <Table.Th ta="right">Debts</Table.Th>
                      <Table.Th ta="right">Net worth</Table.Th>
                      <Table.Th ta="right">Spending</Table.Th>
                    </Table.Tr>
                  </Table.Thead>
                  <Table.Tbody>
                    {r.years
                      .filter((y, i, all) => i === 0 || y.age % 5 === 0 || y.age === a.retire_age || i === all.length - 1)
                      .map((y) => (
                        <Table.Tr key={y.year} bg={y.age === a.retire_age ? "teal.0" : Number(y.shortfall) > 0 ? "red.0" : undefined}>
                          <Table.Td>{y.age}</Table.Td>
                          <Table.Td>{y.year}</Table.Td>
                          {(["epf", "invest", "cash", "debts", "net_worth", "spending"] as const).map((k) => (
                            <Table.Td key={k} ta="right" style={num}>
                              {whole(toReal(y[k], y))}
                            </Table.Td>
                          ))}
                        </Table.Tr>
                      ))}
                  </Table.Tbody>
                </Table>
              </Card>
            </Stack>
          )}
        </Grid.Col>
      </Grid>
      <Goals goals={goals.data ?? []} />
    </Stack>
  );
}

function MoneyField({ label, value, fallback, onChange }: { label: string; value: number | null; fallback?: string; onChange: (v: number | null) => void }) {
  return (
    <NumberInput
      label={label}
      value={value ?? ""}
      placeholder={fallback ? `${Number(fallback).toLocaleString("en-MY", { maximumFractionDigits: 0 })} (last 12 months)` : ""}
      onChange={(v) => onChange(v === "" ? null : Number(v))}
      min={0}
      thousandSeparator=","
      prefix="RM "
      size="xs"
    />
  );
}

function Pct({ label, value, onChange }: { label: string; value: number; onChange: (v: number) => void }) {
  return <NumberInput label={label} value={value} onChange={(v) => onChange(Number(v) || 0)} step={0.25} decimalScale={2} size="xs" />;
}

function Goals({ goals }: { goals: GoalOutlook[] }) {
  const targets = goals.filter((g) => g.kind === "TARGET");
  return (
    <Card withBorder>
      <Group justify="space-between" mb="xs">
        <Text fw={600}>Savings goals</Text>
        <Button size="compact-xs" variant="subtle" component={Link} to="/budget">
          Manage goals
        </Button>
      </Group>
      {targets.length === 0 ? (
        <Text size="sm" c="dimmed">
          No goals yet. Add one on the Budget page (a house deposit, a car, children's education) and link the account you save it in.
        </Text>
      ) : (
        <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }}>
          {targets.map((g) => (
            <Card key={g.id} withBorder>
              <Group justify="space-between" wrap="nowrap">
                <Text fw={600} truncate>
                  {g.name}
                </Text>
                {g.on_track === true && <Badge color="teal">On track</Badge>}
                {g.on_track === false && <Badge color="orange">Behind</Badge>}
              </Group>
              <Progress value={g.pct ?? 0} mt="xs" aria-label={`${g.pct ?? 0}% saved`} />
              <Text size="sm" mt={4} style={num}>
                {formatMoney(g.current)} of {formatMoney(g.target_amount)}
                {g.target_date && <Text span c="dimmed" size="xs">{` by ${formatDate(g.target_date)}`}</Text>}
              </Text>
              <Text size="xs" c="dimmed" mt={2}>
                {g.pace_monthly !== null
                  ? `Saving ${formatMoney(g.pace_monthly)} a month lately${g.projected_date ? `: reached about ${formatDate(g.projected_date)}` : ""}.`
                  : "Link an account to the goal to see your pace."}
                {g.monthly_needed && ` Needs ${formatMoney(g.monthly_needed)} a month to be on time.`}
              </Text>
            </Card>
          ))}
        </SimpleGrid>
      )}
    </Card>
  );
}
