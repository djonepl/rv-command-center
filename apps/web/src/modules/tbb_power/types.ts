export type MeasureStatus = "ok" | "stale" | "unavailable" | "not_found" | "not_configured";
export type DeviceStatus = "online" | "degraded" | "stale" | "offline" | "disconnected";
export type ConnectionState = "not_set_up" | "connecting" | "connected" | "stale" | "error" | "disabled";

export interface MeasureNow {
  key: string;
  label: string;
  decimals: number | null;
  role: "live" | "rating" | "diagnostic";
  chart: boolean;
  value_type: "number" | "text" | "timestamp";
  group: string;
  entity_id: string | null;
  status: MeasureStatus;
  /** A number, text or ISO timestamp, by value_type. null when Home Assistant has no value (never 0). */
  value: number | string | null;
  unit: string | null;
  state: string | null;
  reported_at: string | null;
}

export interface DeviceNow {
  key: string;
  name: string;
  model: string;
  kind: string;
  kind_label: string;
  card: string;
  status: DeviceStatus;
  communication: {
    source: "integration" | "report_time";
    last_at: string | null;
    age_seconds: number | null;
    consecutive_failures: number | null;
  };
  last_update: string | null;
  rated_power_w: number | null;
  measures: MeasureNow[];
}

export interface TBBNow {
  at: string;
  thresholds: { online_within_seconds: number; stale_after_seconds: number; fallback_stale_seconds: number };
  devices: DeviceNow[];
  connection: {
    state: ConnectionState;
    last_success_at: string | null;
    last_attempt_at: string | null;
    last_error: string | null;
    consecutive_failures: number;
    fast_poll_seconds: number;
  };
}

export type Range = "6h" | "24h" | "7d" | "30d";

export interface HistoryPoint { t: string; avg: number; min: number; max: number }

export interface TBBHistory {
  device: string;
  range: Range;
  start: string;
  end: string;
  samples: number;
  sample_seconds: number;
  series: Record<string, { label: string; decimals: number | null; unit: string | null; points: HistoryPoint[] }>;
}

export interface MeasureDef {
  key: string; label: string; decimals: number | null; unit_hint: string; role: string; chart: boolean; value: string; group: string;
}
export interface KindDef { key: string; label: string; card: string; measures: MeasureDef[]; defaults: Record<string, string> }
