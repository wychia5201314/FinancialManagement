import { AppShell, Burger, Button, Group, NavLink, ScrollArea, Text } from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { NavLink as RouterLink, Outlet, useLocation } from "react-router-dom";

import { controlApi } from "../api/control";
import { ledgerApi } from "../api/ledger";
import { isMoneyAccount } from "../accountKinds";
import { useAuth } from "../auth";
import { formatAmount } from "../lib";
import { flushQueue } from "../offline";
import { Bell } from "./Bell";

const NAV: { to: string; label: string; soon?: string }[] = [
  { to: "/", label: "Dashboard" },
  { to: "/capture", label: "Capture" },
  { to: "/accounts", label: "Accounts" },
  { to: "/categories", label: "Categories" },
  { to: "/payees", label: "Payees" },
  { to: "/import", label: "Import" },
  { to: "/rules", label: "Rules" },
  { to: "/investments", label: "Investments" },
  { to: "/loans", label: "Loans" },
  { to: "/commute", label: "Commute" },
  { to: "/schedules", label: "Scheduled" },
  { to: "/receipts", label: "Receipts" },
  { to: "/budget", label: "Budget" },
  { to: "/forecast", label: "Retirement & goals" },
  { to: "/reports", label: "Reports" },
  { to: "/insights", label: "Insights" },
  { to: "/settings", label: "Settings" },
];

export function AppLayout() {
  const [opened, { toggle, close }] = useDisclosure();
  const { me, logout } = useAuth();
  const location = useLocation();
  const accounts = useQuery({ queryKey: ["accounts"], queryFn: ledgerApi.accounts });
  // Record automatic schedules that have come due, once when the app opens.
  const qc = useQueryClient();
  useEffect(() => {
    controlApi
      .runDue()
      .then((r) => (r.posted.length ? qc.invalidateQueries() : undefined))
      .catch(() => undefined);
  }, [qc]);
  useEffect(() => {
    const send = () => flushQueue().then((n) => (n ? qc.invalidateQueries() : undefined));
    void send();
    window.addEventListener("online", send);
    return () => window.removeEventListener("online", send);
  }, [qc]);
  const open = (accounts.data ?? []).filter((a) => isMoneyAccount(a) && !a.is_closed);

  return (
    <AppShell header={{ height: 56 }} navbar={{ width: 250, breakpoint: "sm", collapsed: { mobile: !opened } }} padding="md">
      <AppShell.Header>
        <Group h="100%" px="md" justify="space-between">
          <Group>
            <Burger opened={opened} onClick={toggle} hiddenFrom="sm" size="sm" aria-label="Menu" />
            <Text fw={700}>Financial Management</Text>
          </Group>
          <Group>
            <Bell />
            <Text size="sm" c="dimmed" visibleFrom="xs">
              {me?.username}
            </Text>
            <Button variant="default" size="xs" onClick={() => void logout()}>
              Sign out
            </Button>
          </Group>
        </Group>
      </AppShell.Header>
      <AppShell.Navbar p="xs">
        <AppShell.Section grow component={ScrollArea}>
          {NAV.map((item) => (
            <div key={item.to}>
              <NavLink
                component={RouterLink}
                to={item.to}
                label={item.label}
                description={item.soon ? `Coming in ${item.soon}` : undefined}
                disabled={!!item.soon}
                active={item.to === "/" ? location.pathname === "/" : location.pathname.startsWith(item.to)}
                onClick={close}
              />
              {item.to === "/accounts" &&
                open.map((a) => (
                  <NavLink
                    key={a.id}
                    component={RouterLink}
                    to={`/accounts/${a.id}`}
                    onClick={close}
                    active={location.pathname === `/accounts/${a.id}`}
                    pl={28}
                    py={4}
                    label={
                      <Group justify="space-between" wrap="nowrap" gap="xs">
                        <Text size="sm" truncate>
                          {a.name}
                        </Text>
                        <Text size="xs" c={Number(a.market_value) < 0 ? "red.7" : "dimmed"} style={{ fontVariantNumeric: "tabular-nums" }}>
                          {formatAmount(a.market_value)}
                        </Text>
                      </Group>
                    }
                  />
                ))}
            </div>
          ))}
        </AppShell.Section>
      </AppShell.Navbar>
      <AppShell.Main>
        <Outlet />
      </AppShell.Main>
    </AppShell>
  );
}
