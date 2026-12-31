import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post, put } from "../../core/api";
import type { Accuracy, Awning, AwningsNow, AwningWeather, Calibrations, Combined, ConfirmBody, Consistency, Cycle, Direction, Figures, HistoryItem, Key, Place, Profile, Quality, Readiness, Speed, WizardAction, LoadRun, Loads, LoadSummary } from "./types";

/** How far this device's clock is behind the server's. Movements are timed by the server. */
let skew = 0;
const read = async () => {
  const d = await api<AwningsNow>("/api/awnings/current");
  return note(d);
};
const note = (d: AwningsNow) => { skew = Date.parse(d.at) - Date.now(); return d; };
export const serverNow = () => Date.now() + skew;

const busy = (d?: AwningsNow) => !!d?.awnings.some((a) => a.status === "moving" || a.wizard);

// Under ["awnings"] so the live sync refreshes them when a motor starts or stops. Asking again is only the safety net.
export const useAwnings = (enabled = true) =>
  useQuery<AwningsNow>({ queryKey: ["awnings", "current"], queryFn: read, refetchInterval: (q) => (busy(q.state.data) ? 2000 : 15_000), enabled });

export const useAwningHistory = (awning: Key | null, limit: number) =>
  useQuery<{ items: HistoryItem[]; more: boolean }>({
    queryKey: ["awnings", "history", awning, limit], queryFn: () => api(`/api/awnings/history?limit=${limit}${awning ? `&awning=${awning}` : ""}`),
    placeholderData: (prev) => prev,
  });

export const useReadiness = (enabled: boolean) =>
  useQuery<Readiness>({ queryKey: ["awnings", "readiness"], queryFn: () => api("/api/awnings/readiness"), refetchInterval: 30_000, enabled });

function useAct<T>(fn: (v: T) => Promise<AwningsNow>) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: (d) => {
      qc.setQueryData(["awnings", "current"], note(d));
      qc.invalidateQueries({ queryKey: ["awnings", "history"] });
      qc.invalidateQueries({ queryKey: ["awnings", "calibrations"] });
      qc.invalidateQueries({ queryKey: ["awnings", "accuracy"] });
      qc.invalidateQueries({ queryKey: ["awnings", "readiness"] });
    },
  });
}
export const useConfirm = (key: Key) => useAct((body: ConfirmBody) => post<AwningsNow>(`/api/awnings/${key}/confirm`, body));
export const useWizard = (key: Key) =>
  useAct((v: { action: WizardAction; replace?: boolean }) => post<AwningsNow>(`/api/awnings/${key}/calibration`, v));
export const useTimes = (key: Key) => useAct((body: { extend_seconds?: number; retract_seconds?: number }) => put<AwningsNow>(`/api/awnings/${key}/times`, body));
export const useApply = (key: Key) => useAct((body: { extend_seconds?: number; retract_seconds?: number }) => post<AwningsNow>(`/api/awnings/${key}/calibrations/apply`, body));
export const useCalibrations = (key: Key | null) =>
  useQuery<Calibrations>({ queryKey: ["awnings", "calibrations", key], queryFn: () => api(`/api/awnings/${key}/calibrations`), enabled: key !== null });
export const useAccuracy = (key: Key | null) =>
  useQuery<Accuracy>({ queryKey: ["awnings", "accuracy", key], queryFn: () => api(`/api/awnings/${key}/accuracy`), enabled: key !== null });
export const useLoads = (key: Key | null) =>
  useQuery<Loads>({ queryKey: ["awnings", "loads", key], queryFn: () => api(`/api/awnings/${key}/loads`), enabled: key !== null });
export const amps = (v: number | null) => (v === null ? "—" : `${v.toFixed(1)} A`);
/** What one run's load says, and no more than that. */
export function loadText(r: LoadRun): string {
  if (r.faults.length) return `Reported code ${r.faults.map((x) => `0x${x.toString(16).toUpperCase().padStart(4, "0")}`).join(", ")}`;
  const end = r.rise === null ? "End not known" : r.rise ? "Load rose at the end" : "No rise at the end";
  return r.went_on_after_s === null ? end : `${end}, went on after ${r.went_on_after_s.toFixed(1)} s`;
}
/** Whether the usual load has changed. Needs three runs on each side. */
export function trendText(s: LoadSummary): string {
  if (s.usual === null) return "Not known yet";
  if (s.change === null || s.before === null) return `${amps(s.usual)}. More runs are needed for a comparison`;
  const pct = Math.round(s.change * 100);
  return `${amps(s.usual)}, ${pct === 0 ? "the same as" : `${Math.abs(pct)}% ${pct > 0 ? "more" : "less"} than`} before (${amps(s.before)})`;
}
export function useChoice(key: Key) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { ids: string[]; choice: Cycle["choice"] }) => put<Calibrations>(`/api/awnings/${key}/calibrations/choice`, body),
    onSuccess: (d) => { qc.setQueryData(["awnings", "calibrations", key], d); qc.invalidateQueries({ queryKey: ["awnings", "current"] }); },
  });
}
export const savePlaces = (places: Partial<Record<Key, Place>>) => put<AwningsNow>("/api/awnings/places", places);

/** Where the awning is at this moment: while it moves, between the server's readings. Null when that is not known. */
export function livePosition(a: Awning, now = serverNow()): number | null {
  if (a.status !== "moving" || a.start_position === null || !a.full_seconds || !a.moving_since) return a.position;
  const part = (Math.max(0, now - Date.parse(a.moving_since)) / 1000 / a.full_seconds) * 100;
  return Math.min(100, Math.max(0, a.motor === "opening" ? a.start_position + part : a.start_position - part));
}

/** The motor still runs although the estimate has reached the end. The estimate is wrong then, or the switch is held at the end. */
export function pastEnd(a: Awning, now?: number): boolean {
  const p = livePosition(a, now);
  return a.status === "moving" && p !== null && (a.motor === "closing" ? p <= 0.5 : p >= 99.5);
}
/** Where to draw it: never as retracted while it is still retracting. */
export const drawnAt = (a: Awning, now?: number) => (pastEnd(a, now) && a.motor === "closing" ? 6 : livePosition(a, now));

export const certain = (a: Awning) => a.confidence === "visual";
/** "≈ 70%". An estimate is always marked as one, and a position nobody knows is never a number. */
export function percent(a: Awning, now?: number): string {
  const p = livePosition(a, now);
  return p === null || pastEnd(a, now) ? "?" : `${certain(a) && a.status !== "moving" ? "" : "≈ "}${Math.round(p)}%`;
}

/** "May be off by about 5 points". Nothing for a position somebody has seen or nobody knows. */
export function errorText(a: Awning): string | null {
  if (a.status === "moving" || a.confidence !== "estimated" || a.error === null) return null;
  const off = `May be off by about ${Math.max(1, Math.round(a.error))} points either way.`;
  if (a.doubtful) return `${off} The motor has been slower than its calibration, so the awning may not be all the way in. Please look at it.`;
  return a.may_be_in ? `${off} It may already be fully retracted, but only a look can tell.` : off;
}
export const signed = (v: number) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(1)}`;

export function figuresText(f: Figures): string {
  if (!f.count) return "No comparison yet";
  if (f.count === 1) return `Off by ${signed(f.bias!)} points, seen once`;
  const lean = Math.abs(f.bias!) < 1 ? "" : f.bias! > 0 ? ", mostly further in" : ", mostly further out";
  return `Usually off by ${f.typical!.toFixed(1)} points, at most ${f.worst!.toFixed(1)}${lean}`;
}
/** What the looks on the way say about an even speed. */
export function travelText(t: Accuracy["travel"]["extend"]): string {
  if (t.result === "too_few") return `Not known yet: ${t.points} of ${t.needed} looks on the way, spread over the travel`;
  if (t.result === "even") return `No sign of uneven speed in ${t.points} looks`;
  return `Looks uneven: halfway through the time it is about ${Math.abs(t.bulge!).toFixed(0)} points ${t.bulge! > 0 ? "further" : "less far"} than estimated`;
}

export function headline(a: Awning, now?: number): string {
  if (pastEnd(a, now)) return a.motor === "closing" ? "Still retracting" : "Still extending";
  if (a.status === "moving") return a.motor === "closing" ? "Retracting now" : "Extending now";
  if (a.status === "confirmed_retracted") return "Confirmed retracted";
  if (a.status === "estimated_retracted") return a.doubtful ? "May not be fully retracted" : "Probably retracted";
  if (a.status === "unknown") return a.confidence === "uncertain" ? "Position not certain" : "Position unknown";
  if (a.status === "extended") return certain(a) ? "Extended" : "Probably extended";
  return "Partially extended";
}
/** For small places: "Retracted", "≈ 70% out". */
export function brief(a: Awning, now?: number): string {
  if (a.status === "confirmed_retracted") return "Retracted";
  if (a.status === "estimated_retracted") return a.doubtful ? "Please check" : "Probably in";
  if (a.status === "unknown") return "Unknown";
  if (pastEnd(a, now)) return headline(a, now);
  if (a.status === "moving") { const p = percent(a, now); return `${a.motor === "closing" ? "Retracting" : "Extending"}${p === "?" ? "" : ` ${p}`}`; }
  return `${percent(a, now)} out`;
}

export const CONFIDENCE: Record<Awning["confidence"], { label: string; tone: string }> = {
  visual: { label: "Visually confirmed", tone: "good" }, estimated: { label: "Estimated", tone: "est" },
  uncertain: { label: "Uncertain", tone: "warn" }, unknown: { label: "Unknown", tone: "off" },
};
/** Past the end the estimate says nothing any more. */
export const confidenceOf = (a: Awning, now?: number) => CONFIDENCE[pastEnd(a, now) ? "uncertain" : a.confidence];
export const MOTOR: Record<string, string> = {
  opening: "Extending", closing: "Retracting", stopped: "Stopped", unavailable: "Unavailable", unverified: "Code not known", unknown: "Not seen yet",
};
export const CONNECTION: Record<Awning["connection"], string> = {
  connected: "Connected", unavailable: "Motor status missing", ha_down: "Home Assistant not reachable", not_found: "Not in Home Assistant", not_set: "Not set up",
};
/** How far to trust a travel time. Not to be mixed up with how sure the position is (CONFIDENCE). */
export const QUALITY: Record<Quality, { label: string; tone: string }> = {
  none: { label: "None", tone: "off" }, low: { label: "Low", tone: "warn" }, medium: { label: "Medium", tone: "est" }, high: { label: "High", tone: "good" },
  inconsistent: { label: "Low, times differ too much", tone: "warn" }, manual: { label: "Entered by hand", tone: "off" },
};
/** How alike the measurements are. */
export function consistencyText(p: { consistency: Consistency; samples: number; spread_pct: number }): string {
  if (p.consistency === "unknown") return p.samples ? "Needs two measurements" : "Not measured";
  return `${{ good: "Good", fair: "Fair", poor: "Poor" }[p.consistency]}, varies by ${p.spread_pct}%`;
}
const many = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;
/** "Median of 3 measurements from 2 sessions". */
export function basisText(p: Pick<Combined, "samples"> & { quality: Quality; method?: Profile["method"]; sessions?: number | null }): string {
  if (p.quality === "manual") return "Entered by hand";
  if (!p.samples) return "No measurement is being used";
  const from = p.sessions && p.sessions > 1 ? ` from ${p.sessions} sessions` : "";
  return p.samples === 1 ? "One measurement" : `${p.method === "average" ? "Average" : "Median"} of ${many(p.samples, "measurement")}${from}`;
}
/** Why a measurement is suspicious, or does not count. */
export function cycleNote(c: Cycle): { text: string; review: boolean } | null {
  const pct = c.diff_pct === null ? "" : ` (${c.diff_pct > 0 ? "+" : ""}${c.diff_pct}%)`;
  const odd = c.flags.includes("outlier") ? `far from the others${pct}` : c.flags.includes("disagree") ? "the two measurements disagree" : null;
  if (c.choice === "exclude") return { text: "Left out by hand", review: false };
  if (c.flags.includes("superseded") && !c.used) return { text: "Kept, but a newer calibration took its place", review: false };
  if (c.flags.includes("after_rest") && !c.used) return { text: `First run after a rest, kept apart from the repeated ones${pct}`, review: false };
  const parts = [odd && `${c.choice === "auto" ? "Please review: " : ""}${odd}`, !c.continuous && !c.used && "not counted, an uninterrupted one is better", c.choice === "use" && "counted by hand"].filter(Boolean).join(", ");
  return parts ? { text: parts[0].toUpperCase() + parts.slice(1), review: !!odd && c.choice === "auto" } : null;
}
/** How long the motor had rested before a run, in its own direction. */
export function restText(c: Pick<Cycle, "first" | "rest_minutes">): string | null {
  const m = c.rest_minutes;
  if (m === null) return null;
  const t = m < 1 ? "under 1 min" : m < 90 ? `${Math.round(m)} min` : m < 2880 ? `${Math.round(m / 60)} h` : `${Math.round(m / 1440)} days`;
  return c.first ? `First run after ${t} of rest` : `${t} after the last one`;
}
/** Sessions, newest first, numbered from the oldest. */
export function sessionsOf(cycles: Cycle[]): { id: string; n: number; at: string; by: string | null; cycles: Cycle[] }[] {
  const by = new Map<string, Cycle[]>();
  for (const c of cycles) by.set(c.session, [...(by.get(c.session) ?? []), c]);
  const list = [...by].map(([id, x]) => ({ id, at: x.map((c) => c.at).sort()[0], by: x[0].by, cycles: x })).sort((a, b) => Date.parse(a.at) - Date.parse(b.at));
  return list.map((s, i) => ({ ...s, n: i + 1 })).reverse();
}
/** The axis for one direction's measurements: from, to, and where a time is on it in percent. */
export function scaleOf(times: number[]): { from: number; to: number; at: (s: number) => number } {
  const lo = Math.min(...times), hi = Math.max(...times), pad = Math.max(0.5, (hi - lo) * 0.12);
  const from = Math.floor(lo - pad), to = Math.ceil(hi + pad);
  return { from, to, at: (s) => ((s - from) / (to - from)) * 100 };
}
export const DIRECTION: Record<Direction, string> = { extend: "Extension", retract: "Retraction" };

export const secs = (s: number | null | undefined, digits = 1) => (s == null ? "—" : `${s.toFixed(digits)} s`);
/** "0:07.4" on the calibration's stopwatch. */
export function stopwatch(s: number): string {
  const t = Math.max(0, Math.floor(s * 10)), m = Math.floor(t / 600);
  return `${m}:${String(Math.floor((t % 600) / 10)).padStart(2, "0")}.${t % 10}`;
}
export function when(iso: string | null | undefined, tz: string, now = serverNow()): string {
  if (!iso) return "—";
  const f = (d: number | string, o: Intl.DateTimeFormatOptions) => { try { return new Date(d).toLocaleString("en-US", { ...o, timeZone: tz }); } catch { return new Date(d).toLocaleString("en-US", o); } };
  const day = (d: number | string) => f(d, { year: "numeric", month: "numeric", day: "numeric" });
  const time = f(iso, { hour: "numeric", minute: "2-digit" });
  if (day(iso) === day(now)) return `Today at ${time}`;
  if (day(iso) === day(now - 86_400_000)) return `Yesterday at ${time}`;
  return `${f(iso, { month: "short", day: "numeric" })} at ${time}`;
}

/** What keeps the wind warnings from working fully. Never quietly nothing. */
export function weatherProblem(w: AwningWeather): string | null {
  switch (w.problem) {
    case "off": return "Wind warnings are turned off in the settings.";
    case "none": return "Weather protection is degraded: there is no weather information. Watch the weather yourself.";
    case "old": return "Weather protection is degraded: the weather information is out of date. Watch the weather yourself.";
    case "simulated": return "The weather shown is simulated, so nothing here is a real warning.";
    case "no_forecast": return "Weather protection is degraded: there is no forecast, only current readings.";
    case "no_alerts": return "Official weather alerts are not available right now. Wind readings and the forecast still are.";
    default: return null;
  }
}

export const slowness = (pct: number) => `${Math.abs(pct).toFixed(1)}% ${pct > 0 ? "longer" : "shorter"}`;
/** What the latest full runs say about the travel times in use. */
export function speedText(s: Speed): string | null {
  if (s.change_pct !== null) return `The last ${s.count} full runs took about ${slowness(s.change_pct)} than the calibrated times.`;
  return s.widened_pct === null ? null : `A recent full run differed by ${s.widened_pct}% from the calibrated time.`;
}

export function eventText(e: HistoryItem): string {
  const p = (v: number | null | undefined) => (v == null ? "?" : `${Math.round(v)}%`);
  switch (e.type) {
    case "movement": return `${e.direction === "extend" ? "Extended" : "Retracted"}${e.seconds == null ? ", time not known" : ` for ${e.seconds.toFixed(1)} s`}, ${p(e.from)} to ${p(e.to)}`;
    case "confirmed": return `${e.as === "retracted" ? "Confirmed fully retracted" : e.as === "extended" ? "Confirmed fully extended" : `Position set to ${p(e.position)}`}${e.estimate == null ? "" : `, the estimate was ${p(e.estimate)}`}`;
    case "marked_unknown": return "Position marked as unknown";
    case "calibrated": return `Travel times saved${e.extend ? `, extend ${secs(e.extend.seconds)}` : ""}${e.retract ? `, retract ${secs(e.retract.seconds)}` : ""}${e.replaced ? ". Earlier measurements no longer count" : ""}`;
    case "confidence": return e.text || "The position is less certain now.";
    case "interrupted": return "Motor status lost";
    case "resumed": return `Motor status back${e.seconds ? ` after ${e.seconds < 90 ? `${Math.round(e.seconds)} s` : `${Math.round(e.seconds / 60)} min`}` : ""}`;
    case "weather_warning": return e.text || e.title || "Weather warning";
    case "weather_over": return "Weather warning over";
    default: return e.type.replaceAll("_", " ");
  }
}

// ---- floor plan ------------------------------------------------------------------------------------------------------------
/** How much of the fabric to draw, 0 to 1. A position nobody knows is drawn as an empty outline of the whole reach. */
export function drawn(a: Awning, now?: number): { part: number; outline: boolean } {
  const p = drawnAt(a, now);
  return p === null ? { part: 1, outline: true } : { part: p / 100, outline: false };
}
/** Free space above and below the plan's picture for the fabric, in % of the picture's height. None while both are in. */
export function apron(list: Awning[]): { top: number; bottom: number } {
  let top = 0, bottom = 0;
  for (const a of list) {
    if (a.status === "confirmed_retracted" || a.status === "estimated_retracted") continue;
    const { y, reach, side } = a.place;
    if (side === "down") bottom = Math.max(bottom, y + reach - 100); else top = Math.max(top, reach - y);
  }
  return { top: top ? top + 3 : 0, bottom: bottom ? bottom + 3 : 0 };
}
