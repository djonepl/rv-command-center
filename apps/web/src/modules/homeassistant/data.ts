import { useQuery } from "@tanstack/react-query";
import { api } from "../../core/api";
import type { EntityList, HAStatus } from "./types";

export const useHAStatus = (enabled = true) =>
  useQuery<HAStatus>({ queryKey: ["homeassistant", "status"], queryFn: () => api("/api/homeassistant/status"), refetchInterval: 15_000, enabled });

export interface EntityFilter { q: string; domain: string; device_class: string; unit: string; limit?: number }

export const useHAEntities = (f: EntityFilter, enabled = true) =>
  useQuery<EntityList>({
    queryKey: ["homeassistant", "entities", f],
    queryFn: () => api(`/api/homeassistant/entities?${new URLSearchParams({ ...f, limit: String(f.limit ?? 200) } as Record<string, string>)}`),
    enabled, placeholderData: (prev) => prev,
  });

export const STATE_LABEL: Record<HAStatus["state"], string> = {
  not_set_up: "Not set up", connecting: "Connecting…", connected: "Connected", stale: "No recent data", error: "Connection problem", disabled: "Turned off",
};
