import { describe, expect, it } from "vitest";
import { lb, pct, systemLabel } from "./data";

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
