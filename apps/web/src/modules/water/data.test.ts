import { describe, expect, it } from "vitest";
import { flowText, gal, gpm, lasted, niceMax, tick, title, todayGallons } from "./data";
import type { WaterNow, WaterPoint } from "./types";

const now = (x: Partial<WaterNow>) => ({ pending_gallons: 0, current: null, flow_gpm: 0, running: false, totals: null, ...x }) as WaterNow;
const today = (gallons: number | null) => ({ today: { day: "2026-12-29", gallons, late_gallons: 0 } }) as WaterNow["totals"];

describe("water numbers", () => {
  it("never shows a missing value as zero", () => {
    expect([gal(null), gpm(undefined), lasted(null)]).toEqual(["—", "—", "—"]);
    expect([gal(0), gal(12.34), gal(1234.5), gal(9.96, false)]).toEqual(["0.0 gal", "12.3 gal", "1,235 gal", "10.0"]);
    expect(todayGallons(now({}))).toBeNull();
    expect(todayGallons(now({ totals: today(null) }))).toBeNull();
  });
  it("adds running water to today until the counter has it", () => {
    expect(todayGallons(now({ totals: today(10), pending_gallons: 2.5 }))).toBe(12.5);
    expect(todayGallons(now({ totals: today(null), pending_gallons: 2.5 }))).toBe(2.5);
  });
  it("does not call an unknown flow off", () => {
    expect(flowText(now({}))).toBe("No water running");
    expect(flowText(now({ flow_gpm: null }))).toBe("Flow unknown");
    expect(flowText(now({ flow_gpm: null, current: {} as WaterNow["current"] }))).toBe("Contact lost while running");
  });
  it("writes durations", () => {
    expect([lasted(45), lasted(200), lasted(620), lasted(4320)]).toEqual(["45 s", "3 min 20 s", "10 min", "1 h 12 min"]);
  });
  it("labels hours in the RV's zone and days without shifting them", () => {
    const p = (at: string) => ({ at }) as WaterPoint;
    expect(tick(p("2026-12-29T20:00:00Z"), "hour", "America/Chicago")).toBe("2 PM");
    expect(tick(p("2026-12-01"), "day", "Asia/Tokyo")).toBe("Dec 1");
    expect(title(p("2026-12-01"), "month", "UTC")).toBe("December 2026");
  });
  it("rounds the axis up", () => {
    expect([0, 0.7, 13, 38, 75, 100].map(niceMax)).toEqual([1, 0.8, 15, 40, 80, 100]);
  });
});
