import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";

import { ApiError, authApi, type Me } from "./api/client";

interface AuthState {
  me: Me | null;
  loading: boolean;
  refresh: () => Promise<void>;
  logout: () => Promise<void>;
}

const ME_KEY = "fm.me";
/** What this device keeps for working offline; removed when signing out. */
export const OFFLINE_KEYS = [ME_KEY, "fm.accounts", "fm.payees"];

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [loading, setLoading] = useState(true);

  const refresh = useCallback(async () => {
    try {
      const m = await authApi.me();
      setMe(m);
      localStorage.setItem(ME_KEY, JSON.stringify(m));
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        setMe(null);
        localStorage.removeItem(ME_KEY);
      } else if (e instanceof TypeError) {
        // No connection: keep working from what this device already knows, so that
        // spending can still be captured; it is sent once the server is reachable.
        const cached = localStorage.getItem(ME_KEY);
        setMe(cached ? (JSON.parse(cached) as Me) : null);
      } else throw e;
    } finally {
      setLoading(false);
    }
  }, []);

  const logout = useCallback(async () => {
    try {
      await authApi.logout();
    } finally {
      setMe(null);
      for (const k of OFFLINE_KEYS) localStorage.removeItem(k);
    }
  }, []);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  return <AuthContext.Provider value={{ me, loading, refresh, logout }}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const ctx = useContext(AuthContext);
  if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
  return ctx;
}
