export type Key = "front" | "rear";
export type Motor = "opening" | "closing" | "stopped" | "unavailable" | "unverified" | "unknown";
export type Status = "confirmed_retracted" | "estimated_retracted" | "partial" | "extended" | "moving" | "unknown";
export type Confidence = "visual" | "estimated" | "uncertain" | "unknown";
export type Direction = "extend" | "retract";
export interface Place { x: number; y: number; width: number; reach: number; side: "down" | "up" }
export type Quality = "none" | "low" | "medium" | "high" | "inconsistent" | "manual";
export type Consistency = "unknown" | "good" | "fair" | "poor";
export type Method = "single" | "average" | "median";
/** A travel time that is or was in use. Sessions and method are missing on those saved before 0.51.0. */
export interface Profile {
  seconds: number; samples: number; spread_pct: number; quality: Quality; consistency: Consistency; method?: Method | null; sessions?: number | null; at: string;
}
/** What the measurements of all sessions say together. */
export interface Combined {
  seconds: number | null; samples: number; spread_pct: number; quality: Quality; consistency: Consistency; method: Method | null; sessions: number; review: number;
  first_pct: number | null; // how much longer the first run after a rest took than the repeated ones
}
export type Flag = "excluded" | "superseded" | "interrupted" | "after_rest" | "outlier" | "disagree";
export interface Cycle {
  id: string; session: string; direction: Direction; seconds: number; parts: number; continuous: boolean; choice: "auto" | "use" | "exclude";
  used: boolean; in_use: boolean; flags: Flag[]; diff_pct: number | null; at: string; by: string | null;
  first: boolean; rest_minutes: number | null; // first: the motor had rested before it. null: not known
}
/** The latest runs over the whole travel against the times in use. change_pct: two or more in a row differ the same way, above 0: slower. */
export interface Speed { change_pct: number | null; count: number; widened_pct: number | null }
export interface Calibrations {
  speed: Speed & { runs: { at: string; direction: Direction; seconds: number; confirmed: boolean; change_pct: number }[] };
  cycles: Cycle[]; combined: Record<Direction, Combined & { in_use: Profile | null; differs: boolean }>;
  profiles: (Profile & { id: string; direction: Direction; active: boolean; by: string | null; change_pct: number | null; replaced: boolean })[];
}
/** What RVCC estimated against what somebody saw. Errors in points of the full travel, above 0: further in than estimated. */
export interface Figures { count: number; bias: number | null; typical: number | null; worst: number | null; within: number }
export interface Accuracy {
  items: { at: string; by: string | null; seen: number; exact: boolean; said: number | null; estimate: number; error: number; margin: number; movements: number;
    seconds: Record<Direction, number>; note: "calibration" | "at_end" | null }[];
  all: Figures; extend: Figures; retract: Figures; both: Figures; not_seen: number; scale: number;
  travel: Record<Direction, { points: number; needed: number; result: "too_few" | "even" | "uneven"; bulge: number | null }>;
}
export interface Wizard {
  id: string; step: "confirm_retracted" | "extend" | "confirm_extended" | "retract" | "review"; by: string; started_at: string;
  /** Measured so far in this step, without the run that is going on. */
  seconds: number; parts: number; running_since: string | null; problem: "wrong_direction" | "interrupted" | "not_seen" | null;
  cycles: Record<Direction, number[]>; result: Record<Direction, Combined | null>;
  /** This calibration without the earlier ones. replace: it is good enough to take their place. */
  alone: Record<Direction, { seconds: number; samples: number; valid: boolean; change_pct: number | null; differs: boolean } | null>; replace: boolean;
}
export interface Awning {
  key: Key; name: string; size: string; status: Status; position: number | null; confidence: Confidence; reason: string; reason_text: string;
  /** How far off the position may be, in points either way. may_be_in: fully retracted is within that range. */
  error: number | null; may_be_in: boolean;
  /** Still running although the estimate has reached the end. doubtful: retracted by the estimate, but it has been slower than calibrated. */
  past_end: boolean; doubtful: boolean;
  exposure: "safe" | "probably_in" | "out" | "unsure"; last_estimate: number | null; motor: Motor; moving_since: string | null;
  start_position: number | null; full_seconds: number | null; connection: "connected" | "unavailable" | "ha_down" | "not_found" | "not_set"; connected: boolean;
  silent_since: string | null; last_moved_at: string | null; last_direction: string | null; last_retracted_at: string | null;
  confirmed: { position: number | null; kind: string; at: string; by: string | null; holds: boolean } | null;
  calibration: { status: "none" | "partial" | "calibrated" | "inconsistent"; extend: Profile | null; retract: Profile | null; measured: number; review: number; update: boolean; speed: Speed };
  hardware_position: number | null; raw_status: string | null; control_disabled: boolean | null; entity_id: string; place: Place; wizard: Wizard | null;
}
export interface AwningWeather {
  on: boolean; known: boolean; problem: "off" | "none" | "old" | "simulated" | "no_forecast" | "no_alerts" | null; level: number;
  wind_mph: number | null; gust_mph: number | null; next_gust_mph: number | null; next_gust_at: string | null; observed_at: string | null;
  warning: { severity: string; title: string; text: string; awnings: Key[]; when: "now" | "forecast" } | null;
  reasons: { text: string }[]; lookahead_hours: number;
  limits: { wind_advisory: number; gust_advisory: number; high_wind: number; severe_wind: number };
}
export interface AwningsNow {
  at: string; connection: string; timezone: string; show_on_plan: boolean; awnings: Awning[]; weather: AwningWeather;
  controls: { enabled: boolean; phase: number; text: string };
}
export interface HistoryItem {
  id: string; at: string; type: string; awning: Key | null; by?: string | null; text?: string; title?: string; severity?: string;
  direction?: Direction; seconds?: number | null; from?: number | null; to?: number | null; confidence?: Confidence; complete?: boolean;
  position?: number | null; as?: string; estimate?: number; extend?: { seconds: number }; retract?: { seconds: number }; replaced?: boolean;
}
export interface Readiness {
  ready: boolean; required: boolean; since: string | null;
  items: { key: Key; name: string; ok: boolean; status: Status; text: string; why: string | null; confirmed_at: string | null; confirmed_by: string | null }[];
}
export type ConfirmBody = { kind: "retracted" | "extended" | "unknown" } | { kind: "custom"; position: number };
export type WizardAction = "start" | "reached" | "again" | "cycle" | "finish" | "cancel";

/** The supervised controls. Practice with simulated awnings only. */
export interface ControlState {
  real_enabled: boolean; gates: { id: string; text: string; ok: boolean }[]; practice: boolean;
  awnings: { key: Key; position: number; motor: Motor; armed: boolean }[];
  phase: "idle" | "starting" | "moving" | "stopping" | "fault"; armed_seconds: number;
  press: { id: string; awning: Key; mine: boolean; seconds: number; end: string | null; end_text: string | null } | null;
  scenario: string; scenarios: { id: string; text: string }[]; lease_seconds: number; limit_seconds: number;
}
export interface CommandItem {
  id: string; at: string; awning: Key | "both"; action: "arm" | "retract" | "stop"; outcome: string; outcome_text: string | null; by: string | null;
  practice: boolean | null; seconds: number | null; stop_confirmed: boolean | null; why: string | null;
}

/** One run with what the controller reported about the motor's load. Pairs are [seconds since the start, value]. */
export interface LoadRun {
  id: string; at: string; direction: Direction; seconds: number; ended_by: string; rested_s: number | null; gap_s: number | null; silence_s: number | null;
  faults: number[]; amps: [number, number | null][]; volts: [number | null, number][];
  usual: number | null; peak: number | null; end: number | null; end_before_s: number | null; volts_range: [number, number] | null;
  rise: boolean | null; // null: cannot be told
  went_on_after_s: number | null; // the switch was let go in between
}
export interface LoadSummary {
  runs: number; interrupted: number; interrupted_rise: number; others: number; others_rise: number; usual: number | null; before: number | null; change: number | null;
}
export interface Loads { items: LoadRun[]; summary: Record<Direction, LoadSummary>; rise_factor: number }
