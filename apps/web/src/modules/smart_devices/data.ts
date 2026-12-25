import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, post } from "../../core/api";
import type { BatteryItem, Candidate, DeviceEvent, DeviceHistory, SmartDevice, SmartNow, TypesInfo } from "./types";

// Everything under ["smart"] so the live sync refreshes it when Home Assistant reports a change.
export const useSmart = (enabled = true, includeDisabled = false) =>
  useQuery<SmartNow>({
    queryKey: ["smart", "current", includeDisabled],
    queryFn: () => api(`/api/smart-devices/current${includeDisabled ? "?include_disabled=true" : ""}`),
    refetchInterval: 30_000, enabled,
  });

export const useSmartTypes = (enabled = true) =>
  useQuery<TypesInfo>({ queryKey: ["smart", "types"], queryFn: () => api("/api/smart-devices/types"), staleTime: Infinity, enabled });

export type Range = "1h" | "6h" | "24h" | "7d" | "30d";
export const RANGES: Range[] = ["1h", "6h", "24h", "7d", "30d"];

export const useDeviceHistory = (key: string, range: Range, enabled = true) =>
  useQuery<DeviceHistory>({
    queryKey: ["smart", "history", key, range],
    queryFn: () => api(`/api/smart-devices/devices/${encodeURIComponent(key)}/history?range=${range}`),
    refetchInterval: 60_000, placeholderData: (p) => p, enabled,
  });

export const useDeviceEvents = (key: string, enabled = true) =>
  useQuery<{ events: DeviceEvent[] }>({
    queryKey: ["smart", "events", key],
    queryFn: () => api(`/api/smart-devices/devices/${encodeURIComponent(key)}/events?limit=50`), enabled,
  });

export const useBatteries = () =>
  useQuery<{ items: BatteryItem[]; thresholds: { warning: number; critical: number }; note: string }>({
    queryKey: ["smart", "batteries"], queryFn: () => api("/api/smart-devices/batteries"), refetchInterval: 60_000,
  });

export const useDiscover = (q: string, deviceType: string, capability: string, includeAll: boolean, enabled = true) =>
  useQuery<{ candidates: Candidate[]; total: number; hidden: number; source: string; note: string | null }>({
    queryKey: ["smart", "discover", q, deviceType, capability, includeAll],
    queryFn: () => api(`/api/smart-devices/discover?q=${encodeURIComponent(q)}&device_type=${deviceType}&capability=${capability}&include_all=${includeAll}`),
    enabled, staleTime: 20_000,
  });

export function useIdentify(onDone?: (msg: string) => void) {
  return useMutation({
    mutationFn: (key: string) => post<{ pressed: string[]; errors: string[] }>(`/api/smart-devices/devices/${encodeURIComponent(key)}/identify`),
    onSuccess: (r) => onDone?.(r.errors.length ? r.errors.join(" · ") : "Identify sent. The device should blink or beep."),
    onError: (err) => onDone?.(errorMessage(err)),
  });
}

export function useInvalidateSmart() {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ queryKey: ["smart"] });
}

/** Leak sensors with an active leak right now (wet, or offline after reading wet). Dry, offline and unknown are not leaks. */
export const wetLeaks = (now: SmartNow) => now.devices.filter((d) => d.enabled && d.leak?.active);

const groupRank = (d: SmartDevice) => (d.climate ? 0 : d.leak ? 1 : d.contact ? 2 : 3);
/** Same kinds next to each other: climate, leak sensors, doors and hatches, the rest. Keeps the chosen order within a kind. */
export const byGroup = (devices: SmartDevice[]) => [...devices].sort((a, b) => groupRank(a) - groupRank(b));

/** Leak sensors, then doors and hatches, for the dashboard card. A kind without sensors is left out. */
export function safetyGroups(devices: SmartDevice[]): { title: string; items: SmartDevice[] }[] {
  const shown = devices.filter((d) => d.dashboard);
  return [
    { title: "Leak sensors", items: shown.filter((d) => d.leak) },
    { title: "Doors & hatches", items: shown.filter((d) => d.contact && !d.leak) },
  ].filter((g) => g.items.length > 0);
}

// ---- formatting ----
export const fmt1 = (v: number | null | undefined) => (v === null || v === undefined || !Number.isFinite(v) ? "—" : v.toFixed(1));

export function tempText(d: SmartDevice): string {
  const c = d.climate;
  if (!c) return "—";
  if (c.temperature !== null) return `${fmt1(c.temperature)}${c.unit}`;
  if (c.last_known_temperature !== null) return `${fmt1(c.last_known_temperature)}${c.unit}`;
  return "—";
}

export function humText(d: SmartDevice): string {
  const c = d.climate;
  if (!c) return "—";
  if (c.humidity !== null) return `${fmt1(c.humidity)}% RH`;
  if (c.last_known_humidity !== null) return `${fmt1(c.last_known_humidity)}% RH`;
  return "—";
}

export const isStale = (d: SmartDevice) =>
  !!d.climate && ((d.climate.temperature === null && d.climate.last_known_temperature !== null) || (d.climate.humidity === null && d.climate.last_known_humidity !== null));

export const AVAIL_LABEL: Record<string, string> = { online: "Online", unavailable: "Unavailable", unknown: "Unknown", missing: "Not in Home Assistant" };
export const COMFORT_LABEL: Record<string, string> = { comfortable: "Comfortable", cold: "Cool", warm: "Warm", dry: "Dry", humid: "Humid" };

export function duration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—";
  const m = Math.floor(seconds / 60);
  if (m < 1) return `${Math.max(0, Math.round(seconds))} s`;
  if (m < 60) return `${m} min`;
  const h = Math.floor(m / 60);
  if (h < 48) return `${h} h ${m % 60} min`;
  return `${Math.floor(h / 24)} days`;
}

export function when(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  const today = new Date();
  const sameDay = d.toDateString() === today.toDateString();
  return sameDay ? d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : d.toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

export function batteryClass(s: string | undefined): string {
  return s === "critical" || s === "low" ? "sd-bad" : s === "warning" ? "sd-warn" : s === "unknown" ? "sd-muted" : "sd-ok";
}
