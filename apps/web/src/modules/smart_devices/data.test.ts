import { describe, expect, it } from "vitest";
import { wetLeaks } from "./data";
import type { SmartDevice, SmartNow } from "./types";

const leak = (key: string, state: "dry" | "wet" | "offline", active: boolean) =>
  ({ key, enabled: true, leak: { state, active } }) as unknown as SmartDevice;

describe("wetLeaks", () => {
  it("is empty when every leak sensor is dry, even though there are leak sensors", () => {
    const now = { devices: [leak("a", "dry", false), leak("b", "dry", false)], leaks: { count: 2, active: [], offline: [] } } as unknown as SmartNow;
    expect(wetLeaks(now)).toEqual([]);
  });
  it("lists wet and wet-then-offline sensors, not plain offline ones", () => {
    const now = { devices: [leak("a", "wet", true), leak("b", "offline", false), leak("c", "offline", true)] } as unknown as SmartNow;
    expect(wetLeaks(now).map((d) => d.key)).toEqual(["a", "c"]);
  });
});
