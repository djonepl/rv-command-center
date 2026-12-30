import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post, put } from "../../core/api";
import type { Awning, AwningsNow, AwningWeather, ConfirmBody, HistoryItem, Key, Place, Profile, Readiness, WizardAction } from "./types";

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
      qc.invalidateQueries({ queryKey: ["awnings", "readiness"] });
    },
  });
}
export const useConfirm = (key: Key) => useAct((body: ConfirmBody) => post<AwningsNow>(`/api/awnings/${key}/confirm`, body));
export const useWizard = (key: Key) => useAct((action: WizardAction) => post<AwningsNow>(`/api/awnings/${key}/calibration`, { action }));
export const useTimes = (key: Key) => useAct((body: { extend_seconds?: number; retract_seconds?: number }) => put<AwningsNow>(`/api/awnings/${key}/times`, body));
export const savePlaces = (places: Partial<Record<Key, Place>>) => put<AwningsNow>("/api/awnings/places", places);

/** Where the awning is at this moment: while it moves, between the server's readings. Null when that is not known. */
export function livePosition(a: Awning, now = serverNow()): number | null {
  if (a.status !== "moving" || a.start_position === null || !a.full_seconds || !a.moving_since) return a.position;
  const part = (Math.max(0, now - Date.parse(a.moving_since)) / 1000 / a.full_seconds) * 100;
  return Math.min(100, Math.max(0, a.motor === "opening" ? a.start_position + part : a.start_position - part));
}

export const certain = (a: Awning) => a.confidence === "visual";
/** "≈ 70%". An estimate is always marked as one, and a position nobody knows is never a number. */
export function percent(a: Awning, now?: number): string {
  const p = livePosition(a, now);
  return p === null ? "?" : `${certain(a) && a.status !== "moving" ? "" : "≈ "}${Math.round(p)}%`;
}

export function headline(a: Awning): string {
  if (a.status === "moving") return a.motor === "closing" ? "Retracting now" : "Extending now";
  if (a.status === "confirmed_retracted") return "Confirmed retracted";
  if (a.status === "estimated_retracted") return "Probably retracted";
  if (a.status === "unknown") return a.confidence === "uncertain" ? "Position not certain" : "Position unknown";
  if (a.status === "extended") return certain(a) ? "Extended" : "Probably extended";
  return "Partially extended";
}
/** For small places: "Retracted", "≈ 70% out". */
export function brief(a: Awning, now?: number): string {
  if (a.status === "confirmed_retracted") return "Retracted";
  if (a.status === "estimated_retracted") return "Probably in";
  if (a.status === "unknown") return "Unknown";
  if (a.status === "moving") { const p = percent(a, now); return `${a.motor === "closing" ? "Retracting" : "Extending"}${p === "?" ? "" : ` ${p}`}`; }
  return `${percent(a, now)} out`;
}

export const CONFIDENCE: Record<Awning["confidence"], { label: string; tone: string }> = {
  visual: { label: "Visually confirmed", tone: "good" }, estimated: { label: "Estimated", tone: "est" },
  uncertain: { label: "Uncertain", tone: "warn" }, unknown: { label: "Unknown", tone: "off" },
};
export const MOTOR: Record<string, string> = {
  opening: "Extending", closing: "Retracting", stopped: "Stopped", unavailable: "Unavailable", unverified: "Code not known", unknown: "Not seen yet",
};
export const CONNECTION: Record<Awning["connection"], string> = {
  connected: "Connected", unavailable: "Motor status missing", ha_down: "Home Assistant not reachable", not_found: "Not in Home Assistant", not_set: "Not set up",
};
export const QUALITY: Record<Profile["quality"], string> = {
  low: "one cycle only", medium: "fair", high: "consistent", inconsistent: "cycles differ too much", manual: "entered by hand",
};

export const secs = (s: number | null | undefined) => (s == null ? "—" : `${s.toFixed(1)} s`);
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

export function eventText(e: HistoryItem): string {
  const p = (v: number | null | undefined) => (v == null ? "?" : `${Math.round(v)}%`);
  switch (e.type) {
    case "movement": return `${e.direction === "extend" ? "Extended" : "Retracted"}${e.seconds == null ? ", time not known" : ` for ${e.seconds.toFixed(1)} s`}, ${p(e.from)} to ${p(e.to)}`;
    case "confirmed": return `${e.as === "retracted" ? "Confirmed fully retracted" : e.as === "extended" ? "Confirmed fully extended" : `Position set to ${p(e.position)}`}`;
    case "marked_unknown": return "Position marked as unknown";
    case "calibrated": return `Travel times saved${e.extend ? `, extend ${secs(e.extend.seconds)}` : ""}${e.retract ? `, retract ${secs(e.retract.seconds)}` : ""}`;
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
  const p = livePosition(a, now);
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
