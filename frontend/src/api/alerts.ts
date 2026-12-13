import { api } from "./client";

export interface Notice {
  id: number;
  kind: string;
  title: string;
  body: string;
  url: string | null;
  created_at: string | null;
  read: boolean;
}

export interface AlertSettings {
  bills: { on: boolean; days: number };
  budget: { on: boolean; near: number };
  large: { on: boolean; amount: number };
  unusual: { on: boolean };
  price_rise: { on: boolean };
  low_balance: { on: boolean; amount: number };
  system: { on: boolean };
  push: boolean;
  email: boolean;
  quiet: { from: string; to: string };
  email_configured?: boolean;
  devices?: { id: number; label: string | null; created_at: string }[];
}

export const alertsApi = {
  notifications: () => api<{ unread: number; items: Notice[] }>("/notifications"),
  markRead: (ids?: number[]) => api<{ ok: boolean }>("/notifications/read", { method: "POST", body: ids ?? null }),
  settings: () => api<AlertSettings>("/alerts/settings"),
  save: (s: AlertSettings) => {
    const { email_configured: _e, devices: _d, ...body } = s;
    return api<AlertSettings>("/alerts/settings", { method: "PUT", body });
  },
  pushKey: () => api<{ key: string }>("/alerts/push-key"),
  subscribe: (sub: { endpoint: string; keys: Record<string, string>; label: string }) =>
    api<{ id: number }>("/alerts/push-subscriptions", { method: "POST", body: sub }),
  unsubscribe: (id: number) => api<void>(`/alerts/push-subscriptions/${id}`, { method: "DELETE" }),
  test: () => api<{ delivery: Record<string, unknown> | null }>("/alerts/test", { method: "POST" }),
  check: () => api<{ new: Notice[] }>("/alerts/check", { method: "POST" }),
};

function urlBase64ToUint8Array(base64: string): Uint8Array {
  const pad = "=".repeat((4 - (base64.length % 4)) % 4);
  const raw = atob((base64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

/** Asks this browser for permission and registers it for push alerts. */
export async function enablePush(): Promise<string> {
  if (!("serviceWorker" in navigator) || !("PushManager" in window)) {
    return "This browser can't receive push notifications. On iPhone, add the app to the Home Screen first and open it from there.";
  }
  const reg = await navigator.serviceWorker.getRegistration();
  if (!reg) return "Notifications work in the installed app on your server (not in this development preview).";
  const permission = await Notification.requestPermission();
  if (permission !== "granted") return "Notifications were not allowed. You can allow them in the browser's site settings.";
  const { key } = await alertsApi.pushKey();
  const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: urlBase64ToUint8Array(key) as BufferSource });
  const json = sub.toJSON() as { endpoint: string; keys: Record<string, string> };
  const label = /iPhone|iPad/.test(navigator.userAgent)
    ? "iPhone"
    : /Android/.test(navigator.userAgent)
      ? "Android phone"
      : /Mac/.test(navigator.userAgent)
        ? "Mac"
        : /Windows/.test(navigator.userAgent)
          ? "Windows PC"
          : "This device";
  await alertsApi.subscribe({ endpoint: json.endpoint, keys: json.keys, label });
  return "";
}
