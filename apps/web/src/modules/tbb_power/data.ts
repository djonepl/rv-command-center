import { useQuery } from "@tanstack/react-query";
import { api } from "../../core/api";
import type { ConnectionState, DeviceNow, DeviceStatus, KindDef, MeasureNow, MeasureStatus, Range, TBBHistory, TBBNow } from "./types";

// Under ["tbb"] so the live sync refreshes them when Home Assistant pushes new readings (every ~5 s).
export const useTBB = (enabled = true) =>
  useQuery<TBBNow>({ queryKey: ["tbb", "current"], queryFn: () => api("/api/tbb/current"), refetchInterval: 15_000, enabled });

export const useTBBHistory = (device: string | undefined, range: Range) =>
  useQuery<TBBHistory>({
    queryKey: ["tbb", "history", device, range], queryFn: () => api(`/api/tbb/history?device=${encodeURIComponent(device!)}&range=${range}`),
    enabled: Boolean(device), refetchInterval: 60_000, placeholderData: (prev) => prev,
  });

export const useTBBKinds = () => useQuery<{ kinds: KindDef[] }>({ queryKey: ["tbb", "kinds"], queryFn: () => api("/api/tbb/kinds"), staleTime: Infinity });

/** A number with the measurement's precision and Home Assistant's unit. Missing values are a dash, never 0. */
export function fmt(value: number | null | undefined, decimals: number | null, unit: string | null): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "—";
  const n = decimals === null ? String(value) : value.toFixed(decimals);
  return unit ? `${n} ${unit}` : n;
}

/** Session uptime and other durations: "1 h 23 min 45 s". */
export function duration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds) || seconds < 0) return "—";
  const s = Math.floor(seconds);
  const d = Math.floor(s / 86400);
  const h = Math.floor((s % 86400) / 3600);
  const m = Math.floor((s % 3600) / 60);
  const parts = [d ? `${d} d` : "", d || h ? `${h} h` : "", d || h || m ? `${m} min` : "", `${s % 60} s`];
  return parts.filter(Boolean).join(" ");
}

/** A measurement for display: numbers with their precision and unit, timestamps as local time, text as is. */
export function fmtMeasure(m: MeasureNow | undefined): string {
  if (!m || m.value === null || m.value === undefined) return "—";
  if (m.value_type === "timestamp") return new Date(String(m.value)).toLocaleString();
  if (m.value_type === "text") return String(m.value);
  if (typeof m.value !== "number") return "—";
  if (m.key === "session_uptime" && (m.unit === "s" || !m.unit)) return duration(m.value);
  return fmt(m.value, m.decimals, m.unit);
}

/** Seconds since the device's last successful communication, counted live between server updates. */
export function commAge(d: DeviceNow, now = Date.now()): number | null {
  if (d.communication.last_at) return Math.max(0, (now - Date.parse(d.communication.last_at)) / 1000);
  return d.communication.age_seconds;
}

export const measureOf = (d: DeviceNow | undefined, key: string) => d?.measures.find((m) => m.key === key);

export const DEVICE_LABEL: Record<DeviceStatus, string> = {
  online: "Online", degraded: "Degraded", stale: "Stale", offline: "Offline", disconnected: "HA disconnected",
};

export const MEASURE_LABEL: Record<MeasureStatus, string> = {
  ok: "OK", stale: "Stale", unavailable: "Unavailable", not_found: "Not found in Home Assistant", not_configured: "Not set up",
};

export const CONNECTION_LABEL: Record<ConnectionState, string> = {
  connected: "Connected", connecting: "Connecting…", stale: "No recent data", error: "Disconnected", not_set_up: "Home Assistant not set up",
  disabled: "Home Assistant module off",
};

/** Badge colour class (shared ds-* styles): live, stale, offline. */
export function badgeClass(s: DeviceStatus): string {
  return s === "online" ? "ds-live" : s === "degraded" || s === "stale" ? "ds-stale" : "ds-offline";
}

/** "8 s ago", finer than the shared ago() since readings arrive every few seconds. */
export function since(iso: string | null | undefined, now = Date.now()): string {
  if (!iso) return "never";
  const s = Math.max(0, Math.round((now - Date.parse(iso)) / 1000));
  if (s < 60) return `${s} s ago`;
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}

/** Rounded y-axis bounds with 4 even steps (the chart draws 5 grid lines). Power and current start at 0. */
export function yBounds(values: number[], fromZero: boolean): [number, number] {
  if (values.length === 0) return [0, 1];
  let lo = Math.min(...values);
  let hi = Math.max(...values);
  if (fromZero) lo = Math.min(0, lo);
  if (hi - lo < 1e-9) { hi += 1; if (!fromZero) lo -= 1; }
  const r = (v: number) => Number(v.toFixed(6));
  let mag = 10 ** Math.floor(Math.log10((hi - lo) / 4));
  for (;;) {
    for (const m of [1, 1.5, 2, 2.5, 3, 4, 5]) {
      const step = m * mag;
      const start = Math.floor(lo / step + 1e-9) * step;
      if (start + 4 * step >= hi - 1e-9) return [r(start), r(start + 4 * step)];
    }
    mag *= 10;
  }
}
