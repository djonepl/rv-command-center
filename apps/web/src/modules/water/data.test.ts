import { describe, expect, it } from "vitest";
import { change, neededGallons, planBody, clockHour, estimatedNote, fillLeft, fillLevel, flowText, fmt, lasted, niceMax, tick, title } from "./data";
import type { ActiveFill, WaterNow, WaterPoint } from "./types";

const now = (x: Partial<WaterNow>) => ({ estimated_gallons: 0, current: null, flow_gpm: 0, running: false, totals: null, ...x }) as WaterNow;

describe("water numbers", () => {
  const f = fmt();
  it("never shows a missing value as zero", () => {
    expect([f.vol(null), f.flow(undefined), lasted(null)]).toEqual(["—", "—", "—"]);
  });
  it("shows two decimals, and 800 mL as 0.21 gallons", () => {
    expect([f.vol(0), f.vol(0.8 / 3.785411784), f.vol(1234.5), f.vol(9.996, false), f.total(1234.56), f.flow(1.5)])
      .toEqual(["0.00 gal", "0.21 gal", "1,234.50 gal", "10.00", "1,234.6 gal", "1.50 GPM"]);
  });
  it("shows liters and other decimals when asked", () => {
    const l = fmt({ unit: "L", decimals: 1, flow_decimals: 0 });
    expect([l.vol(10), l.flow(2)]).toEqual(["37.9 L", "8 L/min"]);
  });
  it("compares only when there is something to compare with", () => {
    expect([change(12, 10), change(8, 10), change(10.1, 10), change(50, 10), change(5, null), change(5, 0)])
      .toEqual(["20% more", "20% less", "about the same", "5.0 times as much", null, null]);
    expect([0, 11, 12, 23].map(clockHour)).toEqual(["12 AM", "11 AM", "12 PM", "11 PM"]);
  });
  it("says how much of a total is estimated", () => {
    expect([estimatedNote(f, 2.1), estimatedNote(f, 0), estimatedNote(f, null)]).toEqual(["Includes 2.10 gal estimated", null, null]);
  });
  it("gives a range until the tank sensor has stepped", () => {
    const x = { low_pct: 10, high_pct: 34, precise: false, remaining_gal: 81, target_gallons: null, target_reached: false } as ActiveFill;
    expect([fillLevel(x), fillLeft(x, f)]).toEqual(["between 10% and 34%", "≈ 81.00 gal"]);
    const y = { ...x, low_pct: 53, high_pct: 53, precise: true, remaining_gal: 42.3 };
    expect([fillLevel(y), fillLeft(y, f)]).toEqual(["about 53%", "≈ 42.30 gal"]);
    expect(fillLeft({ ...x, remaining_gal: null }, f)).toBe("—");
  });
  it("plans a fill by level or by gallons", () => {
    const p = { mode: "pct" as const, pct: "100", gallons: "", start: "" };
    expect([neededGallons(p, 0, 83), neededGallons({ ...p, start: "25" }, 0, 83), neededGallons({ ...p, start: "50" }, 0, 83), neededGallons({ ...p, pct: "75" }, 25, 83)]).toEqual([83, 62.25, 41.5, 41.5]);
    expect([neededGallons(p, null, 83), neededGallons(p, 0, null), neededGallons({ ...p, mode: "gal", gallons: "20" }, null, null)]).toEqual([null, null, 20]);
    expect([planBody({ ...p, pct: "" }), planBody({ ...p, start: "120" }), planBody({ ...p, start: "0" })]).toEqual([null, null, { target_pct: 100, start_pct: 0 }]);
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
