import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, patch, post, put } from "../../core/api";
import type { ChecklistStatus, CompassHistory, CompassNow, DeviceNow, Diagnostics, LightSchedule, LightStep, HealthStatus, KindsInfo, Pending, TankEvent, UsageInfo } from "./types";

// Under ["compass"] so the live sync refreshes it whenever Home Assistant reports a change.
export const useCompass = (enabled = true, includeHidden = false) =>
  useQuery<CompassNow>({
    queryKey: ["compass", "current", includeHidden],
    queryFn: () => api(`/api/compass/current${includeHidden ? "?include_hidden=true" : ""}`),
    refetchInterval: 30_000, enabled,
  });

export const useCompassKinds = () => useQuery<KindsInfo>({ queryKey: ["compass", "kinds"], queryFn: () => api("/api/compass/kinds"), staleTime: Infinity });

export interface CommandVars {
  key: string; action: "on" | "off"; brightness_pct?: number; effect?: string;
  /** Color lights: send either a color (hue, saturation) or a white temperature, never both. */
  hs_color?: [number, number]; color_temp_kelvin?: number; transition?: number;
  /** Only this step of the light. */
  step?: string;
}

/** What a command must name to reach this light, or the step it stands for. */
export const asLight = (d: DeviceNow): { key: string; step?: string } => (d.step_of ? { key: d.step_of, step: d.key } : { key: d.key });

/** A step as a light of its own, so the same switch and slider work for it. */
export function stepLight(d: DeviceNow, s: LightStep): DeviceNow {
  const whole = d.pending?.status === "sent" ? d.pending : null; // a command for all steps is on its way to this one too
  return {
    ...d, ...s, name: `${d.name}: ${s.name}`, step_of: d.key, steps: undefined, schedule: undefined, pending: s.pending ?? whole,
    can_control: d.can_control && s.available,
    control_blocked: d.control_blocked ?? (s.available ? null : { code: "unavailable", message: `${s.name} is unavailable in Home Assistant.` }),
  };
}

/** The schedule in words. `left` counts down by the clock of this device, so it moves every second. */
export function scheduleText(s: LightSchedule, now: number): { title: string; left: string | null; note: string } {
  if (s.mode === "automatic") return { title: "Automatic schedule active", left: null, note: `A change by hand pauses it for ${s.minutes === 60 ? "1 hour" : runtime(s.minutes * 60)}.` };
  if (s.mode === "unknown") return { title: "Schedule unknown", left: null, note: s.available ? "Home Assistant is not reporting right now." : `${s.timer_entity} is not available in Home Assistant.` };
  const sec = s.paused || !s.ends_at ? s.remaining_seconds : Math.max(0, Math.round((Date.parse(s.ends_at) - now) / 1000));
  const left = sec === null ? null : sec >= 3600 ? `${Math.floor(sec / 3600)}:${String(Math.floor(sec / 60) % 60).padStart(2, "0")}:${String(sec % 60).padStart(2, "0")}` : `${Math.floor(sec / 60)}:${String(sec % 60).padStart(2, "0")}`;
  return { title: "Manual override", left, note: s.paused ? "The timer is paused in Home Assistant." : "Then the automatic schedule takes over again." };
}

/** Send a command. The screen shows the requested state right away; Home Assistant's reports then take over. */
export function useCommand(onError?: (msg: string) => void) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ key, ...body }: CommandVars) => post<DeviceNow>(`/api/compass/devices/${encodeURIComponent(key)}/command`, body),
    onMutate: async (v) => {
      await qc.cancelQueries({ queryKey: ["compass", "current"] });
      qc.setQueriesData<CompassNow>({ queryKey: ["compass", "current"] }, (old) => old && {
        ...old,
        devices: old.devices.map((d) => {
          if (d.key !== v.key) return d;
          const pending: Pending = { action: v.action, brightness_pct: v.brightness_pct ?? null, sent_at: new Date().toISOString(), status: "sent", error: null, hs_color: v.hs_color ?? null, color_temp_kelvin: v.color_temp_kelvin ?? null };
          return v.step ? { ...d, steps: d.steps?.map((s) => (s.key === v.step ? { ...s, pending } : s)) } : { ...d, pending, steps: d.steps?.map((s) => ({ ...s, pending: null })) };
        }),
      });
    },
    onSuccess: (view) => {
      qc.setQueriesData<CompassNow>({ queryKey: ["compass", "current"] }, (old) => old && {
        ...old, devices: old.devices.map((d) => (d.key === view.key ? { ...d, ...view } : d)),
      });
    },
    onError: (err) => onError?.(errorMessage(err)),
    onSettled: () => qc.invalidateQueries({ queryKey: ["compass", "current"] }),
  });
}

export function useGroupCommand(onDone?: (msg: string | null) => void) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ action, room }: { action: "on" | "off"; room?: string }) =>
      post<{ sent: string[]; skipped: { name: string; reason: string | null }[]; errors?: string[] }>(`/api/compass/lights/${action}`, room ? { room } : {}),
    onSuccess: (r) => {
      const notes = [...(r.errors ?? []), ...r.skipped.map((s) => `${s.name}: ${s.reason ?? "skipped"}`)];
      onDone?.(notes.length ? notes.join(" · ") : null);
    },
    onError: (err) => onDone?.(errorMessage(err)),
    onSettled: () => qc.invalidateQueries({ queryKey: ["compass", "current"] }),
  });
}

/** What the light looks like right now: the requested state while a command is on its way. */
export function shownState(d: DeviceNow): { on: boolean | null; brightness: number | null } {
  const p = d.pending;
  if (p && p.status === "sent") {
    if (p.action === "off") return { on: false, brightness: null };
    return { on: true, brightness: p.brightness_pct ?? d.brightness_pct ?? d.last_brightness_pct ?? null };
  }
  return { on: d.is_on ?? null, brightness: d.brightness_pct ?? null };
}

export const isLight = (d: DeviceNow) => d.submodule === "lighting";
/** Lights with a brightness slider: dimmable and color lights. */
export const isDimmable = (d: DeviceNow) => d.kind === "dimmable_light" || d.kind === "color_light";
/** Lights shown in the lighting controls (cards, Lighting page) and on the floorplan: registry flags. */
export const inControls = (d: DeviceNow) => isLight(d) && d.show_controls !== false;
export const onPlan = (d: DeviceNow) => !isLight(d) || d.show_floorplan !== false;
export const isTank = (d: DeviceNow) => d.kind === "holding_tank";
export const isGrey = (d: DeviceNow) => isTank(d) && d.tank_type === "grey";

/** Lights grouped by room, rooms in the order of their first light. */
export function byRoom(devices: DeviceNow[]): [string, DeviceNow[]][] {
  const m = new Map<string, DeviceNow[]>();
  for (const d of devices) {
    const room = d.room || "Other";
    if (!m.has(room)) m.set(room, []);
    m.get(room)!.push(d);
  }
  return [...m.entries()];
}

export const HEALTH_CLASS: Record<HealthStatus, string> = {
  healthy: "ds-live", degraded: "ds-stale", disconnected: "ds-offline", auth_problem: "ds-offline", ha_unavailable: "ds-offline", not_configured: "",
};

export const TANK_TYPE_LABEL: Record<string, string> = { fresh: "Fresh", grey: "Grey", black: "Black" };

/** "Approaching full", "Low"... for the tank's alert level. */
export function levelLabel(d: DeviceNow): string | null {
  switch (d.level) {
    case "low": return d.value === 0 ? "Empty" : "Low";
    case "approaching": return "Approaching full";
    case "full": return "Full";
    default: return null;
  }
}

export function pctText(v: number | null | undefined): string {
  return v === null || v === undefined || !Number.isFinite(v) ? "—" : `${Math.round(v)}%`;
}

export const useCompassHistory = (range: "24h" | "7d" | "30d") =>
  useQuery<CompassHistory>({ queryKey: ["compass", "history", range], queryFn: () => api(`/api/compass/history?range=${range}`), refetchInterval: 60_000, placeholderData: (p) => p });

export function useScene(onDone?: (msg: string | null) => void) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (key: string) => post<{ sent: string[]; skipped: { name: string; reason: string | null }[]; errors: string[] }>(`/api/compass/scenes/${encodeURIComponent(key)}/activate`),
    onSuccess: (r) => {
      const notes = [...r.errors, ...r.skipped.map((s) => `${s.name}: ${s.reason ?? "skipped"}`)];
      onDone?.(notes.length ? notes.join(" · ") : null);
    },
    onError: (err) => onDone?.(errorMessage(err)),
    onSettled: () => qc.invalidateQueries({ queryKey: ["compass", "current"] }),
  });
}

/** "1 h 5 min", for pump and heater run time. */
export function runtime(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—";
  const m = Math.round(seconds / 60);
  if (m < 60) return `${m} min`;
  return `${Math.floor(m / 60)} h ${m % 60} min`;
}

// ---- dumps, refills, usage, diagnostics ----
export const useTankEvents = (includeDismissed = false) =>
  useQuery<{ events: TankEvent[] }>({
    queryKey: ["compass", "history", "events", includeDismissed],
    queryFn: () => api(`/api/compass/events${includeDismissed ? "?include_dismissed=true" : ""}`),
    refetchInterval: 120_000,
  });

export const useTankUsage = () =>
  useQuery<UsageInfo>({ queryKey: ["compass", "history", "usage"], queryFn: () => api("/api/compass/usage"), refetchInterval: 120_000 });

export const useDiagnostics = (enabled: boolean) =>
  useQuery<Diagnostics>({ queryKey: ["compass", "diagnostics"], queryFn: () => api("/api/compass/diagnostics"), enabled, refetchInterval: 15_000 });

export const useChecklistStatus = (enabled: boolean) =>
  useQuery<ChecklistStatus>({ queryKey: ["compass", "current", "checklist"], queryFn: () => api("/api/compass/checklist-status"), enabled, refetchInterval: 30_000 });

export interface NewEventVars { device: string; kind: "dump" | "refill"; at?: string; note?: string }

/** Log, dismiss/restore or delete a dump or refill. */
export function useEventActions(onError?: (msg: string) => void) {
  const qc = useQueryClient();
  const done = { onError: (err: unknown) => onError?.(errorMessage(err)), onSettled: () => qc.invalidateQueries({ queryKey: ["compass", "history"] }) };
  return {
    log: useMutation({ mutationFn: (v: NewEventVars) => post<TankEvent>("/api/compass/events", v), ...done }),
    dismiss: useMutation({ mutationFn: ({ id, dismissed }: { id: number; dismissed: boolean }) => patch<TankEvent>(`/api/compass/events/${id}`, { dismissed }), ...done }),
    remove: useMutation({ mutationFn: (id: number) => api(`/api/compass/events/${id}`, { method: "DELETE" }), ...done }),
  };
}

/** Mark a grey tank's valve as left open, or closed again. */
export function useValve(onError?: (msg: string) => void) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ key, open }: { key: string; open: boolean }) => put<DeviceNow>(`/api/compass/tanks/${encodeURIComponent(key)}/valve`, { open }),
    onError: (err) => onError?.(errorMessage(err)),
    // Returned, so the switch stays in its new position until the fresh state is here.
    onSettled: () => qc.invalidateQueries({ queryKey: ["compass"] }),
  });
}

/** "Dec 26, 8:05 PM". */
export function dayTime(at: string): string {
  return new Date(at).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

/** "3.5 days", "1 day", "—". */
export function days(n: number | null | undefined): string {
  if (n === null || n === undefined) return "—";
  if (n < 1) return `${Math.round(n * 24)} h`;
  return `${n % 1 === 0 ? n : n.toFixed(1)} day${n === 1 ? "" : "s"}`;
}

/** The step a tank reached, in words. */
export function stepName(level: number): string {
  return level <= 1 ? "empty" : level < 50 ? "about 1/3" : level < 90 ? "about 2/3" : "full";
}
