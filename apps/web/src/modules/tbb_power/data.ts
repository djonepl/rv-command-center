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

export const fmtMeasure = (m: MeasureNow | undefined) => (m ? fmt(m.value, m.decimals, m.unit) : "—");

export const measureOf = (d: DeviceNow | undefined, key: string) => d?.measures.find((m) => m.key === key);

export const DEVICE_LABEL: Record<DeviceStatus, string> = {
  online: "Online", partial: "Some readings missing", stale: "Stale", offline: "Offline", disconnected: "Disconnected",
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
  return s === "online" ? "ds-live" : s === "partial" || s === "stale" ? "ds-stale" : "ds-offline";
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
