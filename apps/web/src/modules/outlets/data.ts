import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, post } from "../../core/api";
import type { ChecklistOutlets, DeviceNow, EnergyHistory, OutletNow, OutletsNow, SignalLevel } from "./types";

// Under ["outlets"] so the live sync refreshes it when Home Assistant reports a change.
export const useOutlets = (enabled = true) =>
  useQuery<OutletsNow>({
    queryKey: ["outlets", "current"], queryFn: () => api("/api/outlets/current"), enabled,
    // While a command waits for Home Assistant, follow it closely; otherwise the server pushes changes.
    refetchInterval: (q) => (q.state.data?.devices.some((d) => d.outlets.some((o) => o.pending?.status === "sent")) ? 2_000 : 60_000),
  });

export const useEnergy = (device: string, enabled = true) =>
  useQuery<EnergyHistory>({
    queryKey: ["outlets", "energy", device], queryFn: () => api(`/api/outlets/devices/${encodeURIComponent(device)}/energy`),
    enabled, staleTime: 5 * 60_000, refetchInterval: 15 * 60_000,
  });

export const useChecklistOutlets = (enabled: boolean) =>
  useQuery<ChecklistOutlets>({ queryKey: ["outlets", "checklist"], queryFn: () => api("/api/outlets/checklist"), enabled, refetchInterval: 30_000 });

export interface CommandVars { key: string; action: "on" | "off"; confirm_critical?: boolean }

/** Explicit on/off. The outlet shows "pending" at once and until Home Assistant reports the requested state. */
export function useOutletCommand(onError?: (msg: string) => void) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ key, ...body }: CommandVars) => post(`/api/outlets/outlets/${encodeURIComponent(key)}/command`, body),
    onMutate: async (v) => {
      await qc.cancelQueries({ queryKey: ["outlets", "current"] });
      qc.setQueryData<OutletsNow>(["outlets", "current"], (old) => old && {
        ...old,
        devices: old.devices.map((d) => ({
          ...d,
          outlets: d.outlets.map((o) => o.key !== v.key ? o : {
            ...o, can_control: false, pending: { action: v.action, sent_at: new Date().toISOString(), status: "sent", error: null, source: "user" },
          }),
        })),
      });
    },
    onError: (err) => onError?.(errorMessage(err)),
    onSettled: () => qc.invalidateQueries({ queryKey: ["outlets"] }),
  });
}

export function useGroupCommand(onDone?: (msg: string | null) => void) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ group, action }: { group: string; action: "on" | "off" }) =>
      post<{ sent: string[]; skipped: { key: string; reason: string }[] }>(`/api/outlets/groups/${encodeURIComponent(group)}/command`, { action }),
    onSuccess: (r) => onDone?.(r.skipped.length ? `Skipped: ${r.skipped.map((s) => `${s.key} (${s.reason})`).join(", ")}` : null),
    onError: (err) => onDone?.(errorMessage(err)),
    onSettled: () => qc.invalidateQueries({ queryKey: ["outlets"] }),
  });
}

export function useTimers(onError?: (msg: string) => void) {
  const qc = useQueryClient();
  const done = () => qc.invalidateQueries({ queryKey: ["outlets"] });
  return {
    add: useMutation({
      mutationFn: ({ key, action, minutes }: { key: string; action: "on" | "off"; minutes: number }) =>
        post(`/api/outlets/outlets/${encodeURIComponent(key)}/timers`, { action, minutes }),
      onError: (err) => onError?.(errorMessage(err)), onSettled: done,
    }),
    cancel: useMutation({
      mutationFn: (id: string) => api(`/api/outlets/timers/${id}`, { method: "DELETE" }),
      onError: (err) => onError?.(errorMessage(err)), onSettled: done,
    }),
  };
}

/** What the outlet shows: the pending action while Home Assistant has not confirmed, else its real state. */
export function stateLabel(o: OutletNow): string {
  if (o.pending?.status === "sent") return o.pending.action === "on" ? "Turning on…" : "Turning off…";
  switch (o.state) {
    case "on": return "On";
    case "off": return "Off";
    case "unavailable": return "Unavailable";
    case "missing": return "Not in Home Assistant";
    default: return "Unknown";
  }
}

export function failureText(o: OutletNow): string | null {
  const p = o.pending;
  if (!p || p.status === "sent") return null;
  return `${p.status === "failed" ? "Command failed" : "Not confirmed"}: ${p.error ?? "no answer"}`;
}

export const isPending = (o: OutletNow) => o.pending?.status === "sent";

export const SIGNAL_LABEL: Record<SignalLevel, string> = { excellent: "Excellent", good: "Good", fair: "Fair", weak: "Weak" };
export const signalBars = (s: SignalLevel | null) => (s === "excellent" ? 4 : s === "good" ? 3 : s === "fair" ? 2 : s === "weak" ? 1 : 0);

export function deviceStatusLabel(d: DeviceNow): string {
  return d.status === "online" ? "Online" : d.status === "partial" ? "Partly unavailable" : d.status === "offline" ? "Unavailable" : "No outlets";
}

/** kWh with sensible precision; "—" when the sensor has no reading (never 0 for unavailable). */
export function kwh(v: number | null | undefined): string {
  if (v === null || v === undefined) return "—";
  return `${v < 10 ? v.toFixed(2) : v < 100 ? v.toFixed(1) : Math.round(v).toLocaleString()} kWh`;
}

export function sensorText(s: { value: number | null; unit: string | null } | null, digits = 1): string | null {
  if (!s) return null;
  return s.value === null ? "—" : `${s.value.toFixed(digits)}${s.unit ? ` ${s.unit}` : ""}`;
}

export const TIMER_MINUTES = [15, 30, 60, 120, 240, 480];
export const minutesLabel = (m: number) => (m < 60 ? `${m} min` : `${m / 60} h`);

export function untilLabel(iso: string, now = Date.now()): string {
  const s = Math.max(0, Math.round((new Date(iso).getTime() - now) / 1000));
  if (s < 60) return `${s} s`;
  const m = Math.round(s / 60);
  return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60 ? `${m % 60} min` : ""}`.trim();
}

const DAY = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export function scheduleWhen(s: { trigger: string; at: string | null; offset_minutes: number; days: number[] }): string {
  const days = s.days.length === 7 ? "Every day" : s.days.map((d) => DAY[d]).join(", ");
  if (s.trigger === "time") return `${days} at ${s.at}`;
  const off = s.offset_minutes;
  const rel = off === 0 ? "at" : `${Math.abs(off)} min ${off > 0 ? "after" : "before"}`;
  return `${days}, ${rel} ${s.trigger}`;
}
