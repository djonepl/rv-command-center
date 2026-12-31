export type Installed = "installed" | "not_installed" | "unverified";
export type HealthStatus = "healthy" | "degraded" | "disconnected" | "auth_problem" | "ha_unavailable" | "not_configured";
export type TankType = "fresh" | "grey" | "black";

export interface Pending {
  action: "on" | "off";
  brightness_pct: number | null;
  sent_at: string;
  status: "sent" | "unconfirmed" | "failed";
  error: string | null;
  hs_color?: [number, number] | null;
  color_temp_kelvin?: number | null;
}

/** What a color light can do (from Home Assistant's attributes) and shows now (only while on). */
export interface ColorView {
  supported_modes: string[];
  supports_color: boolean;
  supports_color_temp: boolean;
  min_kelvin: number | null;
  max_kelvin: number | null;
  supports_transition: boolean;
  mode: string | null;
  hs_color: [number, number] | null;
  rgb_color: [number, number, number] | null;
  color_temp_kelvin: number | null;
}

/** One part of a light that can be switched on its own (a step of the stairs). */
export interface LightStep {
  key: string; name: string; entity_id: string; found: boolean; available: boolean;
  is_on: boolean | null; brightness_pct: number | null; last_brightness_pct: number | null; pending: Pending | null;
}
/** Home Assistant's own schedule for a light, and the timer that keeps it away after a change by hand. */
export interface LightSchedule {
  mode: "automatic" | "override" | "unknown"; paused: boolean; ends_at: string | null; remaining_seconds: number | null;
  minutes: number; timer_entity: string; available: boolean;
}

export interface LightPreset { key: string; name: string; kelvin: number | null; hs: [number, number] | null; brightness_pct: number | null; favorite: boolean }

export interface DeviceNow {
  key: string;
  kind: string;
  kind_label: string;
  submodule: string;
  name: string;
  room: string;
  icon: string;
  order: number;
  installed: Installed;
  enabled: boolean;
  dashboard: boolean;
  floorplan: { x: number; y: number } | null;
  entity_id: string;
  found: boolean;
  available: boolean;
  state: string | null;
  unit: string | null;
  last_changed: string | null;
  reported_at: string | null;
  controls: string[];
  raw_diagnostics: Record<string, unknown> | null;
  visible: boolean;
  can_control: boolean;
  control_blocked: { code: string; message: string } | null;
  control_role: string;
  pending: Pending | null;
  // lights, switches, binary sensors
  is_on?: boolean | null;
  // dimmable lights
  brightness_pct?: number | null;
  last_brightness_pct?: number | null;
  effect?: string | null;
  effect_list?: string[];
  /** The server never sends more than this (0.62.0). */
  max_brightness_pct?: number;
  steps?: LightStep[];
  schedule?: LightSchedule;
  /** Set on a step that is shown as a light of its own (stepLight): the light it belongs to. */
  step_of?: string;
  // color / white-tunable lights (0.27.0)
  color?: ColorView;
  // sensors
  value?: number | null;
  // tanks
  tank_type?: TankType;
  fill_label?: string | null;
  level?: "ok" | "low" | "approaching" | "full" | null;
  severity?: "warning" | "critical" | null;
  capacity_gal?: number | null;
  estimated_gal?: number | null;
  /** Grey tanks: marked as left open. ends_at: check-out of the current stay, when the mark ends by itself. */
  valve_open?: { since: string; ends_at: string | null } | null;
  thresholds?: { low_pct: number | null; approaching_pct: number | null; full_pct: number | null };
  // water pump, tank heater
  on_seconds_24h?: number | null;
  on_since?: string | null;
  // lighting registry (0.24.0): any Home Assistant light next to the Compass lights
  source?: "compass" | "ha";
  manufacturer?: string;
  model?: string;
  integration?: string;
  show_floorplan?: boolean;
  show_controls?: boolean;
  include_in_all?: boolean;
  device_info?: DeviceInfo;
}

export interface DeviceInfo {
  firmware?: { entity_id: string; found: boolean; available: boolean; installed_version: string | null; latest_version: string | null; update_available: boolean | null; title: string | null };
  power_on?: {
    entity_id: string; found: boolean; available: boolean; option: string | null; options: string[];
    // number.* power-on color temperature (Matter): kelvin, 0 = previous
    kind?: "color_temperature"; value?: number | null; min?: number | null; max?: number | null; step?: number | null; unit?: string; zero_means?: "previous";
  };
}

export interface RegistryLight extends DeviceNow { dimmable: boolean; color?: ColorView; color_light?: boolean; domain: string; also_used_by: string | null }
export interface LightingRegistry {
  lights: RegistryLight[];
  sources: Record<string, string>;
  lighting_enabled: boolean;
  floorplan: { width: number; height: number; version: number } | null;
}
export interface LightCandidate {
  entity_id: string;
  name: string | null;
  domain: "light" | "switch";
  state: string | null;
  device_class: string | null;
  available: boolean;
  dimmable_possible: boolean;
  color_possible?: boolean;
  suggestion: "light" | "possible_light" | "switch";
  needs_confirmation: boolean;
  used_by: string | null;
  firmware_entity: string | null;
  power_on_entity: string | null;
  gd_compass: boolean;
}

export interface SceneAction { device: string; on: boolean; brightness_pct: number | null; hs_color?: [number, number] | null; color_temp_kelvin?: number | null }
export interface Scene { key: string; name: string; icon: string; order: number; actions: SceneAction[] }

export interface HistorySeries {
  name: string;
  kind: string;
  tank_type: TankType | null;
  points: [string, number | null][];
  last_change: { at: string; from: number; to: number } | null;
  on_seconds: number | null;
}
export interface CompassHistory { range: string; start: string; end: string; series: Record<string, HistorySeries> }

export interface GatewayValue {
  label: string;
  entity_id: string | null;
  value: boolean | number | string | null;
  available: boolean;
  found: boolean;
  state: string | null;
  reported_at: string | null;
}

export interface Health {
  status: HealthStatus;
  label: string;
  detail: string | null;
  values: Record<string, GatewayValue>;
  data_healthy_attributes: Record<string, unknown>;
  in_motion_lockout: boolean | null;
}

export interface CompassNow {
  at: string;
  health: Health;
  connection: {
    state: string;
    last_success_at: string | null;
    last_error: string | null;
    live: { state: string; since: string | null; last_event_at: string | null; last_error: string | null };
  };
  submodules: Record<string, { label: string; enabled: boolean }>;
  devices: DeviceNow[];
  scenes: Scene[];
  light_presets?: LightPreset[];
  floorplan: { width: number; height: number; version: number } | null;
  require_healthy_gateway: boolean;
}

export interface KindDef {
  key: string;
  label: string;
  submodule: string;
  submodule_label: string;
  domain: string;
  controls: string[];
  icon: string;
  default_control_role: string;
  hide_when_unavailable: boolean;
}

export interface KindsInfo {
  kinds: KindDef[];
  submodules: Record<string, string>;
  roles: string[];
  tank_types: TankType[];
  gateway: Record<string, { label: string; domain: string }>;
  default_devices: Record<string, unknown>[];
  default_gateway: Record<string, string>;
}

// ---- Phase 3 ----
export interface TankEvent {
  id: number;
  device_key: string;
  device_name?: string;
  kind: "dump" | "refill";
  at: string;
  source: "inferred" | "manual";
  inferred: boolean;
  from_pct: number | null;
  to_pct: number | null;
  note: string;
  dismissed: boolean;
  created_by: string | null;
}

export interface TankUsage {
  name: string;
  tank_type: TankType;
  kind: "dump" | "refill";
  last_event: TankEvent | null;
  days_since: number | null;
  average_days_between: number | null;
  events_counted: number;
  steps_since_event: { level: number; at: string; days_after: number }[];
  /** Seen on the sensor, but not held long enough to be recorded yet. */
  pending: { kind: "dump" | "refill"; at: string; from_pct: number; to_pct: number; confirm_at: string } | null;
}
export interface UsageInfo { at: string; detect_events: boolean; settle_minutes: number; tanks: Record<string, TankUsage> }

export interface DiagEntity {
  entity_id: string;
  device_key: string | null;
  name: string | null;
  kind: string | null;
  gateway_role: string | null;
  status: "configured" | "discovered";
  found: boolean;
  state: string | null;
  unit: string | null;
  attributes: Record<string, unknown>;
  last_changed: string | null;
  last_updated: string | null;
  last_reported: string | null;
  raw_diagnostics: Record<string, unknown> | null;
}
export interface Diagnostics { at: string; health: Health; prefix: string; entities: DiagEntity[]; note: string }

export interface ChecklistStatusItem {
  key: string;
  group: "motion" | "tanks" | "water";
  name: string;
  text: string;
  available: boolean;
  note?: string | null;
  severity?: "warning" | "critical" | null;
}
export interface ChecklistStatus {
  at: string;
  health: { status: HealthStatus; label: string };
  in_motion_lockout: boolean | null;
  lights_on: string[];
  items: ChecklistStatusItem[];
  note: string;
}
