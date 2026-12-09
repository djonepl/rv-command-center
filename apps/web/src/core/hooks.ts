import { useQuery } from "@tanstack/react-query";
import { api, ApiError } from "./api";
import type { ModuleInfo, User } from "./types";

export function useMe() {
  return useQuery<User | null>({
    queryKey: ["me"],
    queryFn: async () => {
      try {
        return await api<User>("/api/auth/me");
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) return null;
        throw err;
      }
    },
    staleTime: 60_000,
  });
}

export function useModules(enabled = true) {
  return useQuery<ModuleInfo[]>({ queryKey: ["modules"], queryFn: () => api("/api/modules"), enabled });
}

export function useUsers() {
  return useQuery<User[]>({ queryKey: ["users"], queryFn: () => api("/api/users") });
}

export function useSystemInfo() {
  return useQuery<{ version: string; demo_mode: boolean }>({
    queryKey: ["system-info"],
    queryFn: () => api("/api/system/info"),
    staleTime: Infinity,
  });
}
