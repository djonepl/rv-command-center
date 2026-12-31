import { useEffect, useRef } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../core/api";
import { useRealtime } from "../../core/realtime";
import type {
  Alert, AlertRule, CCSettings, EquipmentWithReading, Layout, LocationNow, NetworkNow, NextDistance, StarlinkHistory, StarlinkNow, Stay,
  UnifiNow, WeatherNow,
} from "./types";

// Every Control Center query lives under ["cc", ...] so live events can refresh them together.
// Polling is a safety net: the wall display must keep updating even if a WebSocket event is missed.
const POLL = 60_000;

export const useCCSettings = (enabled = true) =>
  useQuery<CCSettings>({ queryKey: ["cc", "settings"], queryFn: () => api("/api/control-center/settings"), staleTime: 60_000, enabled });

export const useEquipment = (enabled = true) =>
  useQuery<EquipmentWithReading[]>({ queryKey: ["cc", "equipment"], queryFn: () => api("/api/control-center/equipment"), refetchInterval: POLL, enabled });

export const usePower = (enabled = true) =>
  useQuery<{ equipment: EquipmentWithReading[]; solar_w: number | null; shore_w: number | null; load_w: number | null }>({
    queryKey: ["cc", "power"], queryFn: () => api("/api/power/summary"), refetchInterval: POLL, enabled,
  });

export const useSensors = (enabled = true) =>
  useQuery<{ tanks: EquipmentWithReading[]; climate: EquipmentWithReading[]; safety: EquipmentWithReading[] }>({
    queryKey: ["cc", "sensors"], queryFn: () => api("/api/sensors/summary"), refetchInterval: POLL, enabled,
  });

export const useLocationNow = (enabled = true) =>
  useQuery<LocationNow>({ queryKey: ["cc", "location"], queryFn: () => api("/api/location/current"), refetchInterval: POLL, enabled });

export const useWeather = (enabled = true) =>
  useQuery<WeatherNow>({ queryKey: ["cc", "weather"], queryFn: () => api("/api/weather/current"), refetchInterval: POLL, enabled });

export const useNetwork = (enabled = true) =>
  useQuery<NetworkNow>({ queryKey: ["cc", "network"], queryFn: () => api("/api/network/current"), refetchInterval: POLL, enabled });

export const useStarlink = (enabled = true) =>
  useQuery<StarlinkNow>({ queryKey: ["cc", "starlink"], queryFn: () => api("/api/starlink/current"), refetchInterval: POLL, enabled });

export const useStarlinkHistory = (hours: number, enabled = true) =>
  useQuery<StarlinkHistory>({
    queryKey: ["cc", "starlink", "history", hours], queryFn: () => api(`/api/starlink/history?hours=${hours}`),
    refetchInterval: POLL, enabled,
  });

export const useAlertRules = (enabled = true) =>
  useQuery<AlertRule[]>({ queryKey: ["cc", "alert-rules"], queryFn: () => api("/api/alerts/rules"), enabled });

export const useUnifi = (enabled = true) =>
  useQuery<UnifiNow>({ queryKey: ["cc", "unifi"], queryFn: () => api("/api/unifi/current"), refetchInterval: POLL, enabled });

export const useAlerts = (enabled = true, includeCleared = false) =>
  useQuery<Alert[]>({
    queryKey: ["cc", "alerts", includeCleared],
    queryFn: () => api(`/api/alerts${includeCleared ? "?include_cleared=true" : ""}`),
    refetchInterval: POLL, enabled,
  });

export const useStayStatus = (enabled = true) =>
  useQuery<{ current: Stay | null; next: Stay | null; next_distance?: NextDistance | null }>({
    queryKey: ["cc", "stays", "status"], queryFn: () => api("/api/reservations/status"), refetchInterval: POLL, enabled,
  });

export const useStays = (includePast = false) =>
  useQuery<Stay[]>({
    queryKey: ["cc", "stays", "list", includePast],
    queryFn: () => api(`/api/reservations${includePast ? "?include_past=true" : ""}`),
  });

export const useLayout = () =>
  useQuery<Layout>({ queryKey: ["cc", "layout"], queryFn: () => api("/api/control-center/layout") });

export const useChecklistStatus = (enabled = true) =>
  useQuery<{ mode: "camped" | "in_cycle"; active_cycle: { name: string; current_stage: number; stage_count: number; tasks_total: number; tasks_done: number } | null }>({
    queryKey: ["checklist", "status"], queryFn: () => api("/api/checklist/status"), refetchInterval: POLL, enabled,
  });

const TELEMETRY_KEYS: Record<string, string[][]> = {
  power: [["cc", "power"], ["cc", "equipment"]],
  rv_sensors: [["cc", "sensors"], ["cc", "equipment"]],
  location: [["cc", "location"], ["trips"]],
  trips: [["trips"]],
  weather: [["cc", "weather"]],
  network: [["cc", "network"]],
  starlink: [["cc", "starlink"], ["cc", "network"]],
  unifi: [["cc", "unifi"]],
  propane: [["propane"]],
  compass: [["compass", "current"], ["compass", "history"]],
  tbb_power: [["tbb"]],
  water: [["water"]],
  awnings: [["awnings"]],
  shopping: [["shopping"]],
  cameras: [["cameras"]],
  outlets: [["outlets"]],
  sonos: [["sonos"]],
  smart_devices: [["smart"]],
};

/** Refreshes Control Center data when the server pushes changes. Telemetry is throttled to 1/s per module. */
export function useControlCenterLiveSync() {
  const { subscribe } = useRealtime();
  const qc = useQueryClient();
  const pending = useRef(new Map<string, ReturnType<typeof setTimeout>>());

  useEffect(() => {
    const timers = pending.current;
    const off = subscribe((e) => {
      if (e.type === "telemetry.updated") {
        const module = String(e.payload.module ?? "");
        if (timers.has(module)) return;
        timers.set(module, setTimeout(() => {
          timers.delete(module);
          (TELEMETRY_KEYS[module] ?? [["cc"]]).forEach((queryKey) => qc.invalidateQueries({ queryKey }));
        }, module === "compass" || module === "awnings" || module === "smart_devices" || module === "shopping" || module === "outlets" || module === "sonos" ? 250 : 1000)); // lights should follow wall switches quickly
      } else if (e.type.startsWith("alert.")) {
        qc.invalidateQueries({ queryKey: ["cc", "alerts"] });
      } else if (e.type === "reservation.updated") {
        qc.invalidateQueries({ queryKey: ["cc", "stays"] });
        qc.invalidateQueries({ queryKey: ["trips"] });
      } else if (e.type.startsWith("maintenance.")) {
        qc.invalidateQueries({ queryKey: ["maintenance"] });
        qc.invalidateQueries({ queryKey: ["cc", "rig"] }); // the truck's mileage
      } else if (e.type.startsWith("equipment.")) {
        qc.invalidateQueries({ queryKey: ["cc", "rig"] });
      } else if (e.type.startsWith("trips.")) {
        qc.invalidateQueries({ queryKey: ["trips"] });
      } else if (e.type.startsWith("control_center.")) {
        qc.invalidateQueries({ queryKey: ["cc"] });
      } else if (e.type.startsWith("checklist.")) {
        qc.invalidateQueries({ queryKey: ["checklist", "status"] });
      } else if (e.type === "module.settings_updated" && String(e.payload.module).match(/^(propane|homeassistant)$/)) {
        qc.invalidateQueries({ queryKey: ["propane"] });
        qc.invalidateQueries({ queryKey: ["homeassistant"] });
      } else if (e.type === "module.settings_updated" && e.payload.module === "water") {
        qc.invalidateQueries({ queryKey: ["water"] });
      } else if (e.type === "module.settings_updated" && e.payload.module === "awnings") {
        qc.invalidateQueries({ queryKey: ["awnings"] });
      } else if (e.type.startsWith("module.")) {
        qc.invalidateQueries({ queryKey: ["cc"] });
      }
    });
    return () => {
      off();
      timers.forEach(clearTimeout);
      timers.clear();
    };
  }, [subscribe, qc]);
}
