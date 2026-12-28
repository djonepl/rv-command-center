import { useQuery } from "@tanstack/react-query";
import { api } from "../../core/api";
import type { Diagnostics, Level, PropaneHistory, PropaneNow, Range, RefillLog, SpareStateValue } from "./types";

// Under ["propane"] so the live sync refreshes them when Home Assistant data arrives.
const tz = () => Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";

export const usePropane = (enabled = true) =>
  useQuery<PropaneNow>({
    queryKey: ["propane", "current"], queryFn: () => api(`/api/propane/current?tz=${encodeURIComponent(tz())}`),
    refetchInterval: 60_000, enabled,
  });

export const usePropaneHistory = (range: Range) =>
  useQuery<PropaneHistory>({
    queryKey: ["propane", "history", range], queryFn: () => api(`/api/propane/history?range=${range}&tz=${encodeURIComponent(tz())}`),
    refetchInterval: 300_000,
  });

export const usePropaneDiagnostics = () =>
  useQuery<Diagnostics>({ queryKey: ["propane", "diagnostics"], queryFn: () => api("/api/propane/diagnostics") });

export const useRefills = () =>
  useQuery<RefillLog>({ queryKey: ["propane", "refills"], queryFn: () => api(`/api/propane/refills?tz=${encodeURIComponent(tz())}`) });

// ---- spare tanks (no sensor) and refill prices ----
export const SPARE_LABEL = (s: SpareStateValue | null) => (s === "full" ? "Full" : s === "partial" ? "Partly used" : s === "empty" ? "Empty" : "Not set");
/** How full the drawing looks. Only a picture: a spare's real level is not known. */
export const SPARE_PERCENT: Record<SpareStateValue, number> = { full: 100, partial: 50, empty: 0 };
export const SPARE_LEVEL = (s: SpareStateValue | null): Level => (s === null ? "offline" : s === "empty" ? "warning" : "normal");

export const money = (v: number | null | undefined) =>
  (v == null ? "—" : `$${v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`);

/** Today (or a given moment) as YYYY-MM-DD where the person is. */
export const localDate = (d = new Date()) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

/** A YYYY-MM-DD date in words, without shifting it to another time zone. The year only when it is not this one. */
export const day = (iso: string, now = new Date()) =>
  new Date(`${iso}T00:00:00`).toLocaleDateString("en-US", {
    month: "short", day: "numeric", ...(iso.startsWith(`${now.getFullYear()}-`) ? {} : { year: "numeric" }),
  });

/** A typed amount: null when empty, undefined when it is not a number. "$1,234.50" is fine. */
export function parseAmount(text: string): number | null | undefined {
  const t = text.replace(/[$,\s]/g, "");
  if (t === "") return null;
  return /^\d*\.?\d+$|^\d+\.$/.test(t) ? Number(t) : undefined;
}

export const LEVEL_LABEL: Record<Level, string> = { normal: "Normal", warning: "Low", critical: "Critical", offline: "Offline" };

/** Overall system status words for the card. */
export function systemLabel(status: Level, complete: boolean, stale: string[]): string {
  if (!complete) return "Incomplete reading";
  if (stale.length) return `Stale: ${stale.join(", ")}`;
  return status === "normal" ? "Normal" : status === "warning" ? "Low or needs attention" : status === "critical" ? "Critical" : "Offline";
}

export const lb = (v: number | null | undefined, digits = 1) => (v == null ? "—" : `${v.toFixed(digits)} lb`);
export const pct = (v: number | null | undefined) => (v == null ? "—" : `${Math.round(v)}%`);
