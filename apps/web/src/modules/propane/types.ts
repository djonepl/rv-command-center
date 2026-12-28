export type Level = "normal" | "warning" | "critical" | "offline";
export type Availability = "ok" | "stale" | "unavailable" | "not_found";

export interface TankNow {
  key: string;
  location: string;
  name: string;
  capacity_lb: number;
  percent: number | null;
  remaining_lb: number | null;
  percent_source: "homeassistant" | "calculated" | "last_known" | null;
  height_in: number | null;
  temp_c: number | null;
  battery_pct: number | null;
  quality_pct: number | null;
  availability: Availability;
  is_current: boolean;
  reported_at: string | null;
  age_seconds: number | null;
  level_status: Level;
  battery_status: Level | null;
  quality_status: Level | null;
  status: Level;
  /** Where the percent shows on the RV floorplan (shared with Compass Connect), in %. */
  floorplan?: { x: number; y: number } | null;
}

export interface Combined {
  capacity_lb: number;
  remaining_lb: number | null;
  percent: number | null;
  complete: boolean;
  missing: string[];
  stale: string[];
  status: Level;
}

export interface PropaneNow {
  tanks: TankNow[];
  spares: SpareNow[];
  combined: Combined;
  at: string;
  thresholds: { low_pct: number; critical_pct: number; battery_low_pct: number; battery_critical_pct: number; quality_poor_pct: number; stale_minutes: number };
  estimate: { avg_lb_per_day: number | null; forecast_ok: boolean; reason: string | null; days_remaining: number | null };
  homeassistant_enabled: boolean;
}

export type Range = "24h" | "7d" | "30d" | "90d";

export interface SeriesPoint { t: string; percent?: number; lb?: number; temp_c?: number; battery?: number; quality?: number }

export interface PropaneHistory {
  range: Range;
  start: string;
  end: string;
  tanks: { key: string; location: string; name: string; capacity_lb: number }[];
  series: Record<string, SeriesPoint[]>;
  combined: { t: string; lb: number; percent: number }[];
  daily: { date: string; lb: number; refill: boolean }[];
  refills: { tank: string; location: string; at: string; from_pct: number; to_pct: number }[];
  estimate: { avg_lb_per_day: number | null; forecast_ok: boolean; reason: string | null; span_days: number; used_lb: number };
}

export interface EntityDiag {
  measure: string;
  entity_id: string | null;
  found: boolean;
  available: boolean;
  value?: number | null;
  state?: string | null;
  unit?: string | null;
  friendly_name?: string | null;
  last_changed?: string | null;
  last_updated?: string | null;
  last_reported?: string | null;
  reported_at?: string | null;
}

export interface Diagnostics {
  tanks: { key: string; name: string; samples: number; history_since: string | null; entities: EntityDiag[] }[];
}

export type SpareStateValue = "full" | "partial" | "empty";

/** A tank without a sensor: its state is what somebody last entered (null: nothing yet). */
export interface SpareNow {
  key: string;
  location: string;
  name: string;
  capacity_lb: number;
  state: SpareStateValue | null;
  since: string | null;
  last_refill: string | null;
}

export interface Refill {
  id: string;
  tank_key: string;
  location: string;
  tank: string;
  filled_on: string;
  gallons: number | null;
  cost: number | null;
  per_gallon: number | null;
  place: string;
  notes: string;
}

/** A refill a sensor saw that nobody logged yet. Gallons are estimated from the rise. */
export interface UnloggedRefill { tank_key: string; location: string; on: string; from_pct: number; to_pct: number; gallons: number }

export interface RefillLog {
  refills: Refill[];
  unlogged: UnloggedRefill[];
  year: { year: number; count: number; cost: number | null; gallons: number | null; per_gallon: number | null };
}
