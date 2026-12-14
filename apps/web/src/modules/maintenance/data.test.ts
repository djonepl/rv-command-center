import { describe, expect, it } from "vitest";
import { intervalText, num } from "./data";

describe("maintenance formatting", () => {
  it("describes intervals, whichever comes first", () => {
    expect(intervalText({ every_time: 6, time_unit: "months", every_distance: 5000, every_hours: null }, "mi")).toBe("Every 6 months or 5,000 mi");
    expect(intervalText({ every_time: 1, time_unit: "years", every_distance: null, every_hours: 150 }, null)).toBe("Every 1 year or 150 h");
  });
  it("rounds big meter values only", () => {
    expect(num(42150.4)).toBe("42,150");
    expect(num(12.34)).toBe("12.3");
  });
});
