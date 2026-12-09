import { describe, expect, it } from "vitest";
import { countdown, inWindow, temp, tempOut, watts } from "./format";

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
});
