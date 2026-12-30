export type MaintStatus = "ok" | "due_soon" | "overdue" | "unknown" | "inactive";
export type TimeUnit = "days" | "weeks" | "months" | "years";

export interface Due {
  status: MaintStatus;
  detail: string;
  due_on: string | null;
  days_left: number | null;
  due_odometer: number | null;
  distance_left: number | null;
  due_hours: number | null;
  hours_left: number | null;
  estimated_on: string | null;
  reasons: string[];
  missing: string[];
}

export interface ItemInput {
  name: string;
  notes: string;
  every_time: number | null;
  time_unit: TimeUnit;
  every_distance: number | null;
  every_hours: number | null;
  remind_days: number | null;
  remind_distance: number | null;
  remind_hours: number | null;
  baseline_on: string | null;
  baseline_odometer: number | null;
  baseline_hours: number | null;
  active: boolean;
  sort_order: number;
}

export interface MaintItem extends ItemInput {
  id: string;
  vehicle_id: string;
  last_done_on: string | null;
  last_done_odometer: number | null;
  last_done_hours: number | null;
  due: Due;
}

export interface VehicleInput {
  name: string;
  kind: string;
  year: number | null;
  make: string | null;
  model: string | null;
  identifier: string | null;
  distance_unit: "mi" | "km" | null;
  tracks_hours: boolean;
  notes: string;
  sort_order: number;
}

export interface Vehicle extends VehicleInput {
  id: string;
  odometer: number | null;
  engine_hours: number | null;
  meters_on: string | null;
  distance_per_day: number | null;
  hours_per_day: number | null;
  demo: boolean;
  status: "ok" | "due_soon" | "overdue";
  items: MaintItem[];
}

export interface Reminder {
  item_id: string;
  item: string;
  vehicle_id: string;
  vehicle: string;
  /** A general reminder (water softener, filters...), not tied to a vehicle. */
  general: boolean;
  status: MaintStatus;
  detail: string;
  message: string;
  due_on: string | null;
  days_left: number | null;
  distance_left: number | null;
  distance_unit: string | null;
  hours_left: number | null;
  estimated_on: string | null;
}

export interface MaintOverview {
  vehicles: Vehicle[];
  /** The general reminders list, null until the first reminder is added. */
  general: Vehicle | null;
  attention: Reminder[];
  next: Reminder[];
  counts: { overdue: number; due_soon: number; items: number; unknown: number };
  kinds: string[];
}

export interface ServiceEntry {
  id: string;
  vehicle_id: string;
  vehicle: string;
  performed_on: string;
  title: string;
  odometer: number | null;
  engine_hours: number | null;
  performed_by: string | null;
  cost: string | null;
  notes: string;
  items: { id: string; name: string }[];
}

/** An invoice, manual or picture. service_id null = about the vehicle itself. */
export interface MaintDocument {
  id: string;
  vehicle_id: string;
  service_id: string | null;
  name: string;
  content_type: string;
  size: number;
  created_at: string;
}
