import { MantineProvider } from "@mantine/core";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AuthProvider } from "../auth";
import { LoginPage } from "./LoginPage";

type Handler = (body: unknown) => { status: number; json?: unknown };

function mockApi(routes: Record<string, Handler>) {
  const calls: { path: string; headers: Record<string, string>; body: unknown }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init: RequestInit) => {
      const path = url.replace(/^\/api/, "");
      const body = init.body ? JSON.parse(init.body as string) : undefined;
      calls.push({ path, headers: init.headers as Record<string, string>, body });
      const handler = routes[path];
      const { status, json } = handler ? handler(body) : { status: 404, json: { detail: "nope" } };
      return new Response(json === undefined ? null : JSON.stringify(json), { status });
    }),
  );
  return calls;
}

function renderLogin() {
  render(
    <MantineProvider>
      <MemoryRouter>
        <AuthProvider>
          <LoginPage />
        </AuthProvider>
      </MemoryRouter>
    </MantineProvider>,
  );
}

afterEach(() => vi.unstubAllGlobals());

describe("LoginPage", () => {
  it("shows the server's error for a wrong password", async () => {
    mockApi({
      "/auth/me": () => ({ status: 401, json: { detail: "Not signed in." } }),
      "/auth/login": () => ({ status: 400, json: { detail: "Invalid username or password." } }),
    });
    renderLogin();
    await userEvent.type(screen.getByRole("textbox", { name: /username/i }), "owner");
    await userEvent.type(screen.getByLabelText(/password/i, { selector: "input" }), "wrong");
    await userEvent.click(screen.getByRole("button", { name: /continue/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid username or password.");
  });

  it("goes from password to QR code setup, then shows recovery codes", async () => {
    const calls = mockApi({
      "/auth/me": () => ({ status: 401, json: { detail: "Not signed in." } }),
      "/auth/login": () => ({ status: 200, json: { next: "totp_setup" } }),
      "/auth/totp/setup": () => ({
        status: 200,
        json: { otpauth_uri: "otpauth://totp/FM:owner?secret=JBSWY3DPEHPK3PXP&issuer=FM" },
      }),
      "/auth/totp/verify": () => ({ status: 200, json: { recovery_codes: ["AAAA-BBBB-CCCC", "DDDD-EEEE-FFFF"] } }),
    });
    renderLogin();
    await userEvent.type(screen.getByRole("textbox", { name: /username/i }), "owner");
    await userEvent.type(screen.getByLabelText(/password/i, { selector: "input" }), "a long enough password");
    await userEvent.click(screen.getByRole("button", { name: /continue/i }));

    expect(await screen.findByText("JBSW Y3DP EHPK 3PXP")).toBeTruthy();
    await userEvent.keyboard("123456");
    expect(await screen.findByText("AAAA-BBBB-CCCC")).toBeTruthy();

    const verify = calls.find((c) => c.path === "/auth/totp/verify");
    expect(verify?.body).toEqual({ code: "123456" });
    expect(calls.filter((c) => c.path === "/auth/totp/setup")).toHaveLength(1);
    // Every state-changing call carries the CSRF header.
    for (const c of calls.filter((c) => c.path !== "/auth/me")) {
      expect(c.headers["X-Requested-With"]).toBe("fetch");
    }
  });
});
