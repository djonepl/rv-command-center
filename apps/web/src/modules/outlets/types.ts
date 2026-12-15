export type OutletState = "on" | "off" | "unavailable" | "unknown" | "missing";
export type SignalLevel = "excellent" | "good" | "fair" | "weak";

export interface Pending {
  action: "on" | "off";
  sent_at: string;
  /** sent: waiting for Home Assistant; failed: refused; unconfirmed: no matching state within the timeout. */
  status: "sent" | "failed" | "unconfirmed";
  error: string | null;
  source: string | null;
}

export interface OutletNow {
  key: string;
  device: string;
  name: string;
  icon: string;
  entity_id: string;
  order: number;
  dashboard: boolean;
  critical: boolean;
  checklist: boolean;
  checklist_note: string;
  auto_off: boolean;
  state: OutletState;
  present: boolean;
  available: boolean;
  friendly_name: string | null;
  last_changed: string | null;
  last_updated: string | null;
  pending: Pending | null;
  can_control: boolean;
  control_blocked: string | null;
  control_role: string;
  floorplan: { x: number; y: number } | null;
}

export interface SensorNow { value: number | null; unit: string | null; available: boolean; present: boolean; last_changed: string | null }

export interface DeviceNow {
  key: string;
  name: string;
  manufacturer: string;
  model: string;
  identifier: string;
  order: number;
  status: "online" | "partial" | "offline" | "no_outlets";
  outlets: OutletNow[];
  energy: {
    /** null = no such sensor configured (never shown, never estimated). */
    today: SensorNow | null; total: SensorNow | null; power: SensorNow | null; current: SensorNow | null; voltage: SensorNow | null;
    configured: boolean; can_reset: boolean;
  };
  show_energy_chart: boolean;
  network: {
    ip: string | null; ssid: string | null; rssi_dbm: number | null; rssi_raw: string | null; signal: SignalLevel | null;
    available: boolean; source_entity: string | null; last_updated: string | null;
  };
}

export interface ScheduleNow {
  key: string; name: string; enabled: boolean; action: "on" | "off"; outlets: string[]; groups: string[];
  trigger: "time" | "sunrise" | "sunset"; at: string | null; offset_minutes: number; days: number[];
  next_run: string | null; problem: string | null; last_run_at: string | null; last_result: string | null;
}

export interface OutletsNow {
  at: string;
  devices: DeviceNow[];
  summary: { outlets: number; on: number; unavailable: number };
  groups: { key: string; name: string; outlets: string[] }[];
  timers: { id: string; outlet: string; action: "on" | "off"; due_at: string }[];
  schedules: ScheduleNow[];
  ha: { state: string; live: string };
  settings: { command_timeout_seconds: number; can_schedule: boolean; schedule_role: string; timezone: string; has_position: boolean };
  floorplan: { width: number; height: number; version: number } | null;
  off_note: string;
}

export interface EnergyPeriod { start: string; end: string; kwh: number; days: number; complete: boolean; current: boolean }

export interface EnergyHistory {
  source: "statistics" | "history" | "none";
  entity_id: string | null;
  note: string | null;
  timezone?: string;
  daily: { date: string; kwh: number }[];
  weekly: EnergyPeriod[];
  monthly: EnergyPeriod[];
  days_with_data: number;
  first_day: string | null;
}

export interface ChecklistOutlets {
  outlets: OutletNow[];
  stage: { id: string; name: string } | null;
  auto_off_stage: string;
  auto_off_outlets: string[];
  at_auto_off_stage: boolean;
  auto_off_result: string | null;
  off_note: string;
}
