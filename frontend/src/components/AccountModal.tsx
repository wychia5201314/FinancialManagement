import { Alert, Button, Group, Modal, Select, Stack, Text, TextInput, Textarea } from "@mantine/core";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";

import { ledgerApi, type Account } from "../api/ledger";
import { KIND_GROUPS, kindOf } from "../accountKinds";
import { centsToString, parseCents, todayMY } from "../lib";
import { DateField } from "./DateField";

export const CURRENCIES = ["MYR", "USD", "SGD", "EUR", "GBP", "AUD", "NZD", "CNY", "HKD", "JPY", "THB", "IDR", "INR", "CHF", "CAD", "TWD", "KRW", "PHP", "VND", "AED"];

const KIND_OPTIONS = KIND_GROUPS.map((g) => ({
  group: g.group,
  items: g.kinds.map((k) => ({ value: k.subtype, label: k.label })),
}));

/** Add a new account, or edit / close / delete an existing one. */
export function AccountModal({ opened, onClose, account }: { opened: boolean; onClose: () => void; account?: Account }) {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [name, setName] = useState("");
  const [subtype, setSubtype] = useState<string | null>("SAVINGS");
  const [opening, setOpening] = useState("");
  const [openingDate, setOpeningDate] = useState(todayMY());
  const [note, setNote] = useState("");
  const [currency, setCurrency] = useState<string | null>("MYR");
  const [rate, setRate] = useState("");
  const [costMethod, setCostMethod] = useState<string | null>("AVERAGE");
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!opened) return;
    setName(account?.name ?? "");
    setSubtype(account?.subtype ?? "SAVINGS");
    setOpening("");
    setOpeningDate(todayMY());
    setNote(account?.note ?? "");
    setCurrency(account?.currency ?? "MYR");
    setRate("");
    setCostMethod(account?.cost_method ?? "AVERAGE");
    setError(null);
  }, [opened, account]);

  const kind = subtype ? kindOf(subtype) : undefined;
  const done = async (a?: Account) => {
    await qc.invalidateQueries();
    onClose();
    if (a && !account) navigate(`/accounts/${a.id}`);
  };
  const onError = (e: Error) => setError(e.message);

  const create = useMutation({ mutationFn: ledgerApi.createAccount, onSuccess: done, onError });
  const update = useMutation({
    mutationFn: (patch: Parameters<typeof ledgerApi.updateAccount>[1]) => ledgerApi.updateAccount(account!.id, patch),
    onSuccess: () => done(),
    onError,
  });
  const remove = useMutation({ mutationFn: () => ledgerApi.deleteAccount(account!.id), onSuccess: () => done().then(() => navigate("/accounts")), onError });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!kind) return setError("Choose what kind of account this is.");
    const isInvestment = kind.subtype === "INVESTMENT" || kind.subtype === "PRS";
    if (account)
      return update.mutate({
        name,
        subtype: kind.subtype,
        note: note || null,
        ...(isInvestment ? { cost_method: (costMethod ?? "AVERAGE") as "AVERAGE" | "FIFO" } : {}),
      });
    const cents = opening ? parseCents(opening) : 0;
    if (cents === null || cents < 0) return setError("Enter the opening balance as a positive amount, e.g. 1500.00.");
    // A liability's balance is what you owe, stored as a negative amount.
    const signed = kind.type === "LIABILITY" ? -cents : cents;
    create.mutate({
      name,
      type: kind.type,
      subtype: kind.subtype,
      note: note || null,
      opening_balance: centsToString(signed),
      opening_date: cents ? openingDate : null,
      currency: currency ?? "MYR",
      opening_rate: currency !== "MYR" && rate.trim() ? rate.trim() : null,
      cost_method: (costMethod ?? "AVERAGE") as "AVERAGE" | "FIFO",
    });
  };

  return (
    <Modal opened={opened} onClose={onClose} title={account ? `Edit ${account.name}` : "Add account"} size="md">
      <form onSubmit={submit}>
        <Stack>
          {error && <Alert color="red">{error}</Alert>}
          <TextInput label="Name" placeholder="e.g. Maybank Savings" required value={name} onChange={(e) => setName(e.currentTarget.value)} data-autofocus />
          <Select
            label="Kind of account"
            data={account ? KIND_OPTIONS.filter((g) => g.items.some((i) => kindOf(i.value)?.type === account.type)) : KIND_OPTIONS}
            value={subtype}
            onChange={setSubtype}
            searchable
            allowDeselect={false}
          />
          {!account && (
            <Select
              label="Currency"
              description="Ringgit for Malaysian accounts; another currency for e.g. a USD brokerage or SGD savings"
              data={CURRENCIES}
              value={currency}
              onChange={setCurrency}
              searchable
              allowDeselect={false}
            />
          )}
          {account && account.currency !== "MYR" && (
            <Text size="sm" c="dimmed">
              Currency: {account.currency}
            </Text>
          )}
          {(kind?.subtype === "INVESTMENT" || kind?.subtype === "PRS") && (
            <Select
              label="Cost of units sold"
              description="Average cost is the usual Malaysian practice; FIFO (oldest first) matches Quicken's default"
              data={[
                { value: "AVERAGE", label: "Average cost" },
                { value: "FIFO", label: "First in, first out (FIFO)" },
              ]}
              value={costMethod}
              onChange={setCostMethod}
              allowDeselect={false}
            />
          )}
          {!account && (
            <Group grow align="flex-start">
              <TextInput
                label={kind?.type === "LIABILITY" ? "Amount owed today" : "Balance today"}
                description="Leave blank if new"
                placeholder="0.00"
                inputMode="decimal"
                value={opening}
                onChange={(e) => setOpening(e.currentTarget.value)}
              />
              <DateField label="As of" description="Date of that balance" value={openingDate} onChange={setOpeningDate} />
              {currency !== "MYR" && opening && (
                <TextInput
                  label={`Rate (RM per ${currency})`}
                  description="Blank: from the rate table"
                  inputMode="decimal"
                  value={rate}
                  onChange={(e) => setRate(e.currentTarget.value)}
                />
              )}
            </Group>
          )}
          <Textarea label="Note" placeholder="Account number (last 4 digits), branch…" value={note} onChange={(e) => setNote(e.currentTarget.value)} autosize minRows={2} />
          {account && (
            <Text size="sm" c="dimmed">
              {account.posting_count > 0
                ? "This account has transactions, so it can be closed (once its balance is zero) but not deleted."
                : "This account has no transactions and can be deleted."}
            </Text>
          )}
          <Group justify="space-between">
            <Group gap="xs">
              {account && account.posting_count === 0 && (
                <Button variant="default" color="red" onClick={() => window.confirm(`Delete ${account.name}?`) && remove.mutate()}>
                  Delete
                </Button>
              )}
              {account && account.posting_count > 0 && (
                <Button variant="default" onClick={() => update.mutate({ is_closed: !account.is_closed })} loading={update.isPending}>
                  {account.is_closed ? "Reopen account" : "Close account"}
                </Button>
              )}
            </Group>
            <Group gap="xs">
              <Button variant="default" onClick={onClose}>
                Cancel
              </Button>
              <Button type="submit" loading={create.isPending || update.isPending}>
                {account ? "Save" : "Add account"}
              </Button>
            </Group>
          </Group>
        </Stack>
      </form>
    </Modal>
  );
}
