import { describe, expect, it } from "vitest";
import { byRoom, days, levelLabel, pctText, shownState, stepName } from "./data";
import type { DeviceNow } from "./types";

const dev = (p: Partial<DeviceNow>): DeviceNow => ({
  key: "k", kind: "dimmable_light", kind_label: "", submodule: "lighting", name: "Kitchen Accent", room: "Kitchen", icon: "bulb", order: 1,
  installed: "installed", enabled: true, dashboard: true, floorplan: null, entity_id: "light.x", found: true, available: true, state: "on",
  unit: null, last_changed: null, reported_at: null, controls: ["on", "off", "brightness"], raw_diagnostics: null, visible: true,
  can_control: true, control_blocked: null, control_role: "member", pending: null, is_on: true, brightness_pct: 78, last_brightness_pct: 78, ...p,
});

describe("compass helpers", () => {
  it("shows the requested state while a command is on its way", () => {
    const sent = { sent_at: "", status: "sent" as const, error: null };
    expect(shownState(dev({}))).toEqual({ on: true, brightness: 78 });
    expect(shownState(dev({ pending: { action: "on", brightness_pct: 25, ...sent } }))).toEqual({ on: true, brightness: 25 });
    expect(shownState(dev({ is_on: true, pending: { action: "off", brightness_pct: null, ...sent } }))).toEqual({ on: false, brightness: null });
    expect(shownState(dev({ is_on: false, brightness_pct: null, pending: { action: "on", brightness_pct: null, ...sent } }))).toEqual({ on: true, brightness: 78 });
    // A failed command shows what Home Assistant reports.
    expect(shownState(dev({ is_on: false, brightness_pct: null, pending: { action: "on", brightness_pct: null, sent_at: "", status: "failed", error: "x" } }))).toEqual({ on: false, brightness: null });
  });

  it("unknown stays unknown, never off", () => {
    expect(shownState(dev({ is_on: null, available: false, brightness_pct: null }))).toEqual({ on: null, brightness: null });
    expect(pctText(null)).toBe("—");
    expect(pctText(0)).toBe("0%");
  });

  it("groups lights by room in order", () => {
    const rooms = byRoom([dev({ key: "a", room: "Kitchen" }), dev({ key: "b", room: "Bedroom" }), dev({ key: "c", room: "Kitchen" }), dev({ key: "d", room: "" })]);
    expect(rooms.map(([r, d]) => [r, d.map((x) => x.key)])).toEqual([["Kitchen", ["a", "c"]], ["Bedroom", ["b"]], ["Other", ["d"]]]);
  });

  it("labels tank levels", () => {
    expect(levelLabel(dev({ kind: "holding_tank", level: "approaching" }))).toBe("Approaching full");
    expect(levelLabel(dev({ kind: "holding_tank", level: "low", value: 0 }))).toBe("Empty");
    expect(levelLabel(dev({ kind: "holding_tank", level: "ok" }))).toBeNull();
  });
});

describe("usage wording", () => {
  it("days and steps", () => {
    expect(days(null)).toBe("—");
    expect(days(0.5)).toBe("12 h");
    expect(days(1)).toBe("1 day");
    expect(days(3.25)).toBe("3.3 days");
    expect(stepName(0)).toBe("empty");
    expect(stepName(33)).toBe("about 1/3");
    expect(stepName(66)).toBe("about 2/3");
    expect(stepName(100)).toBe("full");
  });
});
