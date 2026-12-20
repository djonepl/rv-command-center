export type Operator = "above" | "below" | "equals" | "not_equals" | "unavailable";
export type Severity = "info" | "warning" | "critical";
export type HS = [number, number];

export interface Trigger {
  type: "entity" | "sun" | "time" | "alert";
  entity_id: string;
  operator: Operator;
  value: string;
  for_seconds: number;
  event: "sunset" | "sunrise";
  offset_minutes: number;
  at: string;
  days: number[];
  severity: Severity;
  modules: string[];
}

export interface Condition {
  type: "dark" | "light" | "time" | "entity";
  sunset_offset_minutes: number;
  sunrise_offset_minutes: number;
  start: string;
  end: string;
  days: number[];
  entity_id: string;
  operator: Operator;
  value: string;
}

export interface Action {
  type: "light" | "flash" | "scene" | "switch" | "announce" | "script" | "delay";
  device: string;
  on: boolean;
  brightness_pct: number | null;
  hs_color: HS | null;
  color_temp_kelvin: number | null;
  times: number;
  seconds: number;
  until_end: boolean;
  scene: string;
  entity_id: string;
  message: string;
  destinations: string[];
  delay_seconds: number;
}

export interface AutomationInput {
  name: string;
  enabled: boolean;
  triggers: Trigger[];
  conditions: Condition[];
  actions: Action[];
  end: "nothing" | "restore" | "actions";
  end_actions: Action[];
  end_after_minutes: number | null;
  cooldown_seconds: number;
}

export interface Automation extends AutomationInput {
  id: string;
  position: number;
  active: boolean;
  active_since: string | null;
  ends_at: string | null;
  last_fired_at: string | null;
  last_ended_at: string | null;
  last_result: string | null;
}

export interface SensorOption { key: string; name: string; room: string; device_type: string; role: "contact" | "leak" | "temperature" | "humidity"; entity_id: string }
export interface LightOption {
  key: string; name: string; room: string; kind: string; dimmable: boolean; color: boolean; white: boolean;
  min_kelvin: number | null; max_kelvin: number | null; is_on: boolean | null; can_control: boolean; blocked: string | null;
}
export interface SceneLight { device: string; on: boolean; brightness_pct: number | null; hs_color: HS | null; color_temp_kelvin: number | null }
export interface Scene { key: string; name: string; icon: string; order: number; actions: SceneLight[] }
export interface Preset { key: string; name: string; kelvin: number | null; hs: HS | null; brightness_pct: number | null; favorite: boolean }
export interface SunInfo { known: boolean; timezone: string; sunrise?: string | null; sunset?: string | null; dark?: boolean; now?: string }

export interface Options {
  sensors: SensorOption[];
  lights: LightOption[];
  scenes: Scene[];
  speakers: { key: string; name: string; enabled: boolean }[];
  presets: Preset[];
  sun: SunInfo;
}
