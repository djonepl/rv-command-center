export type Key = "front" | "rear";
export type Motor = "opening" | "closing" | "stopped" | "unavailable" | "unverified" | "unknown";
export type Status = "confirmed_retracted" | "estimated_retracted" | "partial" | "extended" | "moving" | "unknown";
export type Confidence = "visual" | "estimated" | "uncertain" | "unknown";
export type Direction = "extend" | "retract";
export interface Place { x: number; y: number; width: number; reach: number; side: "down" | "up" }
export interface Profile { seconds: number; samples: number; spread_pct: number; quality: "low" | "medium" | "high" | "inconsistent" | "manual"; at: string }
export interface WizardResult { seconds: number; samples: number; spread: number; quality: Profile["quality"] }
export interface Wizard {
  id: string; step: "confirm_retracted" | "extend" | "confirm_extended" | "retract" | "review"; by: string; started_at: string;
  /** Measured so far in this step, without the run that is going on. */
  seconds: number; parts: number; running_since: string | null; problem: "wrong_direction" | "interrupted" | "not_seen" | null;
  cycles: Record<Direction, number[]>; result: Record<Direction, WizardResult | null>;
}
export interface Awning {
  key: Key; name: string; size: string; status: Status; position: number | null; confidence: Confidence; reason: string; reason_text: string;
  exposure: "safe" | "probably_in" | "out" | "unsure"; last_estimate: number | null; motor: Motor; moving_since: string | null;
  start_position: number | null; full_seconds: number | null; connection: "connected" | "unavailable" | "ha_down" | "not_found" | "not_set"; connected: boolean;
  silent_since: string | null; last_moved_at: string | null; last_direction: string | null; last_retracted_at: string | null;
  confirmed: { position: number | null; kind: string; at: string; by: string | null; holds: boolean } | null;
  calibration: { status: "none" | "partial" | "calibrated" | "inconsistent"; extend: Profile | null; retract: Profile | null };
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
  position?: number | null; as?: string; extend?: { seconds: number }; retract?: { seconds: number };
}
export interface Readiness {
  ready: boolean; required: boolean; since: string | null;
  items: { key: Key; name: string; ok: boolean; status: Status; text: string; why: string | null; confirmed_at: string | null; confirmed_by: string | null }[];
}
export type ConfirmBody = { kind: "retracted" | "extended" | "unknown" } | { kind: "custom"; position: number };
export type WizardAction = "start" | "reached" | "again" | "cycle" | "finish" | "cancel";
