import { describe, expect, it } from "vitest";
import { day, lb, localDate, money, parseAmount, pct, systemLabel } from "./data";

describe("refill prices", () => {
  it("reads typed amounts and never turns nothing into zero", () => {
    expect(parseAmount("$1,234.50")).toBe(1234.5);
    expect(parseAmount(".5")).toBe(0.5);
    expect(parseAmount(" ")).toBeNull();
    expect(parseAmount("4 gal")).toBeUndefined();
    expect(parseAmount("-3")).toBeUndefined();
    expect(money(null)).toBe("—");
    expect(money(18.4)).toBe("$18.40");
  });
  it("keeps a date on its own day in every time zone", () => {
    expect(day("2026-12-01", new Date(2026, 11, 28))).toBe("Dec 1");
    expect(day("2026-12-01", new Date(2027, 0, 2))).toBe("Dec 1, 2026");
    expect(localDate(new Date(2026, 0, 5, 23, 59))).toBe("2026-01-05");
  });
});

describe("propane labels", () => {
  it("never shows a missing value as zero", () => {
    expect(pct(null)).toBe("—");
    expect(lb(undefined)).toBe("—");
    expect(pct(80.87)).toBe("81%");
    expect(lb(24.26)).toBe("24.3 lb");
  });
  it("says when the total is incomplete or stale", () => {
    expect(systemLabel("normal", false, [])).toBe("Incomplete reading");
    expect(systemLabel("normal", true, ["PSG"])).toBe("Stale: PSG");
    expect(systemLabel("critical", true, [])).toBe("Critical");
  });
});
