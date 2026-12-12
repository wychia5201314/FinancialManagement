import { Alert, Autocomplete, Button, Group, Select, Stack, TextInput } from "@mantine/core";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";

import { attachmentsApi, type ReceiptFields } from "../api/attachments";
import { ledgerApi } from "../api/ledger";
import { parseCents, centsToString, todayMY } from "../lib";
import { categoryOptions } from "./categoryOptions";
import { DateField } from "./DateField";

const LAST_ACCOUNT = "fm.quick.account";

/**
 * A spending entry in one go: from which account, how much, to whom, for what.
 * Prefilled from a receipt when there is one, which is then attached to it.
 */
export function QuickEntry({
  fields,
  attachmentId,
  onSaved,
  submitLabel = "Save",
  big = false,
}: {
  fields?: ReceiptFields | null;
  attachmentId?: number | null;
  onSaved: (txnId: number) => void;
  submitLabel?: string;
  big?: boolean;
}) {
  const qc = useQueryClient();
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: ledgerApi.accounts });
  const payees = useQuery({ queryKey: ["payees"], queryFn: ledgerApi.payees });
  const [account, setAccount] = useState<string | null>(() => localStorage.getItem(LAST_ACCOUNT));
  const [when, setWhen] = useState(todayMY());
  const [amount, setAmount] = useState("");
  const [payee, setPayee] = useState("");
  const [category, setCategory] = useState<string | null>(null);
  const [memo, setMemo] = useState("");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!fields) return;
    if (fields.date) setWhen(fields.date);
    if (fields.total) setAmount(fields.total);
    if (fields.payee || fields.merchant) setPayee(fields.payee ?? fields.merchant ?? "");
    if (fields.category_id) setCategory(String(fields.category_id));
  }, [fields]);

  // A known payee brings its usual category.
  useEffect(() => {
    const p = (payees.data ?? []).find((x) => x.name.toLowerCase() === payee.trim().toLowerCase());
    if (p?.default_account_id && !category) setCategory(String(p.default_account_id));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [payee, payees.data]);

  const money = useMemo(
    () =>
      (accounts.data ?? [])
        .filter((a) => (a.type === "ASSET" || a.type === "LIABILITY") && !a.is_closed && a.currency === "MYR")
        .map((a) => ({ value: String(a.id), label: a.full_name })),
    [accounts.data],
  );
  const cats = useMemo(() => categoryOptions(accounts.data ?? [], account ? Number(account) : undefined), [accounts.data, account]);

  const save = useMutation({
    mutationFn: async () => {
      const cents = parseCents(amount);
      if (!account) throw new Error("Choose the account you paid from.");
      if (cents === null || cents <= 0) throw new Error("Enter the amount spent.");
      if (!category) throw new Error("Choose a category.");
      const amt = centsToString(cents);
      const txn = await ledgerApi.createTxn({
        date: when,
        payee: payee.trim() || null,
        memo: memo.trim() || null,
        reference: null,
        tags: [],
        postings: [
          { account_id: Number(account), amount: `-${amt}`, memo: null, cleared: "U" },
          { account_id: Number(category), amount: amt, memo: null, cleared: "U" },
        ],
      });
      if (attachmentId) await attachmentsApi.link(attachmentId, txn.id);
      return txn.id;
    },
    onSuccess: async (id) => {
      localStorage.setItem(LAST_ACCOUNT, account!);
      setAmount("");
      setPayee("");
      setCategory(null);
      setMemo("");
      await qc.invalidateQueries();
      onSaved(id);
    },
    onError: (e: Error) => setError(e.message),
  });

  const size = big ? "md" : "sm";
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        setError(null);
        save.mutate();
      }}
    >
      <Stack gap="xs">
        {error && (
          <Alert color="red" py={4}>
            {error}
          </Alert>
        )}
        <Group grow align="flex-end">
          <TextInput label="Amount (RM)" size={size} inputMode="decimal" value={amount} onChange={(e) => setAmount(e.currentTarget.value)} required autoFocus={big} />
          <DateField label="Date" value={when} onChange={(v) => v && setWhen(v)} />
        </Group>
        <Autocomplete label="Paid to" size={size} value={payee} onChange={setPayee} data={(payees.data ?? []).map((p) => p.name)} limit={8} />
        <Select key={`cats-${cats.length}`} label="Category" size={size} data={cats} value={category} onChange={setCategory} searchable allowDeselect={false} required />
        <Select key={`money-${money.length}`} label="Paid from" size={size} data={money} value={account} onChange={setAccount} searchable allowDeselect={false} required />
        <TextInput label="Memo" size={size} value={memo} onChange={(e) => setMemo(e.currentTarget.value)} />
        <Button type="submit" size={size} loading={save.isPending} fullWidth={big}>
          {submitLabel}
        </Button>
      </Stack>
    </form>
  );
}
