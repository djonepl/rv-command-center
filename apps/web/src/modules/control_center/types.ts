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
  /** Optional folder of ambient pictures for the TVs ("" = the built-in one). */
  tv_backgrounds_url?: string;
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
  timezone_abbreviation?: string | null;
  accuracy_m?: number | null;
  place_near?: boolean;
  address?: {
    label: string | null; spot: string | null; road: string | null; locality: string | null; county: string | null;
    state: string | null; state_code: string | null; postcode: string | null; country: string | null; country_code: string | null;
  };
  elevation_m?: number | null;
  elevation_source?: "gps" | "terrain";
  sunrise?: string | null;
  sunset?: string | null;
  maps_url?: string;
}

export interface ForecastDay {
  date: string; high_c: number | null; low_c: number | null; condition: string | null; precip_pct: number; gust_kph?: number | null;
}

export interface WeatherNow extends Envelope {
  place?: string | null;
  temperature_c?: number;
  feels_like_c?: number | null;
  humidity_pct?: number;
  condition?: string;
  wind_kph?: number;
  gust_kph?: number;
  wind_direction?: number | null;
  is_day?: boolean;
  sunrise?: string | null;
  sunset?: string | null;
  today?: ForecastDay | null;
  forecast?: ForecastDay[];
  alerts?: { id: string; event: string; severity: string; headline: string; instruction?: string | null; expires?: string | null }[];
  alerts_ok?: boolean;
}

export interface Wan {
  name: string;
  /** The router interface key ("wan", "modem", "modem_0001_s1"); the name in demo mode. */
  interface?: string;
  priority: number;
  state: "up" | "down" | "no_internet" | "unknown";
  latency_ms: number | null;
  loss_pct: number | null;
  down_mbps: number | null;
  up_mbps: number | null;
  signal_dbm: number | null;
  in_use?: boolean;
  carrier?: string | null;
  technology?: string | null;
}

export interface NetworkNow extends Envelope {
  active_wan?: string | null;
  failover_active?: boolean;
  load_balance?: boolean;
  priority_source?: "router" | "settings";
  /** Admins may reorder the connections from RVCC (failover mode, router answered, not turned off). */
  can_change_priority?: boolean;
  /** How data used is counted right now. */
  usage_meter?: { method: "device totals" | "device rates" | "none"; devices: number; last_poll_bytes: number };
  wans?: Wan[];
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
  obstruction_duration_s?: number | null;
  hardware_version?: string | null;
  azimuth_deg?: number | null;
  elevation_deg?: number | null;
  gps_ready?: boolean | null;
  snr_ok?: boolean | null;
  power_w?: number | null;
}

export interface StarlinkPoint { t: string; down_mbps?: number; up_mbps?: number; down_peak?: number; up_peak?: number; latency_ms?: number; power_w?: number }
interface Stat { avg: number; min: number; max: number }

export interface StarlinkHistory {
  hours: number;
  bucket_seconds: number;
  points: StarlinkPoint[];
  summary: { down: Stat | null; up: Stat | null; latency: Stat | null; power: Stat | null; peak_down: number | null };
  usage: { download?: { day_gb: number; week_gb: number }; upload?: { day_gb: number; week_gb: number } } | null;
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

export interface Presence {
  name: string;
  kind: "phone" | "tablet" | "laptop" | "watch" | "other";
  connected: boolean;
  nearby: boolean;
  ap: string | null;
  last_seen: string | null;
  since: string | null;
}

export interface UnifiNow extends Envelope {
  presence?: Presence[];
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

/** Straight-line distance from the RV's GPS position to the next stay (an estimate; roads are longer). */
export interface NextDistance {
  km: number;
  basis: "straight_line";
  position_status: string;
  position_at: string | null;
}

export interface Stay {
  id: string;
  name: string;
  site: string | null;
  address: string | null;
  latitude: number | null;
  longitude: number | null;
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
  /** Full-width cards. null = the defaults (DEFAULT_WIDE). */
  wide?: string[] | null;
  /** Half-width cards (two share a row). null = none. */
  half?: string[] | null;
}

export type Severity = "info" | "warning" | "critical";

export interface AlertAction {
  type: "flash" | "turn_on" | "turn_off" | "script" | "announce";
  entity_id: string;
  destinations?: string[];
  message?: string;
  times?: number;
  seconds?: number;
  brightness_pct?: number | null;
}

export interface AlertRuleInput {
  name: string;
  enabled: boolean;
  trigger: "entity" | "alert";
  severity: Severity;
  entity_id: string | null;
  operator: "above" | "below" | "equals" | "not_equals" | "unavailable";
  value: string;
  for_minutes: number;
  modules: string[];
  detail: string;
  actions: AlertAction[];
  cooldown_minutes: number;
}

export interface AlertRule extends AlertRuleInput {
  id: string;
  condition_since: string | null;
  last_fired_at: string | null;
  last_result: string | null;
  position: number;
}
