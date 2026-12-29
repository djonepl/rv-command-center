export type WaterStatus = "online" | "quiet" | "unavailable" | "problem" | "not_set" | "not_found" | "disconnected";

export type Basis = "counter" | "meter" | "estimate";
export interface Display { unit: "gal" | "L"; decimals: number; flow_decimals: number }

export interface WaterSession {
  id: string;
  started_at: string;
  ended_at: string | null;
  start_known: boolean;
  end_known: boolean;
  gallons: number | null;
  /** counter: confirmed. meter: the meter's own session reading. estimate: worked out from the flow. */
  basis: Basis;
  peak_gpm: number | null;
  duration_seconds: number | null;
  flow_seconds: number;
  avg_gpm: number | null;
  /** Why there is no average, or "approximate". */
  avg_note: "running" | "no_gallons" | "too_short" | "time_unsure" | "approximate" | null;
  meter_gallons: number | null;
  flow_gallons: number | null;
  check: "agrees" | "differs" | null;
  category: string;
  classified: boolean;
  note: string;
}

export interface DayTotal { day: string; gallons: number | null; late_gallons: number; estimated: number }
export interface Average { gallons: number | null; days: number }

export interface WaterNow {
  at: string;
  name: string;
  timezone: string;
  status: WaterStatus;
  connection: string;
  last_update: string | null;
  flow_gpm: number | null;
  flow_stale: boolean;
  running: boolean;
  battery_pct: number | null;
  battery_low: boolean;
  current: { started_at: string; start_known: boolean; gallons: number; basis: Basis; peak_gpm: number; in_contact: boolean } | null;
  last_session: WaterSession | null;
  /** Water the meter's counter does not show yet. Already included in every total here. */
  estimated_gallons: number;
  display: Display;
  tracking_since: string | null;
  totals: { today: DayTotal; yesterday: DayTotal; avg_7d: Average; avg_30d: Average; month: number; year: number; lifetime: number; estimated: { month: number; year: number; lifetime: number } } | null;
  stay: { name: string; since: string; basis: "arrival" | "check_in"; gallons: number; estimated: number; uncertain: number; from_tracking: boolean } | null;
}

export type Unit = "hour" | "day" | "week" | "month";
export interface WaterPoint {
  at: string;
  /** null: the meter was not being read then. */
  gallons: number | null;
  late_gallons: number;
  estimated_gallons: number;
  peak_gpm: number | null;
  per_day?: number | null;
  coverage: number;
  before_tracking: boolean;
}
export interface WaterHistory {
  unit: Unit;
  timezone: string;
  tracking_since: string | null;
  points: WaterPoint[];
  records: { sessions: number; peak: WaterSession | null; longest: WaterSession | null; largest: WaterSession | null } | null;
}

export interface WaterDiagnostics {
  entities: { measure: string; label: string; entity_id: string | null; state: string | null; unit: string | null; problem: string | null; value: number | null; reported_at: string | null }[];
  counter: number | null;
  events: { at: string; kind: string; detail: Record<string, unknown> }[];
}
