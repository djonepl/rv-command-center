import { useQuery } from "@tanstack/react-query";
import { api } from "../../core/api";
import type { MaintDocument, MaintOverview, ServiceEntry } from "./types";

// Live updates: useControlCenterLiveSync() refreshes ["maintenance"] on maintenance.* events.
export const useMaintenance = (enabled = true) =>
  useQuery<MaintOverview>({
    queryKey: ["maintenance", "overview"],
    queryFn: () => api("/api/maintenance/overview"),
    refetchInterval: 15 * 60_000,
    enabled,
  });

export const useServiceLog = (vehicleId: string | null) =>
  useQuery<ServiceEntry[]>({
    queryKey: ["maintenance", "services", vehicleId ?? "all"],
    queryFn: () => api(`/api/maintenance/services${vehicleId ? `?vehicle_id=${vehicleId}` : ""}`),
  });

export const useDocuments = (vehicleId: string, enabled: boolean) =>
  useQuery<MaintDocument[]>({ queryKey: ["maintenance", "documents", vehicleId], queryFn: () => api(`/api/maintenance/vehicles/${vehicleId}/documents`), enabled });

/** "5,000" or "12.5": meters read best without decimals once they are large. */
export const num = (v: number) => (Math.abs(v) >= 100 ? Math.round(v).toLocaleString() : String(Math.round(v * 10) / 10));

/** Items that repeat by time alone can be marked done with one tap (no reading needed). */
export const quickDone = (i: { every_distance: number | null; every_hours: number | null }) => !i.every_distance && !i.every_hours;

export const statusLabel: Record<string, string> = {
  overdue: "Overdue", due_soon: "Due soon", ok: "OK", unknown: "Needs last done", inactive: "Paused",
};

export const statusClass = (s: string) => (s === "overdue" ? "lvl-critical" : s === "due_soon" ? "lvl-warning" : s === "ok" ? "lvl-ok" : "muted");

export function intervalText(i: { every_time: number | null; time_unit: string; every_distance: number | null; every_hours: number | null }, unit: string | null): string {
  const parts: string[] = [];
  if (i.every_time) parts.push(`${i.every_time} ${i.every_time === 1 ? i.time_unit.replace(/s$/, "") : i.time_unit}`);
  if (i.every_distance) parts.push(`${num(i.every_distance)} ${unit ?? ""}`.trim());
  if (i.every_hours) parts.push(`${num(i.every_hours)} h`);
  return parts.length ? `Every ${parts.join(" or ")}` : "";
}
