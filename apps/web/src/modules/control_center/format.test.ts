import { describe, expect, it } from "vitest";
import { clockIn, compass, distance, duration, elevation, wallClock, countdown, inWindow, temp, tempOut, watts } from "./format";

describe("format", () => {
  it("converts temperatures without inventing values", () => {
    expect(temp(20, "imperial")).toBe("68°F");
    expect(temp(20, "metric")).toBe("20°C");
    expect(temp(null, "metric")).toBe("—");
    expect(tempOut(41, "imperial")).toBeCloseTo(5);
  });
  it("formats power and countdowns", () => {
    expect(watts(1530)).toBe("1.5 kW");
    expect(watts(0)).toBe("0 W");
    expect(countdown(90 * 60)).toBe("1h 30m");
    expect(countdown(2 * 86400 + 3600)).toBe("2d 1h");
  });
  it("handles night windows across midnight", () => {
    expect(inWindow(23, 22, 7)).toBe(true);
    expect(inWindow(3, 22, 7)).toBe(true);
    expect(inWindow(12, 22, 7)).toBe(false);
    expect(inWindow(12, 8, 8)).toBe(false);
  });
  it("formats elevation, wall-clock times and wind direction", () => {
    expect(elevation(230, "imperial")).toBe("755 ft");
    expect(elevation(230, "metric")).toBe("230 m");
    expect(elevation(null, "metric")).toBe("—");
    expect(wallClock("2026-12-09T17:31")).toMatch(/5:31/);
    expect(wallClock(undefined)).toBe("—");
    expect(compass(190)).toBe("S");
    expect(compass(350)).toBe("N");
    expect(clockIn("Not/AZone")).toBe("");
  });
});

describe("trip formats", () => {
  it("shows distance in the chosen units", () => {
    expect(distance(160.934, "imperial")).toBe("100 mi");
    expect(distance(12.34, "metric")).toBe("12.3 km");
    expect(distance(null, "metric")).toBe("—");
  });
  it("shows durations", () => {
    expect(duration(0.5)).toBe("30 min");
    expect(duration(5.2)).toBe("5 h");
    expect(duration(72)).toBe("3 days");
  });
});
