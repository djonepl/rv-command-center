import { describe, expect, it } from "vitest";
import { duration, fmt, since, yBounds } from "./data";

describe("tbb formatting", () => {
  it("uses the measurement's precision and unit", () => {
    expect(fmt(13.284, 2, "V")).toBe("13.28 V");
    expect(fmt(38.64, 1, "V")).toBe("38.6 V");
    expect(fmt(96.82, 1, "°F")).toBe("96.8 °F");
    expect(fmt(412.4, 0, "W")).toBe("412 W");
    expect(fmt(50, null, "A")).toBe("50 A");
  });
  it("never shows a missing value as zero", () => {
    expect(fmt(null, 2, "V")).toBe("—");
    expect(fmt(undefined, 0, "W")).toBe("—");
    expect(fmt(Number.NaN, 1, "V")).toBe("—");
    expect(fmt(0, 0, "W")).toBe("0 W");
  });
  it("shows seconds for fresh readings", () => {
    expect(since(new Date(Date.now() - 8000).toISOString())).toBe("8 s ago");
    expect(since(null)).toBe("never");
  });
  it("formats session uptime as hours, minutes and seconds", () => {
    expect(duration(5025)).toBe("1 h 23 min 45 s");
    expect(duration(42)).toBe("42 s");
    expect(duration(3600)).toBe("1 h 0 min 0 s");
    expect(duration(90061)).toBe("1 d 1 h 1 min 1 s");
    expect(duration(null)).toBe("—");
  });
  it("picks rounded chart bounds", () => {
    expect(yBounds([0, 412], true)).toEqual([0, 600]);
    expect(yBounds([0, 40.2], true)).toEqual([0, 60]);
    expect(yBounds([12.9, 13.6], false)).toEqual([12.8, 13.6]);
    expect(yBounds([], true)).toEqual([0, 1]);
  });
});
