"use client";
import { useCallback, useEffect, useState } from "react";
import { api, type User } from "./api";

export function useUser() {
  const [user, setUser] = useState<User | null | undefined>(undefined);
  const refresh = useCallback(() => api<User>("/auth/me").then(setUser).catch(() => setUser(null)), []);
  useEffect(() => { refresh(); }, [refresh]);
  return { user, refresh };
}
