import { describe, expect, it } from "vitest";
import { gb, moved, toTop } from "./data";

describe("network helpers", () => {
  it("formats data amounts", () => {
    expect(gb(0)).toBe("0 MB");
    expect(gb(0.82)).toBe("820 MB");
    expect(gb(1.234)).toBe("1.23 GB");
    expect(gb(42.26)).toBe("42.3 GB");
    expect(gb(250.4)).toBe("250 GB");
    expect(gb(null)).toBe("—");
  });
  it("reorders connections", () => {
    expect(moved(["a", "b", "c"], 1, -1)).toEqual(["b", "a", "c"]);
    expect(moved(["a", "b", "c"], 2, 1)).toEqual(["a", "b", "c"]);
    expect(toTop(["a", "b", "c"], 2)).toEqual(["c", "a", "b"]);
  });
});
