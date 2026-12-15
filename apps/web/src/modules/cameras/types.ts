export type CaptureStatus = "requesting" | "waiting" | "timed_out_checking" | "syncing" | "confirmed" | "awaiting_snapshot" | "no_new_image" | "rejected" | null;

export interface CameraNow {
  key: string;
  entity_id: string;
  name: string;
  order: number;
  dashboard: boolean;
  source: "configured" | "discovered";
  present: boolean;
  available: boolean;
  ha_state: string | null;
  battery: string | null;
  battery_low: boolean;
  wifi_strength: number | null;
  sync_signal_strength: number | null;
  temperature_f: number | null;
  temperature_c: number | null;
  motion_enabled: boolean | null;
  motion_detected: boolean | null;
  thumbnail_at: string | null;
  metadata_updated_at: string | null;
  image: {
    available: boolean; version: string | null; width: number | null; height: number | null;
    thumbnail_at: string | null; retrieved_at: string | null; changed_at: string | null;
    /** "thumbnail": taken_at is when the picture was taken. "received": only when it arrived is known. */
    time_source: "thumbnail" | "received" | null; taken_at: string | null;
    last_error: string | null; last_error_at: string | null;
  };
  capture: {
    status: CaptureStatus; pending: boolean; requested_at: string | null; finished_at: string | null; message: string | null;
    detail: string | null; confirmed_at: string | null;
    can_capture: boolean; blocked_reason: string | null; retry_after: number | null;
  };
  floorplan: { x: number; y: number } | null;
  diagnostics: {
    battery_voltage_raw: number | null; battery_level_raw: number | null; temperature_calibrated: number | null;
    firmware: string | null; sync_module: string | null; last_record: string | null; recent_clips: number | null;
    brand: string | null; entity_id: string; ha_state: string | null; ha_last_changed: string | null;
  };
}

export interface SyncModuleNow {
  present: boolean;
  configured: boolean;
  entity_id: string | null;
  connectivity: string;
  armed: boolean | null;
  state: string | null;
  name: string | null;
  firmware: string | null;
  local_storage: boolean | null;
  metadata_updated_at: string | null;
}

export interface CamerasNow {
  at: string;
  cameras: CameraNow[];
  sync_module: SyncModuleNow;
  summary: { cameras: number; low_battery: number; unavailable: number; connectivity: string; armed: boolean | null };
  ha: { state: string; live: string };
  settings: { check_seconds: number; capture_timeout_seconds: number; capture_min_interval_seconds: number; capture_enabled: boolean };
  floorplan: { width: number; height: number; version: number } | null;
  capture_all_running: boolean;
}
