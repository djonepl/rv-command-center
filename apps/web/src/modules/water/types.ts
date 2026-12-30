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

export interface Fill {
  id: string;
  status: "active" | "done" | "cancelled" | "suggested" | "dismissed";
  source: "manual" | "detected" | "classified";
  started_at: string;
  ended_at: string | null;
  ended_by: "person" | "idle" | null;
  start_pct: number | null;
  end_pct: number | null;
  target_pct: number | null;
  /** Instead of target_pct. */
  target_gallons: number | null;
  start_from: "sensor" | "person" | null;
  est_end_pct: number | null;
  capacity_gal: number | null;
  gallons: number;
  recovered_gallons: number;
  estimated: boolean;
  duration_seconds: number | null;
  flow_seconds: number;
  avg_gpm: number | null;
  peak_gpm: number;
  sessions: number;
}
export type Confidence = "high" | "medium" | "low";
export type FillPhase = "waiting" | "running" | "stopped" | "reached" | "over" | "no_contact";
export interface ActiveFill extends Fill {
  phase: FillPhase;
  paused_at: string | null;
  flow_avg_gpm: number | null;
  /** The working estimate. low/high are what the sensor allows. */
  est_pct: number | null;
  planned_gal: number | null;
  remaining_gal: number | null;
  progress_pct: number | null;
  done_at: string | null;
  mismatch: "sensor_ahead" | "sensor_behind" | null;
  confidence: Confidence;
  tank_pct: number | null;
  capacity_from: string | null;
  elapsed_seconds: number;
  flow_gpm: number | null;
  /** The estimated level lies between these. Equal once the sensor stepped during the fill (precise). */
  low_pct: number | null;
  high_pct: number | null;
  precise: boolean;
  remaining_low_gal: number | null;
  remaining_high_gal: number | null;
  eta_seconds: number | null;
  target_reached: boolean;
  may_be_full: boolean;
}

export interface Breakdown { gallons: number | null; estimated: number; fill_gallons: number | null; direct_gallons: number | null; unclassified_gallons: number | null }
export interface Fresh {
  gallons: number | null; low_gallons: number | null; high_gallons: number | null; pct: number | null; confidence: Confidence | null;
  since: string | null; since_kind: "sensor" | "fill" | null; per_day: number | null; per_day_from_days: number; days_left: number | null;
  on_city_water: boolean; last_fill: { ended_at: string; gallons: number; estimated: boolean } | null;
}
export type PlaceWater = StayWater & { id: string; name: string };

export interface StayWater {
  from: string; to: string; days: number; partial: boolean; current: boolean;
  gallons: number; estimated: number; fill_gallons: number; direct_gallons: number; fills: number;
  per_day: number | null; highest_day: { day: string; gallons: number } | null;
  sessions: number; peak_gpm: number | null; longest_seconds: number | null; longest_gallons: number | null; uncertain: number;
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
  totals: { today: DayTotal & { fill_gallons: number | null; direct_gallons: number | null }; yesterday: DayTotal; avg_7d: Average; avg_30d: Average; month: number; year: number; lifetime: number; estimated: { month: number; year: number; lifetime: number } } | null;
  tank: { name: string; pct: number | null; capacity_gal: number | null; capacity_from: "water" | "tank" | "rv_info" | null; target_pct: number };
  alerts_paused_until: string | null;
  fill: ActiveFill | null;
  suggested_fill: Fill | null;
  breakdown: Record<"today" | "month" | "year" | "lifetime", Breakdown> | null;
  fresh: Fresh | null;
  stay: { name: string; since: string; basis: "arrival" | "check_in"; gallons: number; fill_gallons: number; direct_gallons: number; unclassified_gallons: number; estimated: number; uncertain: number; from_tracking: boolean } | null;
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
  last_contact: string | null;
  battery: number | null;
  accounting: {
    confirmed: number; estimated: number; counter_rise: number | null; difference: number | null; breaks: number;
    reconciled_at: string | null; reconciled_gallons: number | null; sessions_checked: number; sessions_differ: number;
  } | null;
  events: { at: string; kind: string; detail: Record<string, unknown> }[];
}

export interface Comparison { unit: "day" | "week" | "month"; current: number; before_same: number | null; before: number | null }
export interface WaterAnalytics {
  tracking_since: string | null;
  days: number; from: string; to: string; timezone: string; with_fills: boolean;
  /** weekday 0 = Sunday. An hour of the week that was never read is not in the list. */
  heatmap: { weekday: number; hour: number; gallons: number; samples: number }[];
  compare: Comparison[];
  daily: { day: string; gallons: number | null; full: boolean; avg_7d: number | null; avg_30d: number | null }[];
  avg_7d: Average; avg_30d: Average;
  categories: { category: string; gallons: number }[];
  highest_day: { day: string; gallons: number } | null;
  sessions: { count: number; avg_gallons: number | null; avg_seconds: number | null };
  per_day: { gallons: number | null; days: number; left_out: number };
  per_person: number | null; people: number | null; people_from: "setting" | "family" | null;
  display: Display;
}
