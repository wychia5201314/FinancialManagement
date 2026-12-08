import { AppShell, Burger, Group, NavLink, Text, Button } from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import { NavLink as RouterLink, Outlet, useLocation } from "react-router-dom";

import { useAuth } from "../auth";

const NAV = [
  { to: "/", label: "Dashboard" },
  { to: "/accounts", label: "Accounts", soon: "Phase 1" },
  { to: "/budget", label: "Budget", soon: "Phase 3" },
  { to: "/reports", label: "Reports", soon: "Phase 4" },
  { to: "/import", label: "Import", soon: "Phase 2" },
  { to: "/settings", label: "Settings" },
];

export function AppLayout() {
  const [opened, { toggle, close }] = useDisclosure();
  const { me, logout } = useAuth();
  const location = useLocation();

  return (
    <AppShell
      header={{ height: 56 }}
      navbar={{ width: 220, breakpoint: "sm", collapsed: { mobile: !opened } }}
      padding="md"
    >
      <AppShell.Header>
        <Group h="100%" px="md" justify="space-between">
          <Group>
            <Burger opened={opened} onClick={toggle} hiddenFrom="sm" size="sm" aria-label="Menu" />
            <Text fw={700}>Financial Management</Text>
          </Group>
          <Group>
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
        {NAV.map((item) => (
          <NavLink
            key={item.to}
            component={RouterLink}
            to={item.to}
            label={item.label}
            description={item.soon ? `Coming in ${item.soon}` : undefined}
            disabled={!!item.soon}
            active={location.pathname === item.to}
            onClick={close}
          />
        ))}
      </AppShell.Navbar>
      <AppShell.Main>
        <Outlet />
      </AppShell.Main>
    </AppShell>
  );
}
