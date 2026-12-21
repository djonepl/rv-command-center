import { describe, expect, it } from "vitest";
import { bytes, mbps, periodQuery } from "./tracking";

describe("usage tracking helpers", () => {
  it("formats bytes in decimal units", () => {
    expect(bytes(207291192)).toBe("207 MB");
    expect(bytes(3_200_000_000)).toBe("3.20 GB");
    expect(bytes(42_260_000_000)).toBe("42.3 GB");
    expect(bytes(1_500_000_000_000)).toBe("1.50 TB");
    expect(bytes(null)).toBe("—");
  });
  it("formats speeds", () => {
    expect(mbps(412.3)).toBe("412 Mbps");
    expect(mbps(23.45)).toBe("23.4 Mbps");
    expect(mbps(null)).toBe("—");
  });
  it("builds period queries", () => {
    expect(periodQuery({ period: "7d" })).toBe("period=7d");
    expect(periodQuery({ period: "custom", start: "2026-12-01", end: "2026-12-05" })).toBe("period=custom&start=2026-12-01&end=2026-12-05");
  });
});
