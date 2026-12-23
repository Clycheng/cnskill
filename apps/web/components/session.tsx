"use client";

import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { api, ApiError, type Me } from "@/lib/api";

interface Session {
  /** undefined 表示还在读取，null 表示没有登录 */
  me: Me | null | undefined;
  error: string | null;
  setMe: (me: Me | null) => void;
  refresh: () => Promise<void>;
}

const Context = createContext<Session | null>(null);

export function SessionProvider({ children }: { children: React.ReactNode }) {
  const [me, setMe] = useState<Me | null | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);
  const refresh = useCallback(async () => {
    try {
      setMe(await api<Me>("/api/me"));
      setError(null);
    } catch (e) {
      setMe(null);
      setError(e instanceof ApiError && e.status === 401 ? null : (e as Error).message);
    }
  }, []);
  useEffect(() => {
    refresh();
  }, [refresh]);
  return <Context.Provider value={{ me, error, setMe, refresh }}>{children}</Context.Provider>;
}

export function useSession(): Session {
  const s = useContext(Context);
  if (!s) throw new Error("useSession 要放在 SessionProvider 里");
  return s;
}
