import { describe, expect, it } from "vitest";
import { failureText, kwh, scheduleWhen, sensorText, signalBars, stateLabel } from "./data";
import type { OutletNow } from "./types";

const base: OutletNow = {
  key: "blowups", device: "outdoor_plug", name: "Blowups", icon: "fan", entity_id: "switch.outdoor_plug_7c78b22624c8_blowups",
  order: 10, dashboard: true, critical: false, checklist: false, checklist_note: "", auto_off: false, state: "off", present: true,
  available: true, friendly_name: "Wyze Plug Outdoor Blowups", last_changed: null, last_updated: null, pending: null,
  can_control: true, control_blocked: null, control_role: "member", floorplan: null,
};

describe("outlet labels", () => {
  it("shows the pending action until Home Assistant confirms, then the real state", () => {
    expect(stateLabel(base)).toBe("Off");
    const p = { action: "on" as const, sent_at: "", status: "sent" as const, error: null, source: "user" };
    expect(stateLabel({ ...base, pending: p })).toBe("Turning on…");
    // A failed or unconfirmed command never shows as success.
    const failed = { ...base, pending: { ...p, status: "unconfirmed" as const, error: "Home Assistant did not report the outlet on within 15 s." } };
    expect(stateLabel(failed)).toBe("Off");
    expect(failureText(failed)).toMatch(/^Not confirmed: /);
    expect(stateLabel({ ...base, state: "unavailable", available: false })).toBe("Unavailable");
    expect(stateLabel({ ...base, state: "missing", present: false, available: false })).toBe("Not in Home Assistant");
  });

  it("never invents energy or wattage", () => {
    expect(kwh(0)).toBe("0.00 kWh");
    expect(kwh(null)).toBe("—");
    expect(sensorText(null)).toBeNull(); // no power sensor configured -> nothing shown
    expect(sensorText({ value: null, unit: "W" })).toBe("—");
    expect(sensorText({ value: 42.4, unit: "W" }, 0)).toBe("42 W");
  });

  it("Wi-Fi bars and schedule wording", () => {
    expect([signalBars("excellent"), signalBars("weak"), signalBars(null)]).toEqual([4, 1, 0]);
    expect(scheduleWhen({ trigger: "sunset", at: null, offset_minutes: -15, days: [0, 1, 2, 3, 4, 5, 6] })).toBe("Every day, 15 min before sunset");
    expect(scheduleWhen({ trigger: "time", at: "18:30", offset_minutes: 0, days: [5, 6] })).toBe("Sat, Sun at 18:30");
  });
});
