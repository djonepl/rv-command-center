export type MeasureStatus = "ok" | "stale" | "unavailable" | "not_found" | "not_configured";
export type DeviceStatus = "online" | "partial" | "stale" | "offline" | "disconnected";
export type ConnectionState = "not_set_up" | "connecting" | "connected" | "stale" | "error" | "disabled";

export interface MeasureNow {
  key: string;
  label: string;
  decimals: number | null;
  role: "live" | "rating";
  chart: boolean;
  entity_id: string | null;
  status: MeasureStatus;
  value: number | null;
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
  status: DeviceStatus;
  last_update: string | null;
  measures: MeasureNow[];
}

export interface TBBNow {
  at: string;
  stale_seconds: number;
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

export interface MeasureDef { key: string; label: string; decimals: number | null; unit_hint: string; role: string; chart: boolean }
export interface KindDef { key: string; label: string; measures: MeasureDef[]; defaults: Record<string, string> }
