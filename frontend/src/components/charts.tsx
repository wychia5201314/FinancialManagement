import { Box, Group, Table, Text, UnstyledButton } from "@mantine/core";
import { useElementSize } from "@mantine/hooks";
import { useState, type ReactNode } from "react";

import { formatAmount } from "../lib";

/** Chart colours: validated categorical slots (blue, orange, aqua) and status colours. */
export const VIZ = {
  series1: "#257de0",
  series2: "#f47230",
  series3: "#00b894",
  grid: "#e9ecef",
  axis: "#868e96",
  text: "#191919",
  textMuted: "#666666",
  good: "#0aac23",
  warning: "#fbb315",
  critical: "#dc3c3d",
};

const BAR = 24; // thickest a bar may be
const RADIUS = 4;

/** A bar path with 4px rounded data end and a square base. */
function columnPath(x: number, y: number, w: number, h: number): string {
  if (h <= 0) return "";
  const r = Math.min(RADIUS, h, w / 2);
  return `M${x},${y + h} V${y + r} Q${x},${y} ${x + r},${y} H${x + w - r} Q${x + w},${y} ${x + w},${y + r} V${y + h} Z`;
}

function barPath(x: number, y: number, w: number, h: number): string {
  if (w <= 0) return "";
  const r = Math.min(RADIUS, w, h / 2);
  return `M${x},${y} H${x + w - r} Q${x + w},${y} ${x + w},${y + r} V${y + h - r} Q${x + w},${y + h} ${x + w - r},${y + h} H${x} Z`;
}

/** Round numbers for an axis: 0 and 3-5 ticks up to just above the max. */
function ticks(max: number, min = 0): number[] {
  const span = Math.max(max - min, 1);
  const raw = span / 4;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => span / s <= 5) ?? raw;
  const out: number[] = [];
  for (let v = Math.floor(min / step) * step; v <= max + step * 0.001; v += step) out.push(v);
  if (out[out.length - 1] < max) out.push(out[out.length - 1] + step);
  return out;
}

/** Show every k-th month label so they never collide (about 52px per label). */
function labelEvery(band: number): number {
  return Math.max(1, Math.ceil(52 / Math.max(band, 1)));
}

function compact(n: number): string {
  const a = Math.abs(n);
  if (a >= 1_000_000) return `${(n / 1_000_000).toFixed(a >= 10_000_000 ? 0 : 1)}m`;
  if (a >= 1000) return `${(n / 1000).toFixed(a >= 10_000 ? 0 : 1)}k`;
  return String(Math.round(n));
}

function Tooltip({ x, y, width, children }: { x: number; y: number; width: number; children: ReactNode }) {
  const left = Math.min(Math.max(x - 80, 0), Math.max(width - 170, 0));
  return (
    <Box
      style={{
        position: "absolute",
        left,
        top: Math.max(y - 8, 0),
        transform: "translateY(-100%)",
        background: "white",
        border: "1px solid #dee2e6",
        borderRadius: 6,
        padding: "6px 10px",
        pointerEvents: "none",
        boxShadow: "0 2px 8px rgba(0,0,0,0.08)",
        minWidth: 150,
        zIndex: 2,
      }}
    >
      {children}
    </Box>
  );
}

function TipRow({ color, label, value }: { color: string; label: string; value: string }) {
  return (
    <Group gap={6} wrap="nowrap" justify="space-between">
      <Group gap={6} wrap="nowrap">
        <span style={{ display: "inline-block", width: 12, height: 2, background: color, borderRadius: 1 }} />
        <Text size="xs" c="dimmed">
          {label}
        </Text>
      </Group>
      <Text size="sm" fw={700} style={{ fontVariantNumeric: "tabular-nums" }}>
        {value}
      </Text>
    </Group>
  );
}

export function Legend({ items }: { items: { color: string; label: string; line?: boolean }[] }) {
  return (
    <Group gap="md">
      {items.map((i) => (
        <Group key={i.label} gap={6}>
          <span
            style={{
              display: "inline-block",
              width: i.line ? 14 : 10,
              height: i.line ? 2 : 10,
              borderRadius: i.line ? 1 : 2,
              background: i.color,
            }}
          />
          <Text size="xs" c="dimmed">
            {i.label}
          </Text>
        </Group>
      ))}
    </Group>
  );
}

/** "Chart / Table" switch: every chart's numbers are reachable without hovering. */
export function ViewToggle({ table, onChange }: { table: boolean; onChange: (t: boolean) => void }) {
  return (
    <UnstyledButton onClick={() => onChange(!table)} aria-pressed={table}>
      <Text size="xs" c="teal.7">
        {table ? "Show chart" : "Show as table"}
      </Text>
    </UnstyledButton>
  );
}

export interface MonthPoint {
  label: string; // e.g. "Jul 26"
  long: string; // e.g. "July 2026"
  income: number;
  expenses: number;
  netWorth: number;
}

/** Income and spending side by side for each month: grouped columns. */
export function IncomeSpendingChart({ data, height = 220 }: { data: MonthPoint[]; height?: number }) {
  const { ref, width } = useElementSize();
  const [hover, setHover] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  const pad = { top: 12, right: 8, bottom: 24, left: 44 };
  const max = Math.max(1, ...data.map((d) => Math.max(d.income, d.expenses)));
  const yt = ticks(max);
  const top = yt[yt.length - 1];
  const w = Math.max(width - pad.left - pad.right, 10);
  const h = height - pad.top - pad.bottom;
  const band = w / Math.max(data.length, 1);
  const bw = Math.min(BAR, Math.max((band - 10) / 2 - 1, 2));
  const y = (v: number) => pad.top + h - (Math.max(v, 0) / top) * h;

  return (
    <Box>
      <Group justify="space-between" mb={6}>
        <Legend
          items={[
            { color: VIZ.series1, label: "Income" },
            { color: VIZ.series2, label: "Spending" },
          ]}
        />
        <ViewToggle table={table} onChange={setTable} />
      </Group>
      {table ? (
        <MonthTable data={data} />
      ) : (
        <Box ref={ref} pos="relative" h={height} onMouseLeave={() => setHover(null)}>
          {width > 0 && (
            <svg width={width} height={height} role="img" aria-label="Income and spending by month">
              {yt.map((t) => (
                <g key={t}>
                  <line x1={pad.left} x2={pad.left + w} y1={y(t)} y2={y(t)} stroke={VIZ.grid} strokeWidth={1} />
                  <text x={pad.left - 6} y={y(t) + 4} textAnchor="end" fontSize={11} fill={VIZ.axis}>
                    {compact(t)}
                  </text>
                </g>
              ))}
              {data.map((d, i) => {
                const cx = pad.left + band * i + band / 2;
                return (
                  <g key={d.label}>
                    {hover === i && <rect x={pad.left + band * i} y={pad.top} width={band} height={h} fill="#f1f3f5" />}
                    <path d={columnPath(cx - bw - 1, y(d.income), bw, pad.top + h - y(d.income))} fill={VIZ.series1} />
                    <path d={columnPath(cx + 1, y(d.expenses), bw, pad.top + h - y(d.expenses))} fill={VIZ.series2} />
                    <text x={cx} y={height - 6} textAnchor="middle" fontSize={11} fill={VIZ.axis}>
                      {(data.length - 1 - i) % labelEvery(band) ? "" : d.label}
                    </text>
                    <rect
                      x={pad.left + band * i}
                      y={pad.top}
                      width={band}
                      height={h}
                      fill="transparent"
                      tabIndex={0}
                      aria-label={`${d.long}: income ${formatAmount(d.income)}, spending ${formatAmount(d.expenses)}`}
                      onMouseEnter={() => setHover(i)}
                      onFocus={() => setHover(i)}
                      onBlur={() => setHover(null)}
                    />
                  </g>
                );
              })}
              <line x1={pad.left} x2={pad.left + w} y1={pad.top + h} y2={pad.top + h} stroke={VIZ.axis} strokeWidth={1} />
            </svg>
          )}
          {hover !== null && data[hover] && (
            <Tooltip x={pad.left + band * hover + band / 2} y={y(Math.max(data[hover].income, data[hover].expenses))} width={width}>
              <Text size="xs" fw={600} mb={2}>
                {data[hover].long}
              </Text>
              <TipRow color={VIZ.series1} label="Income" value={formatAmount(data[hover].income)} />
              <TipRow color={VIZ.series2} label="Spending" value={formatAmount(data[hover].expenses)} />
              <TipRow color="transparent" label="Saved" value={formatAmount(data[hover].income - data[hover].expenses)} />
            </Tooltip>
          )}
        </Box>
      )}
    </Box>
  );
}

function MonthTable({ data }: { data: MonthPoint[] }) {
  return (
    <Table fz="sm" verticalSpacing={2} striped>
      <Table.Thead>
        <Table.Tr>
          <Table.Th>Month</Table.Th>
          <Table.Th ta="right">Income</Table.Th>
          <Table.Th ta="right">Spending</Table.Th>
          <Table.Th ta="right">Net worth</Table.Th>
        </Table.Tr>
      </Table.Thead>
      <Table.Tbody>
        {data.map((d) => (
          <Table.Tr key={d.label}>
            <Table.Td>{d.long}</Table.Td>
            <Table.Td ta="right">{formatAmount(d.income)}</Table.Td>
            <Table.Td ta="right">{formatAmount(d.expenses)}</Table.Td>
            <Table.Td ta="right">{formatAmount(d.netWorth)}</Table.Td>
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
  );
}

/** Net worth at each month end: one line, crosshair tooltip, value labelled at the end. */
export function NetWorthChart({ data, height = 220 }: { data: MonthPoint[]; height?: number }) {
  const { ref, width } = useElementSize();
  const [hover, setHover] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  const pad = { top: 16, right: 72, bottom: 24, left: 52 };
  const vals = data.map((d) => d.netWorth);
  // A line shows change, so its scale fits the data rather than starting at zero.
  const lo = Math.min(...vals);
  const hi = Math.max(...vals);
  const margin = Math.max((hi - lo) * 0.1, Math.abs(hi) * 0.02, 1);
  const yt = ticks(hi + margin, lo - margin);
  const y0 = yt[0];
  const y1 = yt[yt.length - 1];
  const w = Math.max(width - pad.left - pad.right, 10);
  const h = height - pad.top - pad.bottom;
  const x = (i: number) => pad.left + (data.length > 1 ? (i / (data.length - 1)) * w : w / 2);
  const y = (v: number) => pad.top + h - ((v - y0) / (y1 - y0 || 1)) * h;
  const path = data.map((d, i) => `${i ? "L" : "M"}${x(i)},${y(d.netWorth)}`).join(" ");
  const last = data[data.length - 1];

  const onMove = (e: React.MouseEvent) => {
    const rect = (e.currentTarget as SVGElement).getBoundingClientRect();
    const px = e.clientX - rect.left;
    const i = Math.round(((px - pad.left) / w) * (data.length - 1));
    setHover(Math.max(0, Math.min(data.length - 1, i)));
  };

  return (
    <Box>
      <Group justify="flex-end" mb={6}>
        <ViewToggle table={table} onChange={setTable} />
      </Group>
      {table ? (
        <MonthTable data={data} />
      ) : (
        <Box ref={ref} pos="relative" h={height}>
          {width > 0 && data.length > 0 && (
            <svg
              width={width}
              height={height}
              role="img"
              aria-label={`Net worth by month, ${formatAmount(last.netWorth)} at the end of ${last.long}`}
              onMouseMove={onMove}
              onMouseLeave={() => setHover(null)}
            >
              {yt.map((t) => (
                <g key={t}>
                  <line x1={pad.left} x2={pad.left + w} y1={y(t)} y2={y(t)} stroke={t === 0 ? VIZ.axis : VIZ.grid} strokeWidth={1} />
                  <text x={pad.left - 6} y={y(t) + 4} textAnchor="end" fontSize={11} fill={VIZ.axis}>
                    {compact(t)}
                  </text>
                </g>
              ))}
              {data.map((d, i) => (
                <text key={d.label} x={x(i)} y={height - 6} textAnchor="middle" fontSize={11} fill={VIZ.axis}>
                  {(data.length - 1 - i) % labelEvery(w / Math.max(data.length - 1, 1)) ? "" : d.label}
                </text>
              ))}
              {hover !== null && <line x1={x(hover)} x2={x(hover)} y1={pad.top} y2={pad.top + h} stroke={VIZ.axis} strokeWidth={1} />}
              <path d={path} fill="none" stroke={VIZ.series1} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
              <circle cx={x(data.length - 1)} cy={y(last.netWorth)} r={4} fill={VIZ.series1} stroke="white" strokeWidth={2} />
              {hover !== null && <circle cx={x(hover)} cy={y(data[hover].netWorth)} r={4} fill={VIZ.series1} stroke="white" strokeWidth={2} />}
              <text x={x(data.length - 1) + 8} y={y(last.netWorth) + 4} fontSize={12} fontWeight={600} fill={VIZ.text}>
                {compact(last.netWorth)}
              </text>
            </svg>
          )}
          {hover !== null && data[hover] && (
            <Tooltip x={x(hover)} y={y(data[hover].netWorth)} width={width}>
              <Text size="xs" fw={600} mb={2}>
                End of {data[hover].long}
              </Text>
              <TipRow color={VIZ.series1} label="Net worth" value={formatAmount(data[hover].netWorth)} />
            </Tooltip>
          )}
        </Box>
      )}
    </Box>
  );
}

export interface CategorySpend {
  name: string;
  actual: number;
  budget: number;
}

/** Spending by category this month: horizontal bars, the budget as a tick, value at the tip. */
export function SpendingBars({ data, onSelect }: { data: CategorySpend[]; onSelect?: (name: string) => void }) {
  const { ref, width } = useElementSize();
  const [hover, setHover] = useState<number | null>(null);
  const rowH = 30;
  const labelW = Math.min(130, width * 0.32);
  const valueW = 76;
  const w = Math.max(width - labelW - valueW, 10);
  const max = Math.max(1, ...data.map((d) => Math.max(d.actual, d.budget)));
  const height = data.length * rowH;
  return (
    <Box ref={ref} pos="relative">
      {width > 0 && (
        <svg width={width} height={height} role="img" aria-label="Spending by category this month">
          {data.map((d, i) => {
            const top = i * rowH + (rowH - 14) / 2;
            const bw = (d.actual / max) * w;
            const over = d.budget > 0 && d.actual > d.budget;
            return (
              <g key={d.name} onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)} style={{ cursor: onSelect ? "pointer" : undefined }} onClick={() => onSelect?.(d.name)}>
                <rect x={0} y={i * rowH} width={width} height={rowH} fill={hover === i ? "#f8f9fa" : "transparent"} />
                <text x={0} y={top + 11} fontSize={12} fill={VIZ.text}>
                  {d.name.length > 18 ? `${d.name.slice(0, 17)}…` : d.name}
                </text>
                <path d={barPath(labelW, top, Math.max(bw, 2), 14)} fill={VIZ.series2} />
                {d.budget > 0 && (
                  <line x1={labelW + (d.budget / max) * w} x2={labelW + (d.budget / max) * w} y1={top - 4} y2={top + 18} stroke={VIZ.text} strokeWidth={2} />
                )}
                <text x={labelW + w + 8} y={top + 11} fontSize={12} fill={over ? VIZ.critical : VIZ.text} fontWeight={over ? 600 : 400}>
                  {compact(d.actual)}
                  {over ? " ▲" : ""}
                </text>
              </g>
            );
          })}
        </svg>
      )}
      {hover !== null && data[hover] && (
        <Tooltip x={labelW + 40} y={hover * rowH} width={width}>
          <Text size="xs" fw={600} mb={2}>
            {data[hover].name}
          </Text>
          <TipRow color={VIZ.series2} label="Spent" value={formatAmount(data[hover].actual)} />
          <TipRow color={VIZ.text} label="Budget" value={data[hover].budget > 0 ? formatAmount(data[hover].budget) : "none"} />
        </Tooltip>
      )}
    </Box>
  );
}

/** 50/30/20: one bar split into needs, wants and savings, with the shares labelled. */
export function SplitBar({ parts }: { parts: { label: string; value: number; color: string; target: number }[] }) {
  const total = parts.reduce((s, p) => s + Math.max(p.value, 0), 0);
  return (
    <Box>
      <Box style={{ display: "flex", gap: 2, height: 14, borderRadius: 4, overflow: "hidden" }} role="img" aria-label={parts.map((p) => `${p.label} ${p.value.toFixed(0)}%`).join(", ")}>
        {parts.map((p) =>
          p.value > 0 ? <Box key={p.label} style={{ flex: `${p.value} 0 0`, background: p.color }} title={`${p.label}: ${p.value.toFixed(1)}%`} /> : null,
        )}
        {total === 0 && <Box style={{ flex: 1, background: VIZ.grid }} />}
      </Box>
      <Group mt={8} gap="lg">
        {parts.map((p) => (
          <Group key={p.label} gap={6} wrap="nowrap">
            <span style={{ display: "inline-block", width: 10, height: 10, borderRadius: 2, background: p.color }} />
            <Text size="sm" fw={600} style={{ fontVariantNumeric: "tabular-nums" }}>
              {p.value.toFixed(0)}%
            </Text>
            <Text size="xs" c="dimmed">
              {p.label} (aim {p.target}%)
            </Text>
          </Group>
        ))}
      </Group>
    </Box>
  );
}

export interface BalancePoint {
  date: string; // YYYY-MM-DD
  value: number;
}

/**
 * What is owed over time: the original schedule (grey), what was actually owed (blue),
 * and the projection from today (blue, dashed). Hover shows the values for a month.
 */
export function LoanChart({
  original,
  actual,
  ahead,
  height = 240,
}: {
  original: BalancePoint[];
  actual: BalancePoint[];
  ahead: BalancePoint[];
  height?: number;
}) {
  const { ref, width } = useElementSize();
  const [hover, setHover] = useState<number | null>(null);
  const pad = { top: 16, right: 16, bottom: 24, left: 56 };
  const all = [...original, ...actual, ...ahead];
  if (all.length === 0) return null;
  const t = (d: string) => new Date(d + "T00:00:00Z").getTime();
  const t0 = Math.min(...all.map((p) => t(p.date)));
  const t1 = Math.max(...all.map((p) => t(p.date)));
  const yt = ticks(Math.max(...all.map((p) => p.value), 1));
  const w = Math.max(width - pad.left - pad.right, 10);
  const h = height - pad.top - pad.bottom;
  const x = (d: string) => pad.left + ((t(d) - t0) / (t1 - t0 || 1)) * w;
  const y = (v: number) => pad.top + h - (v / (yt[yt.length - 1] || 1)) * h;
  const path = (pts: BalancePoint[]) => pts.map((p, i) => `${i ? "L" : "M"}${x(p.date)},${y(p.value)}`).join(" ");
  const years: number[] = [];
  const y0 = new Date(t0).getUTCFullYear();
  const y1 = new Date(t1).getUTCFullYear();
  const every = Math.max(1, Math.ceil((y1 - y0 + 1) / Math.max(w / 56, 1)));
  for (let yr = y0 + 1; yr <= y1; yr += every) years.push(yr);
  const months = original.length ? original : ahead;
  const at = (pts: BalancePoint[], d: string) => {
    let best: BalancePoint | undefined;
    for (const p of pts) if (p.date <= d) best = p;
    return best;
  };
  const onMove = (e: React.MouseEvent) => {
    const rect = (e.currentTarget as SVGElement).getBoundingClientRect();
    const tt = t0 + ((e.clientX - rect.left - pad.left) / w) * (t1 - t0);
    let i = 0;
    for (let k = 0; k < months.length; k++) if (t(months[k].date) <= tt) i = k;
    setHover(i);
  };
  const hd = hover !== null ? months[hover]?.date : undefined;
  const now = actual.length ? actual[actual.length - 1] : undefined;
  return (
    <Box>
      <Legend
        items={[
          { color: VIZ.axis, label: "Original schedule", line: true },
          { color: VIZ.series1, label: "Owed (dashed: projected)", line: true },
        ]}
      />
      <Box ref={ref} pos="relative" h={height} mt={6}>
        {width > 0 && (
          <svg
            width={width}
            height={height}
            role="img"
            aria-label={`Amount owed over time${now ? `, ${formatAmount(now.value)} now` : ""}`}
            onMouseMove={onMove}
            onMouseLeave={() => setHover(null)}
          >
            {yt.map((v) => (
              <g key={v}>
                <line x1={pad.left} x2={pad.left + w} y1={y(v)} y2={y(v)} stroke={v === 0 ? VIZ.axis : VIZ.grid} />
                <text x={pad.left - 6} y={y(v) + 4} textAnchor="end" fontSize={11} fill={VIZ.axis}>
                  {compact(v)}
                </text>
              </g>
            ))}
            {years.map((yr) => (
              <text key={yr} x={x(`${yr}-01-01`)} y={height - 6} textAnchor="middle" fontSize={11} fill={VIZ.axis}>
                {yr}
              </text>
            ))}
            <path d={path(original)} fill="none" stroke={VIZ.axis} strokeWidth={1.5} />
            <path d={path(actual)} fill="none" stroke={VIZ.series1} strokeWidth={2} strokeLinejoin="round" />
            <path d={path(ahead)} fill="none" stroke={VIZ.series1} strokeWidth={2} strokeDasharray="5 4" />
            {now && <circle cx={x(now.date)} cy={y(now.value)} r={4} fill={VIZ.series1} stroke="white" strokeWidth={2} />}
            {hd && <line x1={x(hd)} x2={x(hd)} y1={pad.top} y2={pad.top + h} stroke={VIZ.axis} />}
          </svg>
        )}
        {hd && (
          <Tooltip x={x(hd)} y={pad.top + 20} width={width}>
            <Text size="xs" fw={600} mb={2}>
              {new Date(hd).toLocaleDateString("en-MY", { month: "short", year: "numeric" })}
            </Text>
            {at(original, hd) && <TipRow color={VIZ.axis} label="Schedule" value={formatAmount(at(original, hd)!.value)} />}
            {(at([...actual, ...ahead], hd) ?? null) && (
              <TipRow color={VIZ.series1} label={now && hd > now.date ? "Projected" : "Owed"} value={formatAmount(at([...actual, ...ahead], hd)!.value)} />
            )}
          </Tooltip>
        )}
      </Box>
    </Box>
  );
}

export interface ForecastPoint {
  age: number;
  year: number;
  epf: number;
  invest: number;
  cash: number;
  netWorth: number;
}

/** Retirement forecast: EPF, investments and cash stacked by age, net worth as a line. */
export function ForecastChart({ data, retireAge, height = 280 }: { data: ForecastPoint[]; retireAge: number; height?: number }) {
  const { ref, width } = useElementSize();
  const [hover, setHover] = useState<number | null>(null);
  if (data.length === 0) return null;
  const pad = { top: 16, right: 16, bottom: 28, left: 56 };
  const stack = data.map((d) => d.epf + d.invest + d.cash);
  const hi = Math.max(...stack, ...data.map((d) => d.netWorth), 1);
  const lo = Math.min(0, ...data.map((d) => d.netWorth));
  const yt = ticks(hi, lo);
  const w = Math.max(width - pad.left - pad.right, 10);
  const h = height - pad.top - pad.bottom;
  const x = (i: number) => pad.left + (data.length > 1 ? (i / (data.length - 1)) * w : w / 2);
  const y = (v: number) => pad.top + h - ((v - yt[0]) / (yt[yt.length - 1] - yt[0] || 1)) * h;
  const area = (lower: (d: ForecastPoint) => number, upper: (d: ForecastPoint) => number) =>
    data.map((d, i) => `${i ? "L" : "M"}${x(i)},${y(upper(d))}`).join(" ") +
    " " +
    data
      .map((d, i) => [i, d] as const)
      .reverse()
      .map(([i, d]) => `L${x(i)},${y(lower(d))}`)
      .join(" ") +
    " Z";
  const ri = data.findIndex((d) => d.age === retireAge);
  const every = Math.max(1, Math.ceil(data.length / Math.max(w / 44, 1)));
  const onMove = (e: React.MouseEvent) => {
    const rect = (e.currentTarget as SVGElement).getBoundingClientRect();
    const i = Math.round(((e.clientX - rect.left - pad.left) / w) * (data.length - 1));
    setHover(Math.max(0, Math.min(data.length - 1, i)));
  };
  const hd = hover !== null ? data[hover] : null;
  return (
    <Box>
      <Legend
        items={[
          { color: VIZ.series1, label: "EPF" },
          { color: VIZ.series3, label: "Investments" },
          { color: VIZ.series2, label: "Cash" },
          { color: VIZ.text, label: "Net worth (incl. property, less debts)", line: true },
        ]}
      />
      <Box ref={ref} pos="relative" h={height} mt={6}>
        {width > 0 && (
          <svg width={width} height={height} role="img" aria-label="Projected savings by age" onMouseMove={onMove} onMouseLeave={() => setHover(null)}>
            {yt.map((v) => (
              <g key={v}>
                <line x1={pad.left} x2={pad.left + w} y1={y(v)} y2={y(v)} stroke={v === 0 ? VIZ.axis : VIZ.grid} />
                <text x={pad.left - 6} y={y(v) + 4} textAnchor="end" fontSize={11} fill={VIZ.axis}>
                  {compact(v)}
                </text>
              </g>
            ))}
            {data.map((d, i) =>
              i % every === 0 ? (
                <text key={d.age} x={x(i)} y={height - 8} textAnchor="middle" fontSize={11} fill={VIZ.axis}>
                  {d.age}
                </text>
              ) : null,
            )}
            <path d={area(() => 0, (d) => Math.max(d.epf, 0))} fill={VIZ.series1} opacity={0.85} />
            <path d={area((d) => Math.max(d.epf, 0), (d) => Math.max(d.epf, 0) + Math.max(d.invest, 0))} fill={VIZ.series3} opacity={0.85} />
            <path
              d={area(
                (d) => Math.max(d.epf, 0) + Math.max(d.invest, 0),
                (d) => Math.max(d.epf, 0) + Math.max(d.invest, 0) + Math.max(d.cash, 0),
              )}
              fill={VIZ.series2}
              opacity={0.85}
            />
            <path d={data.map((d, i) => `${i ? "L" : "M"}${x(i)},${y(d.netWorth)}`).join(" ")} fill="none" stroke={VIZ.text} strokeWidth={2} />
            {ri >= 0 && (
              <g>
                <line x1={x(ri)} x2={x(ri)} y1={pad.top} y2={pad.top + h} stroke={VIZ.text} strokeDasharray="4 3" />
                <text x={x(ri) + 4} y={pad.top + 10} fontSize={11} fill={VIZ.text}>
                  Retire at {retireAge}
                </text>
              </g>
            )}
            {hd && <line x1={x(hover!)} x2={x(hover!)} y1={pad.top} y2={pad.top + h} stroke={VIZ.axis} />}
          </svg>
        )}
        {hd && (
          <Tooltip x={x(hover!)} y={pad.top + 30} width={width}>
            <Text size="xs" fw={600} mb={2}>
              Age {hd.age} ({hd.year})
            </Text>
            <TipRow color={VIZ.series1} label="EPF" value={formatAmount(hd.epf)} />
            <TipRow color={VIZ.series3} label="Investments" value={formatAmount(hd.invest)} />
            <TipRow color={VIZ.series2} label="Cash" value={formatAmount(hd.cash)} />
            <TipRow color={VIZ.text} label="Net worth" value={formatAmount(hd.netWorth)} />
          </Tooltip>
        )}
      </Box>
    </Box>
  );
}
