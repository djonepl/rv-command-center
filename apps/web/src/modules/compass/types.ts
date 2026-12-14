export type Installed = "installed" | "not_installed" | "unverified";
export type HealthStatus = "healthy" | "degraded" | "disconnected" | "auth_problem" | "ha_unavailable" | "not_configured";
export type TankType = "fresh" | "grey" | "black";

export interface Pending {
  action: "on" | "off";
  brightness_pct: number | null;
  sent_at: string;
  status: "sent" | "unconfirmed" | "failed";
  error: string | null;
}

export interface DeviceNow {
  key: string;
  kind: string;
  kind_label: string;
  submodule: string;
  name: string;
  room: string;
  icon: string;
  order: number;
  installed: Installed;
  enabled: boolean;
  dashboard: boolean;
  floorplan: { x: number; y: number } | null;
  entity_id: string;
  found: boolean;
  available: boolean;
  state: string | null;
  unit: string | null;
  last_changed: string | null;
  reported_at: string | null;
  controls: string[];
  raw_diagnostics: Record<string, unknown> | null;
  visible: boolean;
  can_control: boolean;
  control_blocked: { code: string; message: string } | null;
  control_role: string;
  pending: Pending | null;
  // lights, switches, binary sensors
  is_on?: boolean | null;
  // dimmable lights
  brightness_pct?: number | null;
  last_brightness_pct?: number | null;
  effect?: string | null;
  effect_list?: string[];
  // sensors
  value?: number | null;
  // tanks
  tank_type?: TankType;
  fill_label?: string | null;
  level?: "ok" | "low" | "approaching" | "full" | null;
  severity?: "warning" | "critical" | null;
  capacity_gal?: number | null;
  estimated_gal?: number | null;
  thresholds?: { low_pct: number | null; approaching_pct: number | null; full_pct: number | null };
}

export interface GatewayValue {
  label: string;
  entity_id: string | null;
  value: boolean | number | string | null;
  available: boolean;
  found: boolean;
  state: string | null;
  reported_at: string | null;
}

export interface Health {
  status: HealthStatus;
  label: string;
  detail: string | null;
  values: Record<string, GatewayValue>;
  data_healthy_attributes: Record<string, unknown>;
  in_motion_lockout: boolean | null;
}

export interface CompassNow {
  at: string;
  health: Health;
  connection: {
    state: string;
    last_success_at: string | null;
    last_error: string | null;
    live: { state: string; since: string | null; last_event_at: string | null; last_error: string | null };
  };
  submodules: Record<string, { label: string; enabled: boolean }>;
  devices: DeviceNow[];
  require_healthy_gateway: boolean;
}

export interface KindDef {
  key: string;
  label: string;
  submodule: string;
  submodule_label: string;
  domain: string;
  controls: string[];
  icon: string;
  default_control_role: string;
  hide_when_unavailable: boolean;
}

export interface KindsInfo {
  kinds: KindDef[];
  submodules: Record<string, string>;
  roles: string[];
  tank_types: TankType[];
  gateway: Record<string, { label: string; domain: string }>;
  default_devices: Record<string, unknown>[];
  default_gateway: Record<string, string>;
}
