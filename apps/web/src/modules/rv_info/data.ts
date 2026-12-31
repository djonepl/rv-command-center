import { useQuery } from "@tanstack/react-query";
import { api } from "../../core/api";
import { useModules } from "../../core/hooks";
import type { Units } from "../control_center/format";

/** Inches, pounds and US gallons, as on the RV's own labels. Null = not filled in. */
export interface RvInfo {
  name: string;
  show_on_dashboard: boolean;
  height_in: number | null;
  height_measured: boolean;
  length_in: number | null;
  width_in: number | null;
  interior_height_in: number | null;
  dry_weight_lb: number | null;
  pin_weight_lb: number | null;
  gvwr_lb: number | null;
  axle_rating_lb: number | null;
  ratings_from_label: boolean;
  fresh_gal: number | null;
  gray_gal: number | null;
  black_gal: number | null;
  propane: string;
  slideouts: number | null;
  sleeps: number | null;
  notes: string;
  tire_make: string;
  tire_model: string;
  tire_size: string;
  tire_load_range: string;
  tire_load_index: string;
  tire_speed_rating: string;
  tire_max_load_lb: number | null;
  tire_max_psi: number | null;
  tire_psi: number | null;
  /** False = the recommended pressure still has to be checked. */
  tire_psi_verified: boolean;
  tire_count: number | null;
  tire_wheel_in: number | null;
}

/** Under "cc", so a settings change on one screen refreshes the others. */
export const RV_INFO_KEY = ["cc", "rv-info"];

export function useRvInfo() {
  const on = useModules().data?.find((m) => m.id === "rv_info")?.enabled ?? false;
  const q = useQuery<RvInfo>({ queryKey: RV_INFO_KEY, queryFn: () => api("/api/rv-info"), staleTime: 60_000, enabled: on });
  return { ...q, data: on ? q.data : undefined };
}

const trim = (n: number) => String(Math.round(n * 10) / 10);

/** 161 -> 13′ 5″ (or 4.09 m). A size is rounded up, so a height never reads lower than it is. */
export function size(inches: number | null | undefined, units: Units): string {
  if (inches === null || inches === undefined) return "—";
  if (units === "metric") return `${(Math.ceil(Number((inches * 2.54).toFixed(4))) / 100).toFixed(2)} m`;
  const [ft, rest] = toFeet(Math.ceil(Number((inches * 10).toFixed(4))) / 10);
  return `${ft}′ ${trim(rest)}″`;
}

export function weight(lb: number | null | undefined, units: Units): string {
  if (lb === null || lb === undefined) return "—";
  return units === "metric" ? `${Math.round(lb * 0.45359237).toLocaleString()} kg` : `${Math.round(lb).toLocaleString()} lb`;
}

export function volume(gal: number | null | undefined, units: Units): string {
  if (gal === null || gal === undefined) return "—";
  return units === "metric" ? `${Math.round(gal * 3.785412)} L` : `${trim(gal)} gal`;
}

/** Inches as whole feet and the inches left over. */
export function toFeet(inches: number): [number, number] {
  const ft = Math.floor(inches / 12);
  return [ft, Math.round((inches - ft * 12) * 100) / 100];
}

/** What was typed in the feet and inches boxes, in inches. Both empty = null; not a number = NaN. */
export function fromFeet(ft: string, inches: string): number | null {
  if (!ft.trim() && !inches.trim()) return null;
  return Number(ft || 0) * 12 + Number(inches || 0);
}
