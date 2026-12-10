import { DateInput, type DateInputProps } from "@mantine/dates";

/**
 * Reads a date typed the Malaysian way: day first. Accepts 9/12/2026, 09-12-26,
 * 9.12.2026, and ISO 2026-12-09. Returns YYYY-MM-DD, or null if it isn't a real date.
 */
export function parseDayFirst(input: string): string | null {
  const s = input.trim();
  let y: number, m: number, d: number;
  let match = /^(\d{4})-(\d{1,2})-(\d{1,2})$/.exec(s);
  if (match) {
    [y, m, d] = [Number(match[1]), Number(match[2]), Number(match[3])];
  } else {
    match = /^(\d{1,2})[/.\-\s](\d{1,2})[/.\-\s](\d{2}|\d{4})$/.exec(s);
    if (!match) return null;
    [d, m, y] = [Number(match[1]), Number(match[2]), Number(match[3])];
    if (y < 100) y += 2000;
  }
  const dt = new Date(Date.UTC(y, m - 1, d));
  if (dt.getUTCFullYear() !== y || dt.getUTCMonth() !== m - 1 || dt.getUTCDate() !== d) return null;
  return `${y}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
}

/** A date input that always shows and accepts DD/MM/YYYY, whatever the browser's language. Value is YYYY-MM-DD or "". */
export function DateField({
  value,
  onChange,
  ...props
}: Omit<DateInputProps, "value" | "onChange"> & { value: string; onChange: (v: string) => void }) {
  return (
    <DateInput
      valueFormat="DD/MM/YYYY"
      dateParser={parseDayFirst}
      placeholder="DD/MM/YYYY"
      firstDayOfWeek={1}
      value={value || null}
      onChange={(v) => onChange(v ?? "")}
      {...props}
    />
  );
}
