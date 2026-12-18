export type Availability = "online" | "unavailable" | "unknown" | "missing";
export type BatteryStatus = "normal" | "warning" | "critical" | "low" | "unknown";
export type Category = "climate" | "leak" | "contact" | "battery" | "sensor";

export interface Display { size: "s" | "m" | "l"; text_scale: number; mode: "compact" | "expanded"; show_label: boolean; show_value: boolean }

export interface Climate {
  unit: string;
  temperature: number | null;
  humidity: number | null;
  temperature_available: boolean | null;
  humidity_available: boolean | null;
  temperature_reported: string | null;
  humidity_reported: string | null;
  last_known_temperature: number | null;
  last_known_temperature_at: string | null;
  last_known_humidity: number | null;
  last_known_humidity_at: string | null;
  comfort: "comfortable" | "cold" | "warm" | "dry" | "humid" | null;
  thresholds: { temperature_high: number | null; temperature_low: number | null; humidity_high: number | null; humidity_low: number | null };
  include_in_average: boolean;
}

export interface Leak {
  state: "dry" | "wet" | "offline" | "unknown";
  label: string;
  active: boolean;
  latched_offline: boolean;
  since: string | null;
  duration_seconds: number | null;
  last_detected_at: string | null;
  ended_at: string | null;
}

export interface Contact {
  state: "open" | "closed" | "offline" | "unknown";
  label: string;
  open_since: string | null;
  open_seconds: number | null;
  last_opened_at: string | null;
  last_closed_at: string | null;
  readiness: "ok" | "warning" | "unverified";
  left_open_minutes: number | null;
  device_class: string | null;
}

export interface Battery {
  percent: number | null;
  low: boolean | null;
  status: BatteryStatus;
  label: string;
  voltage: number | null;
  type: string | null;
  quantity: number | null;
  reported_at: string | null;
}

export interface Firmware { entity_id: string; available: boolean; installed_version: string | null; latest_version: string | null; update_available: boolean | null; release_url: string | null }

export interface DeviceConfig {
  icon: string; dashboard: boolean; show_floorplan: boolean; alerts: boolean;
  temperature_high: number | null; temperature_low: number | null; humidity_high: number | null; humidity_low: number | null;
  show_comfort: boolean; comfort_temp_low: number; comfort_temp_high: number; comfort_humidity_low: number; comfort_humidity_high: number;
  include_in_average: boolean; threshold_minutes: number;
  offline_alert: boolean; battery_alerts: boolean; left_open_minutes: number | null; travel_readiness: boolean; spoken_location: string;
  announce: "default" | "on" | "off"; announce_destinations: string[]; announce_message: string; announce_repeat_minutes: number; announce_max_repeats: number;
  display: Display;
  temperature_unit: string;
}

export type Entities = Record<string, string | string[]>;

export interface SmartDevice {
  key: string;
  name: string;
  room: string;
  device_type: string;
  type_label: string;
  category: Category;
  icon: string;
  enabled: boolean;
  order: number;
  manufacturer: string;
  model: string;
  integration: string;
  entities: Entities;
  floorplan: { x: number; y: number } | null;
  show_floorplan: boolean;
  dashboard: boolean;
  display: Display;
  travel_readiness: boolean;
  availability: Availability;
  last_reported: string | null;
  capabilities: string[];
  missing_entities: string[];
  announce: "default" | "on" | "off";
  status: "ok" | "warning" | "critical" | "offline";
  climate?: Climate;
  leak?: Leak;
  contact?: Contact;
  battery?: Battery;
  firmware?: Firmware;
  identify: string[];
  config?: DeviceConfig;
}

export interface SmartNow {
  at: string;
  units: "imperial" | "metric";
  ha: string;
  devices: SmartDevice[];
  average: { temperature: number | null; humidity: number | null; unit: string; count: number; used: number } | null;
  readiness: { status: "ready" | "not_ready" | "unverified" | "none"; count: number };
  leaks: { count: number; active: string[]; offline: string[] };
  battery_thresholds: { warning: number; critical: number };
  floorplan: { width: number; height: number; version: number } | null;
}

export interface DeviceType {
  key: string; label: string; primary: string; roles: string[]; icon: string; required: string[][]; category: Category;
  defaults: Record<string, unknown>;
}
export interface RoleInfo { key: string; label: string; domain: string; multiple: boolean }
export interface TypesInfo { types: DeviceType[]; roles: RoleInfo[]; icons: string[]; contact_types: string[] }

export interface Candidate {
  id: string;
  source: "registry" | "entity_id";
  ha_device_id: string | null;
  name: string;
  manufacturer: string;
  model: string;
  area: string;
  integration: string;
  firmware_version: string | null;
  entities: Record<string, string[]>;
  suggested_type: string | null;
  capabilities: string[];
  warnings: string[];
  excluded: boolean;
  used_by: string[];
  added_as: string[];
  details: Record<string, { entity_id: string; name: string | null; state: string | null; unit: string | null; device_class: string | null }>;
}

export interface HistorySeries { unit: string; points: [string, number][]; previous: [string, number] | null; min: number | null; max: number | null; avg: number | null; count: number }
export interface DeviceHistory { range: string; start: string; end: string; series: { temperature?: HistorySeries; humidity?: HistorySeries }; recorded_since: string | null }
export interface DeviceEvent { id: number; kind: "leak" | "open"; started_at: string; ended_at: string | null; duration_seconds: number; ongoing: boolean; note: string | null }

export interface BatteryItem {
  source: string; key: string; name: string; room: string; device_type: string; type_label: string;
  battery_percent: number | null; battery_low: boolean | null; battery_status: BatteryStatus; battery_label: string;
  battery_voltage: number | null; battery_type: string | null; battery_quantity: number | null; battery_reported_at: string | null;
  firmware: Firmware | null; availability: Availability; last_reported: string | null; manufacturer: string; model: string;
}
