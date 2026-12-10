import type { ComboboxItem, ComboboxItemGroup } from "@mantine/core";

import type { Account } from "../api/ledger";

/**
 * Options for "Category" pickers: expense and income categories, then transfers to
 * other accounts (shown as "Transfer: <name>"), then other (system) accounts.
 * Closed accounts are left out unless already selected.
 */
export function categoryOptions(accounts: Account[], excludeId?: number, keepIds: number[] = []): ComboboxItemGroup<ComboboxItem>[] {
  const usable = (a: Account) => a.id !== excludeId && (!a.is_closed || keepIds.includes(a.id));
  const items = (pred: (a: Account) => boolean, label = (a: Account) => a.full_name) =>
    accounts
      .filter((a) => usable(a) && pred(a))
      .sort((a, b) => a.full_name.localeCompare(b.full_name))
      .map((a) => ({ value: String(a.id), label: label(a) }));
  return [
    { group: "Expenses", items: items((a) => a.type === "EXPENSE") },
    { group: "Income", items: items((a) => a.type === "INCOME") },
    {
      group: "Transfer to/from account",
      items: items((a) => a.type === "ASSET" || a.type === "LIABILITY", (a) => `Transfer: ${a.name}`),
    },
    { group: "Other", items: items((a) => a.type === "EQUITY") },
  ].filter((g) => g.items.length > 0);
}
