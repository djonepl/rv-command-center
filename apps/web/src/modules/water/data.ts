import { useQuery } from "@tanstack/react-query";
import { api } from "../../core/api";
import type { Unit, WaterDiagnostics, WaterHistory, WaterNow, WaterPoint, WaterSession, WaterStatus } from "./types";

// Under ["water"] so the live sync refreshes them when Home Assistant pushes new readings.
export const useWater = (enabled = true) =>
  useQuery<WaterNow>({ queryKey: ["water", "current"], queryFn: () => api("/api/water/current"), refetchInterval: 15_000, enabled });

export const useWaterHistory = (unit: Unit, count: number, enabled = true) =>
  useQuery<WaterHistory>({
    queryKey: ["water-history", unit, count], queryFn: () => api(`/api/water/history?unit=${unit}&count=${count}`),
    refetchInterval: 60_000, placeholderData: (prev) => prev, enabled,
  });

export const useWaterSessions = (limit: number) =>
  useQuery<{ sessions: WaterSession[]; more: boolean }>({
    queryKey: ["water-history", "sessions", limit], queryFn: () => api(`/api/water/sessions?limit=${limit}`),
    refetchInterval: 60_000, placeholderData: (prev) => prev,
  });

export const useWaterDiagnostics = () =>
  useQuery<WaterDiagnostics>({ queryKey: ["water-history", "diagnostics"], queryFn: () => api("/api/water/diagnostics"), refetchInterval: 60_000 });

/** Gallons: one decimal while small, whole numbers above 100. A missing value is a dash, never 0. */
export function gal(v: number | null | undefined, unit = true): string {
  if (v == null || !Number.isFinite(v)) return "—";
  const n = v >= 100 ? Math.round(v).toLocaleString("en-US") : v.toFixed(1);
  return unit ? `${n} gal` : n;
}

export const gpm = (v: number | null | undefined) => (v == null || !Number.isFinite(v) ? "—" : v.toFixed(v < 10 ? 2 : 1));

/** "45 s", "3 min 20 s", "1 h 12 min" */
export function lasted(seconds: number | null | undefined): string {
  if (seconds == null || !Number.isFinite(seconds) || seconds < 0) return "—";
  const s = Math.round(seconds), h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
  if (h) return `${h} h ${m} min`;
  return m ? `${m} min${s % 60 && m < 10 ? ` ${s % 60} s` : ""}` : `${s} s`;
}

export const STATUS: Record<WaterStatus, { label: string; tone: "ok" | "warn" | "off" }> = {
  online: { label: "Online", tone: "ok" },
  quiet: { label: "No recent report", tone: "warn" },
  unavailable: { label: "Meter unavailable", tone: "off" },
  problem: { label: "Reading not understood", tone: "warn" },
  not_set: { label: "Not set up", tone: "off" },
  not_found: { label: "Not in Home Assistant", tone: "off" },
  disconnected: { label: "Home Assistant disconnected", tone: "off" },
};

/** Today so far, with water that is running or just ran before the meter's counter has caught up. */
export function todayGallons(w: WaterNow): number | null {
  const t = w.totals?.today.gallons;
  return t == null && !w.pending_gallons ? null : (t ?? 0) + w.pending_gallons;
}

/** What the flow indicator says. An unknown flow is never "off". */
export function flowText(w: WaterNow): string {
  if (w.flow_gpm == null) return w.current ? "Contact lost while running" : "Flow unknown";
  return w.running ? "Water is running" : "No water running";
}

const zoned = (iso: string, tz: string, o: Intl.DateTimeFormatOptions) => {
  try { return new Date(iso).toLocaleString("en-US", { ...o, timeZone: tz }); } catch { return new Date(iso).toLocaleString("en-US", o); }
};
const dayOf = (iso: string, o: Intl.DateTimeFormatOptions) => new Date(`${iso}T12:00:00`).toLocaleDateString("en-US", o);

export function tick(p: WaterPoint, unit: Unit, tz: string): string {
  if (unit === "hour") return zoned(p.at, tz, { hour: "numeric" });
  return dayOf(p.at, unit === "month" ? { month: "short" } : { month: "short", day: "numeric" });
}

export function title(p: WaterPoint, unit: Unit, tz: string): string {
  if (unit === "hour") return zoned(p.at, tz, { weekday: "short", month: "short", day: "numeric", hour: "numeric" });
  if (unit === "month") return dayOf(p.at, { month: "long", year: "numeric" });
  const d = dayOf(p.at, { weekday: "short", month: "short", day: "numeric" });
  return unit === "week" ? `Week of ${d}` : d;
}

export const when = (iso: string, tz: string) => zoned(iso, tz, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });

/** A round axis maximum at or above v. */
export function niceMax(v: number): number {
  if (!(v > 0)) return 1;
  const p = 10 ** Math.floor(Math.log10(v)), n = v / p;
  return ([1, 1.5, 2, 3, 4, 5, 6, 8, 10].find((x) => n <= x + 1e-9) ?? 10) * p;
}

export const EVENT: Record<string, string> = {
  started: "Tracking began", reset: "The meter's counter restarted", restored: "The counter's old value came back",
  jump_ignored: "Impossible jump, not counted", meter_changed: "Another counter was chosen",
};
export const PROBLEM: Record<string, string> = {
  not_set: "Not set", not_found: "Not in Home Assistant", unavailable: "Unavailable", not_a_number: "Not a number", unit: "Unit not supported",
};
