/** Data states from the telemetry contract. A value is only shown for live, demo and stale. */
export type DataStatus = "live" | "demo" | "stale" | "offline" | "unconfigured";

export type EquipmentKind = "tank" | "battery" | "power" | "voltage" | "temperature" | "humidity" | "leak" | "door" | "status";

export interface Reading {
  entity_id: string;
  value: unknown;
  unit: string | null;
  status: DataStatus;
  observed_at: string | null;
  source: string | null;
}

export interface EquipmentConfig {
  tank_type?: "fresh" | "gray" | "black" | "propane" | "other";
  capacity?: number;
  capacity_unit?: string;
  role?: "solar" | "load" | "shore" | "generator" | "inverter" | "charger" | "dc_load" | "other";
  place?: string;
  warn_above?: number;
  warn_below?: number;
  critical_above?: number;
  critical_below?: number;
  alert_when?: boolean;
  [key: string]: unknown;
}

export interface Equipment {
  id: string;
  name: string;
  kind: EquipmentKind;
  module: string;
  config: EquipmentConfig;
  source_key: string | null;
  enabled: boolean;
  position: number;
}

export interface EquipmentWithReading extends Equipment {
  reading: Reading;
}

export interface CCSettings {
  units: "imperial" | "metric";
  night_dim_start: number;
  night_dim_end: number;
  kiosk_return_seconds: number;
}

interface Envelope {
  status: DataStatus;
  observed_at: string | null;
  source: string | null;
}

export interface LocationNow extends Envelope {
  latitude?: number;
  longitude?: number;
  place?: string | null;
  moving?: boolean;
  speed_kph?: number;
  heading?: number | null;
  timezone?: string;
}

export interface WeatherNow extends Envelope {
  place?: string | null;
  temperature_c?: number;
  humidity_pct?: number;
  condition?: string;
  wind_kph?: number;
  gust_kph?: number;
  forecast?: { date: string; high_c: number; low_c: number; condition: string; precip_pct: number }[];
  alerts?: { id: string; event: string; severity: string; headline: string }[];
}

export interface Wan {
  name: string;
  priority: number;
  state: "up" | "down" | "no_internet" | "unknown";
  latency_ms: number | null;
  loss_pct: number | null;
  down_mbps: number | null;
  up_mbps: number | null;
  signal_dbm: number | null;
}

export interface NetworkNow extends Envelope {
  active_wan?: string | null;
  failover_active?: boolean;
  wans?: Wan[];
  usage_gb_month?: number;
  cellular_gb?: number;
  cellular?: { carrier: string | null; technology: string | null; bars: number | null; signal_dbm: number | null } | null;
}

export interface StarlinkNow extends Envelope {
  state?: string;
  connected?: boolean;
  latency_ms?: number | null;
  drop_rate?: number | null;
  down_mbps?: number | null;
  up_mbps?: number | null;
  obstructed_pct?: number | null;
  currently_obstructed?: boolean;
  uptime_s?: number | null;
  software_version?: string;
  gps_sats?: number | null;
  alerts?: string[];
  update_pending?: boolean;
}

export interface WifiDevice {
  id: string;
  name: string;
  model: string | null;
  state: string;
  is_ap: boolean;
  clients: number;
  uptime_s: number | null;
}

export interface UnifiNow extends Envelope {
  devices?: WifiDevice[];
  clients_total?: number;
  aps_online?: number;
  aps_total?: number;
  site?: string;
}

export interface Alert {
  id: string;
  key: string;
  severity: "info" | "warning" | "critical";
  title: string;
  detail: string;
  module: string;
  entity_id: string | null;
  raised_at: string;
  cleared_at: string | null;
  acknowledged_by: string | null;
  acknowledged_at: string | null;
}

export interface Stay {
  id: string;
  name: string;
  site: string | null;
  address: string | null;
  arrival_date: string;
  departure_date: string;
  check_in_time: string | null;
  check_out_time: string | null;
  timezone: string;
  hookups: string[];
  confirmation: string | null;
  phone: string | null;
  notes: string;
  cancelled_at: string | null;
  nights: number;
  phase: "upcoming" | "current" | "past";
  check_in_at: string;
  check_out_at: string;
  nights_remaining: number | null;
  seconds_to_check_out: number | null;
  seconds_to_check_in: number | null;
  days_until_arrival: number;
}

export interface Layout {
  order: string[];
  hidden: string[];
}
