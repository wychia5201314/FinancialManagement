export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

/** Calls the API. Every request carries the header the server's CSRF guard expects. */
export async function api<T>(path: string, options: { method?: string; body?: unknown } = {}): Promise<T> {
  const res = await fetch(`/api${path}`, {
    method: options.method ?? "GET",
    credentials: "same-origin",
    headers: {
      "X-Requested-With": "fetch",
      ...(options.body !== undefined ? { "Content-Type": "application/json" } : {}),
    },
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
  });
  if (!res.ok) {
    let message = res.statusText;
    try {
      const data = await res.json();
      if (typeof data.detail === "string") message = data.detail;
      else if (Array.isArray(data.detail)) message = "Please check the values you entered.";
    } catch {
      /* not JSON */
    }
    throw new ApiError(res.status, message);
  }
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export interface Me {
  username: string;
  base_currency: string;
  timezone: string;
}

export const authApi = {
  me: () => api<Me>("/auth/me"),
  login: (username: string, password: string) =>
    api<{ next: "totp" | "totp_setup" }>("/auth/login", { method: "POST", body: { username, password } }),
  totpSetup: () => api<{ otpauth_uri: string }>("/auth/totp/setup", { method: "POST" }),
  totpVerify: (code: string) =>
    api<{ recovery_codes: string[] | null }>("/auth/totp/verify", { method: "POST", body: { code } }),
  logout: () => api<void>("/auth/logout", { method: "POST" }),
  changePassword: (current_password: string, new_password: string) =>
    api<void>("/auth/password", { method: "POST", body: { current_password, new_password } }),
  regenerateRecoveryCodes: (code: string) =>
    api<{ recovery_codes: string[] }>("/auth/recovery-codes", { method: "POST", body: { code } }),
};
