import { describe, expect, it } from "vitest";
import { byGroup, safetyGroups, wetLeaks } from "./data";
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

describe("grouping", () => {
  const dev = (key: string, part: object) => ({ key, enabled: true, dashboard: true, ...part }) as unknown as SmartDevice;
  const mixed = [dev("hatch", { contact: {} }), dev("sink", { leak: {} }), dev("door", { contact: {} }), dev("room", { climate: {} }), dev("bath", { leak: {} })];
  it("lists leak sensors together and doors together, in their own order", () => {
    expect(safetyGroups(mixed).map((g) => [g.title, g.items.map((d) => d.key)])).toEqual([["Leak sensors", ["sink", "bath"]], ["Doors & hatches", ["hatch", "door"]]]);
    expect(byGroup(mixed).map((d) => d.key)).toEqual(["room", "sink", "bath", "hatch", "door"]);
  });
  it("leaves out an empty kind and sensors kept off the dashboard", () => {
    expect(safetyGroups([dev("sink", { leak: {} }), dev("door", { contact: {}, dashboard: false })]).map((g) => g.title)).toEqual(["Leak sensors"]);
  });
});
