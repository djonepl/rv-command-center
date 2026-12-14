export interface HAStatus {
  state: "not_set_up" | "connecting" | "connected" | "stale" | "error" | "disabled";
  url: string;
  token_set: boolean;
  poll_seconds: number;
  fast_poll_seconds: number;
  watched_entities: number;
  timeout_seconds: number;
  last_success_at: string | null;
  last_attempt_at: string | null;
  last_error: string | null;
  last_error_at: string | null;
  consecutive_failures: number;
  entity_count: number;
  ha_version: string | null;
  location_name: string | null;
}

export interface HAEntity {
  entity_id: string;
  domain: string;
  name: string | null;
  state: string | null;
  unit: string | null;
  device_class: string | null;
  state_class: string | null;
  available: boolean;
  present: boolean;
  last_changed: string | null;
  last_updated: string | null;
  last_reported: string | null;
}

export interface EntityList {
  total: number;
  items: HAEntity[];
  domains: string[];
  device_classes: string[];
  units: string[];
}
