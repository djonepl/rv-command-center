export type Severity = "info" | "warning" | "critical";
export type DeliveryStatus = "queued" | "sending" | "accepted" | "failed" | "cancelled" | "expired" | "skipped";
export type DeliveryKind = "alert" | "repeat" | "recovery" | "manual" | "test";

export interface Delivery {
  id: string;
  kind: DeliveryKind;
  destination_key: string;
  destination_name: string;
  alert_id: string | null;
  alert_key: string | null;
  severity: Severity;
  module: string | null;
  message: string;
  priority: number;
  status: DeliveryStatus;
  detail: string | null;
  created_at: string;
  sent_at: string | null;
  finished_at: string | null;
}

/** One line of the speaker log: something that was played. */
export interface SpokenItem extends Delivery {
  played_at: string;
  alert_title: string | null;
  alert_cleared_at: string | null;
}

export interface SpokenLog {
  items: SpokenItem[];
  keep_days: number;
  can_repeat: boolean;
}

export interface DestinationNow {
  key: string;
  name: string;
  type: string;
  enabled: boolean;
  media_player: string;
  media_player_name: string | null;
  media_player_state: string | null;
  tts_entity: string;
  volume: number | null;
  severities: Severity[];
  modules: string[];
  quiet_hours: string | null;
  announce_recovery: boolean;
  repeat: { minutes: number; max: number } | null;
  busy: boolean;
  problem: string | null;
}

export interface AnnouncementsStatus {
  destinations: DestinationNow[];
  queue: Delivery[];
  ha: string;
  can_announce: boolean;
  can_test: boolean;
  accepted_note: string;
}

/** One destination as stored in the module settings. */
export interface DestinationConfig {
  key: string;
  name: string;
  type: "ha_media_player";
  enabled: boolean;
  media_player: string;
  tts_entity: string;
  language: string | null;
  media_content_type: "music" | "audio/mpeg";
  volume: number | null;
  severities: Severity[];
  modules: string[];
  quiet_hours: boolean;
  quiet_start: string;
  quiet_end: string;
  quiet_allow: "critical" | "none";
  cooldown_minutes: number;
  announce_recovery: boolean;
  repeat_critical: boolean;
  repeat_minutes: number;
  repeat_max: number;
  message_template: string | null;
}
