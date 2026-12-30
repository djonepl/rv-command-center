import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, put } from "../../core/api";
import { useMe } from "../../core/hooks";
import { atLeast } from "../../core/types";
import type { RvInfo } from "./data";

/** Where a figure came from. Null = entered, but nobody noted the source. */
export type Source = "label" | "measured" | "published";
export type Shown = Source | "calculated" | null;

export interface TruckSpecs {
  year: number | null; manufacturer: string; model: string; trim: string;
  vin: string | null; plate: string | null; plate_state: string | null; purchased_on: string | null;
  height_in: number | null; length_in: number | null; width_in: number | null; width_mirrors_in: number | null; wheelbase_in: number | null; bed_length_in: number | null;
  engine: string; transmission: string; drivetrain: string; axle_ratio: string; rear_wheels: "single" | "dual" | null;
  fuel_gal: number | null; def_gal: number | null; tire_front: string; tire_rear: string; tire_front_psi: number | null; tire_rear_psi: number | null;
  gvwr_lb: number | null; gcwr_lb: number | null; gawr_front_lb: number | null; gawr_rear_lb: number | null; payload_lb: number | null; curb_lb: number | null;
  max_fifth_wheel_lb: number | null; hitch_make: string; hitch_model: string; hitch_rating_lb: number | null; hitch_vertical_lb: number | null; hitch_weight_lb: number | null;
  notes: string;
}
export interface RigSpecs { length_in: number | null; length_on: string | null; height_in: number | null; height_on: string | null; notes: string }
export interface Weight { lb: number; source: "measured" | "calculated" }
export interface Check {
  key: string; label: string; actual: Weight | null; limit: number | null; limit_source: Source | null; remaining: number | null; percent: number | null;
  status: "exceeded" | "close" | "ok" | "unknown"; missing: string[]; note: string | null;
}
export interface Analysis {
  total: Weight | null; truck: Weight | null; truck_only: Weight | null; pin: Weight | null; pin_pct: number | null; pin_problem: string | null; trailer: Weight | null;
  notes: string[]; checks: Check[]; count: Record<Check["status"], number>;
}
export interface WeighingInput {
  kind: "hitched" | "truck_only"; weighed_on: string; location: string;
  steer_lb: number | null; drive_lb: number | null; trailer_lb: number | null; gross_lb: number | null; truck_only_lb: number | null;
  compare_id: string | null; same_load: boolean;
  fresh_pct: number | null; gray_pct: number | null; black_pct: number | null; fuel_pct: number | null; notes: string;
}
export interface Weighing extends WeighingInput { id: string; ticket_id: string | null; analysis: Analysis }
export interface Equipment {
  rv: RvInfo;
  truck: { specs: TruckSpecs; sources: Record<string, Source>; version: number; private_hidden: boolean; photo_id: string | null; maintenance_id: string | null };
  rig: { specs: RigSpecs; version: number };
  weighings: Weighing[];
  water: { gallons: number; full_lb: number } | null;
  mileage: { vehicle_id: string; name: string; odometer: number | null; unit: "mi" | "km" | null; on: string | null } | null;
  maintenance_on: boolean;
}

/** Under "cc", so a settings change on one screen refreshes the others. */
export const EQUIPMENT_KEY = ["cc", "rig"];
export const useEquipmentSpecs = () => useQuery<Equipment>({ queryKey: EQUIPMENT_KEY, queryFn: () => api("/api/equipment"), staleTime: 60_000 });

export function useCan(role: "adult" | "admin" | "member") {
  const me = useMe().data;
  return Boolean(me && atLeast(me.role, role));
}

/** A change to the equipment, after which everything is read again. */
export function useSave<T>(fn: (v: T) => Promise<unknown>, onDone?: () => void) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSettled: () => qc.invalidateQueries({ queryKey: EQUIPMENT_KEY }),
    onSuccess: () => onDone?.(),
  });
}
export const linkMaintenance = (body: { vehicle_id?: string | null; create?: boolean }) => put("/api/equipment/truck/maintenance", body);

export const SOURCE: Record<Exclude<Shown, null>, string> = { label: "From the label", measured: "Measured", published: "Published", calculated: "Calculated" };

/** What a weighing says about the ratings, in one sentence. It never says that the rig is safe. */
export function verdict(a: Analysis): { tone: "bad" | "warn" | "plain"; title: string; text: string } {
  const { exceeded, close, ok, unknown } = a.count, checked = exceeded + close + ok;
  const list = (s: Check["status"]) => a.checks.filter((c) => c.status === s).map((c) => c.label).join(", ");
  const rest = unknown ? `${unknown} of ${checked + unknown} ratings could not be checked, because something is missing below.` : "";
  if (exceeded) return { tone: "bad", title: `Over ${exceeded === 1 ? "a rating" : `${exceeded} ratings`}: ${list("exceeded")}`, text: rest || "Every other entered rating was checked too." };
  if (!checked) return { tone: "warn", title: "No rating could be checked yet", text: "Enter the truck's ratings and the weights from a scale ticket." };
  if (close) return { tone: "warn", title: `Nearly at the limit: ${list("close")}`, text: rest || "No entered rating was exceeded at this weighing." };
  if (unknown) return { tone: "warn", title: "Not everything could be checked", text: `None of the ${checked} checked ratings was exceeded. ${rest}` };
  return { tone: "plain", title: "No entered rating was exceeded", text: "That holds for this weighing only. Weigh again after loading differently." };
}

/** The weighing of the same kind before this one. The list is newest first. */
export const before = (list: Weighing[], w: Weighing) => list.slice(list.indexOf(w) + 1).find((x) => x.kind === w.kind) ?? null;

const signed = (n: number) => `${n > 0 ? "+" : n < 0 ? "−" : "±"}${Math.abs(n).toLocaleString()}`;
export function change(now: number | null | undefined, then: number | null | undefined, metric = false): string | null {
  if (now === null || now === undefined || then === null || then === undefined) return null;
  return `${signed(Math.round((now - then) * (metric ? 0.45359237 : 1)))} ${metric ? "kg" : "lb"}`;
}

export const today = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};
/** "Dec 20, 2026", from a date without a time. */
export const day = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString(undefined, { year: "numeric", month: "short", day: "numeric" });
