// Display helpers. The API always uses canonical units (°C, %, W, V, km/h); screens convert.
import type { CCSettings } from "./types";

export type Units = CCSettings["units"];

export const cToF = (c: number) => (c * 9) / 5 + 32;
export const fToC = (f: number) => ((f - 32) * 5) / 9;

export function temp(c: number | null | undefined, units: Units, digits = 0): string {
  if (c === null || c === undefined) return "—";
  return units === "imperial" ? `${cToF(c).toFixed(digits)}°F` : `${c.toFixed(digits)}°C`;
}

/** A temperature without its unit ("61°"), for tight spots such as forecast days. */
export function deg(c: number | null | undefined, units: Units): string {
  if (c === null || c === undefined) return "—";
  return `${Math.round(units === "imperial" ? cToF(c) : c)}°`;
}

export function speed(kph: number | null | undefined, units: Units): string {
  if (kph === null || kph === undefined) return "—";
  return units === "imperial" ? `${Math.round(kph / 1.609)} mph` : `${Math.round(kph)} km/h`;
}

export function watts(w: number | null | undefined): string {
  if (w === null || w === undefined) return "—";
  return Math.abs(w) >= 1000 ? `${(w / 1000).toFixed(1)} kW` : `${Math.round(w)} W`;
}

/** Temperature thresholds are stored in °C; admins type them in their display unit. */
export const tempIn = (v: number, units: Units) => (units === "imperial" ? cToF(v) : v);
export const tempOut = (v: number, units: Units) => (units === "imperial" ? fToC(v) : v);

export function ago(iso: string | null | undefined, now = Date.now()): string {
  if (!iso) return "never";
  const s = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000));
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  return `${Math.floor(s / 86400)} d ago`;
}

export function countdown(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—";
  if (seconds <= 0) return "now";
  const d = Math.floor(seconds / 86400);
  const h = Math.floor((seconds % 86400) / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  if (d > 0) return `${d}d ${h}h`;
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m`;
}

/** Time in a specific IANA zone, e.g. the campground's check-out time. */
export function timeIn(iso: string, tz: string): string {
  return new Date(iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit", timeZone: tz, timeZoneName: "short" });
}

export function dateShort(isoDate: string): string {
  const [y, m, d] = isoDate.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" });
}

/** True when the hour is inside a dim window that may wrap past midnight (22 → 7). */
export function inWindow(hour: number, start: number, end: number): boolean {
  if (start === end) return false;
  return start < end ? hour >= start && hour < end : hour >= start || hour < end;
}

export function elevation(m: number | null | undefined, units: Units): string {
  if (m === null || m === undefined) return "—";
  return units === "imperial" ? `${Math.round(m * 3.28084).toLocaleString()} ft` : `${Math.round(m).toLocaleString()} m`;
}

/** A local wall-clock time as sent by Open-Meteo ("2026-12-09T07:16") -> "7:16 AM", no zone conversion. */
export function wallClock(local: string | null | undefined): string {
  const m = local?.match(/T(\d{2}):(\d{2})/);
  if (!m) return "—";
  return new Date(2000, 0, 1, Number(m[1]), Number(m[2])).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

/** The current time in an IANA zone, e.g. "3:45 PM CST"; empty when the zone is unknown. */
export function clockIn(tz: string | null | undefined, now = new Date()): string {
  if (!tz) return "";
  try {
    return now.toLocaleTimeString([], { hour: "numeric", minute: "2-digit", timeZone: tz, timeZoneName: "short" });
  } catch {
    return "";
  }
}

/** 0-360 degrees -> compass point. */
export function compass(deg: number | null | undefined): string {
  if (deg === null || deg === undefined) return "";
  return ["N", "NE", "E", "SE", "S", "SW", "W", "NW"][Math.round(((deg % 360) + 360) % 360 / 45) % 8];
}

/** Distance from km: miles in imperial, km in metric. */
export function distance(km: number | null | undefined, units: Units): string {
  if (km === null || km === undefined) return "—";
  const v = Math.round((units === "imperial" ? km * 0.621371 : km) * 10) / 10;
  return `${v >= 100 ? Math.round(v).toLocaleString() : v.toFixed(1)} ${units === "imperial" ? "mi" : "km"}`;
}

/** A length of time from hours: "45 min", "5 h", "3 days". */
export function duration(hours: number | null | undefined): string {
  if (hours === null || hours === undefined) return "—";
  if (hours < 1) return `${Math.max(1, Math.round(hours * 60))} min`;
  if (hours < 48) return `${Math.round(hours)} h`;
  return `${Math.round(hours / 24)} days`;
}
