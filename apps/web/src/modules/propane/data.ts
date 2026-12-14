import { useQuery } from "@tanstack/react-query";
import { api } from "../../core/api";
import type { Diagnostics, Level, PropaneHistory, PropaneNow, Range } from "./types";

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

export const LEVEL_LABEL: Record<Level, string> = { normal: "Normal", warning: "Low", critical: "Critical", offline: "Offline" };

/** Overall system status words for the card. */
export function systemLabel(status: Level, complete: boolean, stale: string[]): string {
  if (!complete) return "Incomplete reading";
  if (stale.length) return `Stale: ${stale.join(", ")}`;
  return status === "normal" ? "Normal" : status === "warning" ? "Low or needs attention" : status === "critical" ? "Critical" : "Offline";
}

export const lb = (v: number | null | undefined, digits = 1) => (v == null ? "—" : `${v.toFixed(digits)} lb`);
export const pct = (v: number | null | undefined) => (v == null ? "—" : `${Math.round(v)}%`);
