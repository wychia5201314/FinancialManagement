import { Group, Progress, Text, TextInput } from "@mantine/core";
import { useEffect, useState } from "react";

import type { BudgetStatus } from "../api/budget";
import { centsToString, formatAmount, parseCents, toCents } from "../lib";
import { VIZ } from "./charts";

/** Status is never colour alone: each has a symbol and a word. */
export const STATUS: Record<BudgetStatus, { color: string; label: string; icon: string } | null> = {
  ok: { color: VIZ.good, label: "On track", icon: "✓" },
  near: { color: VIZ.warning, label: "Near limit", icon: "●" },
  over: { color: VIZ.critical, label: "Over", icon: "▲" },
  short: { color: VIZ.warning, label: "Below plan", icon: "●" },
  unbudgeted: { color: "#868e96", label: "No budget", icon: "–" },
  none: null,
};

export function StatusLabel({ status }: { status: BudgetStatus }) {
  const s = STATUS[status];
  if (!s) return null;
  return (
    <Group gap={4} wrap="nowrap">
      <Text size="xs" c={s.color} fw={700} aria-hidden>
        {s.icon}
      </Text>
      <Text size="xs" c="dimmed">
        {s.label}
      </Text>
    </Group>
  );
}

export function BudgetProgress({ pct, status }: { pct: number | null; status: BudgetStatus }) {
  if (pct === null) return null;
  const s = STATUS[status];
  return <Progress value={Math.min(pct, 100)} color={s?.color ?? VIZ.series1} size="sm" radius="xl" aria-label={`${pct}% used`} />;
}

/** An amount input that saves when you leave it. Empty or 0 clears the budget. */
export function AmountCell({
  value,
  onSave,
  label,
  disabled,
  width = 100,
}: {
  value: string;
  onSave: (amount: string) => void;
  label: string;
  disabled?: boolean;
  width?: number;
}) {
  const shown = toCents(value) === 0 ? "" : formatAmount(value);
  const [text, setText] = useState(shown);
  const [error, setError] = useState(false);
  useEffect(() => setText(shown), [shown]);
  const commit = () => {
    const c = text.trim() === "" ? 0 : parseCents(text);
    if (c === null || c < 0) {
      setError(true);
      return;
    }
    setError(false);
    if (c !== toCents(value)) onSave(centsToString(c));
    else setText(shown);
  };
  return (
    <TextInput
      size="xs"
      w={width}
      value={text}
      disabled={disabled}
      placeholder="–"
      aria-label={label}
      error={error}
      styles={{ input: { textAlign: "right", fontVariantNumeric: "tabular-nums" } }}
      onChange={(e) => setText(e.currentTarget.value)}
      onBlur={commit}
      onFocus={(e) => e.currentTarget.select()}
      onKeyDown={(e) => {
        if (e.key === "Enter") e.currentTarget.blur();
        if (e.key === "Escape") {
          setText(shown);
          setError(false);
        }
      }}
    />
  );
}
