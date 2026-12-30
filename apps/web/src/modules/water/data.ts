import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, patch, post } from "../../core/api";
import type { ActiveFill, Basis, Confidence, FillPhase, PlaceWater, WaterAnalytics, Display, Fill, StayWater as StayWaterStats, Unit, WaterDiagnostics, WaterHistory, WaterNow, WaterPoint, WaterSession, WaterStatus } from "./types";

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

/** Reads the entities from Home Assistant again. */
export function useRefreshWater() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => post<WaterNow>("/api/water/refresh"),
    onSuccess: (now) => { qc.setQueryData(["water", "current"], now); qc.invalidateQueries({ queryKey: ["water-history"] }); },
  });
}

export function useEditSession() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: string; category?: string | null; note?: string }) => patch<WaterSession>(`/api/water/sessions/${id}`, body),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["water"] }); qc.invalidateQueries({ queryKey: ["water-history"] }); },
  });
}

/** Start, stop or cancel a freshwater fill, or answer a suggested one. */
export function useFillAction() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ path, body }: { path: string; body?: unknown }) => post<WaterNow>(`/api/water/${path}`, body),
    onSuccess: (now) => { qc.setQueryData(["water", "current"], now); qc.invalidateQueries({ queryKey: ["water-history"] }); },
  });
}

export const useFills = () => useQuery<{ fills: Fill[] }>({ queryKey: ["water-history", "fills"], queryFn: () => api("/api/water/fills"), refetchInterval: 60_000 });

export const useStayWater = (enabled: boolean) =>
  useQuery<{ stays: Record<string, StayWaterStats>; display: Display }>({ queryKey: ["water-history", "stays"], queryFn: () => api("/api/water/stays"), refetchInterval: 60_000, enabled });

export const useWaterAnalytics = (days: number, withFills: boolean) =>
  useQuery<WaterAnalytics>({
    queryKey: ["water-history", "analytics", days, withFills], queryFn: () => api(`/api/water/analytics?days=${days}&with_fills=${withFills}`),
    refetchInterval: 300_000, placeholderData: (prev) => prev,
  });

export const useWaterPlaces = () => useQuery<{ places: PlaceWater[] }>({ queryKey: ["water-history", "places"], queryFn: () => api("/api/water/places"), refetchInterval: 60_000 });

/** Another target or starting level for the running fill. */
export function usePlanFill() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: PlanBody) => patch<WaterNow>("/api/water/fill", body),
    onSuccess: (now) => { qc.setQueryData(["water", "current"], now); },
  });
}

export const PRESETS = [25, 50, 75, 90, 95, 100];
export interface Plan { mode: "pct" | "gal"; pct: string; gallons: string; start: string }
export interface PlanBody { target_pct?: number; target_gallons?: number; start_pct?: number | null }
const within = (s: string, lo: number, hi: number) => (s.trim() !== "" && Number(s) >= lo && Number(s) <= hi ? Number(s) : null);

/** What to send, or null while something is missing or out of range. */
export function planBody(p: Plan): PlanBody | null {
  const goal = p.mode === "gal" ? within(p.gallons, 0.5, 1000) : within(p.pct, 1, 100), start = within(p.start, 0, 100);
  if (goal === null || (p.start.trim() !== "" && start === null)) return null;
  return { ...(p.mode === "gal" ? { target_gallons: goal } : { target_pct: goal }), ...(start !== null ? { start_pct: start } : {}) };
}
export function neededGallons(p: Plan, sensor: number | null, capacity: number | null): number | null {
  const b = planBody(p);
  if (!b) return null;
  if (b.target_gallons) return b.target_gallons;
  const from = b.start_pct ?? sensor;
  return from === null || capacity === null ? null : (Math.max(0, b.target_pct! - from) / 100) * capacity;
}
export const PHASE: Record<FillPhase, { label: string; text: string }> = {
  waiting: { label: "Waiting for water", text: "" },
  running: { label: "Water is running", text: "" },
  stopped: { label: "Water stopped before the target", text: "Open it again to go on, or finish the fill." },
  reached: { label: "Target reached, water is off", text: "You can finish the fill." },
  over: { label: "Target reached, water is still running", text: "Close the water now. RVCC cannot stop it." },
  no_contact: { label: "No contact with the meter", text: "RVCC cannot see the water. Go to the tank, and close the water unless you can watch it." },
};
export const CONFIDENCE: Record<Confidence, { label: string; tone: "ok" | "warn" | "off" }> = {
  high: { label: "Good estimate", tone: "ok" }, medium: { label: "Fair estimate", tone: "warn" }, low: { label: "Rough estimate", tone: "warn" },
};
export const fillGoal = (x: ActiveFill, f: Fmt) => (x.target_gallons ? f.vol(x.target_gallons) : `${Math.round(x.target_pct ?? 100)}%${x.capacity_gal ? ` of ${f.total(x.capacity_gal)}` : ""}`);

const LITERS = 3.785411784;
export const DISPLAY: Display = { unit: "gal", decimals: 2, flow_decimals: 2 };

/** Writes gallons and gal/min the way the settings ask. A missing value is a dash, never 0. */
export function fmt(d: Display = DISPLAY) {
  const k = d.unit === "L" ? LITERS : 1;
  const volUnit = d.unit, flowUnit = d.unit === "L" ? "L/min" : "GPM";
  const num = (v: number | null | undefined, digits: number, unit: string) =>
    v == null || !Number.isFinite(v) ? "—" : (v * k).toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits }) + (unit && ` ${unit}`);
  return {
    k, volUnit, flowUnit, volName: d.unit === "L" ? "Liters" : "Gallons",
    vol: (v: number | null | undefined, unit = true) => num(v, d.decimals, unit ? volUnit : ""),
    /** Long periods: one decimal is enough. */
    total: (v: number | null | undefined, unit = true) => num(v, Math.min(1, d.decimals), unit ? volUnit : ""),
    flow: (v: number | null | undefined, unit = true) => num(v, d.flow_decimals, unit ? flowUnit : ""),
  };
}
export type Fmt = ReturnType<typeof fmt>;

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

/** "Includes 2.10 gal estimated", for a total with water the counter has not confirmed yet. */
export const estimatedNote = (f: Fmt, v: number | null | undefined) => (v && v >= 0.005 ? `Includes ${f.vol(v)} estimated` : null);

export const BASIS: Record<Basis, { mark: string; label: string; text: string }> = {
  counter: { mark: "", label: "Confirmed", text: "Confirmed by the meter's cumulative counter." },
  meter: { mark: "≈ ", label: "Estimated", text: "From the meter's own session reading. The counter has not confirmed it for this session alone." },
  estimate: { mark: "≈ ", label: "Estimated", text: "Worked out from the flow readings. The counter has not confirmed it for this session alone." },
};
export const AVERAGE: Record<NonNullable<WaterSession["avg_note"]>, string> = {
  running: "Shown when the water stops.",
  no_gallons: "No average: the meter reported no volume for this session.",
  too_short: "No average: the flow was seen in one reading only, so the running time is not known.",
  time_unsure: "No average: more water passed than the flow seen explains, so part of the running time was missed.",
  approximate: "Approximate: readings come every few seconds, so the running time of a short session is not exact.",
};
/** "about 53%", or "between 10% and 34%" while the sensor has not stepped yet. */
export function fillLevel(x: ActiveFill): string {
  if (x.low_pct === null || x.high_pct === null) return "Level unknown";
  const [a, b] = [Math.round(x.low_pct), Math.round(x.high_pct)];
  return x.precise || a === b ? `about ${a}%` : `between ${a}% and ${b}%`;
}
export function fillLeft(x: ActiveFill, f: Fmt): string {
  if (x.target_reached) return f.vol(0);
  if (x.remaining_gal === null) return "—";
  return `${x.target_gallons ? "" : "≈ "}${f.vol(x.remaining_gal)}`;
}

export const CATEGORIES: [string, string][] = [
  ["general", "General usage"], ["shower", "Shower"], ["kitchen", "Kitchen"], ["laundry", "Laundry"], ["dishwasher", "Dishwasher"],
  ["ro", "Reverse osmosis"], ["fresh_fill", "Freshwater tank filling"], ["maintenance", "Maintenance"], ["other", "Other"],
];
export const categoryName = (id: string) => CATEGORIES.find((c) => c[0] === id)?.[1] ?? id;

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

export const clockTime = (iso: string, tz: string) => zoned(iso, tz, { hour: "numeric", minute: "2-digit" });
export const when = (iso: string, tz: string) => zoned(iso, tz, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });

/** A round axis maximum at or above v. */
export function niceMax(v: number): number {
  if (!(v > 0)) return 1;
  const p = 10 ** Math.floor(Math.log10(v)), n = v / p;
  return ([1, 1.5, 2, 3, 4, 5, 6, 8, 10].find((x) => n <= x + 1e-9) ?? 10) * p;
}

/** "18% more", "about the same". Nothing when there is nothing to compare with. */
export function change(now: number, before: number | null): string | null {
  if (before === null || before < 0.05) return null;
  const pct = Math.round((now / before - 1) * 100);
  return Math.abs(pct) < 3 ? "about the same" : pct > 300 ? `${(now / before).toFixed(1)} times as much` : `${Math.abs(pct)}% ${pct > 0 ? "more" : "less"}`;
}
export const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
export const clockHour = (h: number) => `${h % 12 || 12} ${h < 12 ? "AM" : "PM"}`;

export const EVENT: Record<string, string> = {
  started: "Tracking began", reset: "The meter's counter restarted", restored: "The counter's old value came back",
  jump_ignored: "Impossible jump, not counted", meter_changed: "Another counter was chosen",
};
export const PROBLEM: Record<string, string> = {
  not_set: "Not set", not_found: "Not in Home Assistant", unavailable: "Unavailable", not_a_number: "Not a number", unit: "Unit not supported",
};

/** Can messages about a fill reach anybody? Nothing is shown while the Notifications module is off. */
export const useMessageStatus = (enabled: boolean) => useQuery<{ active: boolean; problem: string | null; last_success: { at: string | null } | null }>({
  queryKey: ["notifications", "status"], queryFn: () => api("/api/notifications/status"), enabled, retry: false, refetchInterval: 60_000,
});
