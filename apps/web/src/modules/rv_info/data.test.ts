import { describe, expect, it } from "vitest";
import { fromFeet, size, toFeet, volume, weight } from "./data";

describe("RV sizes", () => {
  it("shows feet and inches", () => {
    expect(size(161, "imperial")).toBe("13′ 5″");
    expect(size(512, "imperial")).toBe("42′ 8″");
    expect(size(156, "imperial")).toBe("13′ 0″");
    expect(size(null, "imperial")).toBe("—");
  });
  it("never shows a size smaller than it is", () => {
    expect(size(161.25, "imperial")).toBe("13′ 5.3″");
    expect(size(167.96, "imperial")).toBe("14′ 0″");
    expect(size(161, "metric")).toBe("4.09 m");
    expect(size(161.1, "metric")).toBe("4.10 m");
  });
  it("shows weights and volumes", () => {
    expect(weight(19000, "imperial")).toBe("19,000 lb");
    expect(volume(106, "imperial")).toBe("106 gal");
    expect(volume(83, "metric")).toBe("314 L");
  });
  it("reads the feet and inches boxes", () => {
    expect(fromFeet("13", "5")).toBe(161);
    expect(fromFeet("13", "")).toBe(156);
    expect(fromFeet("", "")).toBeNull();
    expect(fromFeet("x", "5")).toBeNaN();
    expect(toFeet(163.5)).toEqual([13, 7.5]);
  });
});
