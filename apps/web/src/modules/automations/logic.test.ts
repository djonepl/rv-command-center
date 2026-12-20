import { describe, expect, it } from "vitest";
import { EMPTY, actionText, conditionText, endText, hexToHs, hsToHex, newAction, newCondition, newTrigger, triggerText } from "./logic";
import type { Options } from "./types";

const opts: Options = {
  sensors: [{ key: "outside_kitchen_hatch", name: "Outside Kitchen Hatch", room: "Outside", device_type: "hatch", role: "contact", entity_id: "binary_sensor.outside_outside_kitchen" }],
  lights: [{ key: "porch_light", name: "Porch Light", room: "Outside", kind: "switched_light", dimmable: false, color: false, white: false, min_kelvin: null, max_kelvin: null, is_on: false, can_control: true, blocked: null },
    { key: "desk_lamp", name: "Desk Lamp", room: "Master Bedroom", kind: "color_light", dimmable: true, color: true, white: true, min_kelvin: 1801, max_kelvin: 6535, is_on: true, can_control: true, blocked: null }],
  scenes: [], speakers: [], sun: { known: false, timezone: "America/Chicago" },
  presets: [{ key: "red", name: "Red", hs: [0, 100], kelvin: null, brightness_pct: null, favorite: false }],
};

describe("colors", () => {
  it("converts between the color picker and Home Assistant's hue/saturation", () => {
    expect(hsToHex([0, 100])).toBe("#ff0000");
    expect(hsToHex([240, 100])).toBe("#0000ff");
    expect(hsToHex([0, 0])).toBe("#ffffff");
    expect(hexToHs("#ff0000")).toEqual([0, 100]);
    expect(hexToHs("#00ff00")).toEqual([120, 100]);
    expect(hexToHs(hsToHex([280, 90]))).toEqual([280, 90]);
  });
});

describe("plain sentences", () => {
  it("describes Lukas's hatch automation", () => {
    const t = newTrigger({ entity_id: "binary_sensor.outside_outside_kitchen", operator: "equals", value: "on" });
    expect(triggerText(t, opts)).toBe("Outside Kitchen Hatch opens");
    expect(triggerText({ ...t, value: "off" }, opts)).toBe("Outside Kitchen Hatch closes");
    expect(conditionText(newCondition({ type: "dark" }))).toBe("it's dark (sunset to sunrise)");
    expect(conditionText(newCondition({ type: "dark", sunset_offset_minutes: 30 }))).toBe("it's dark (30 min after sunset to sunrise)");
    expect(actionText(newAction({ device: "porch_light" }), opts)).toBe("Turn Porch Light on");
    expect(actionText(newAction({ device: "desk_lamp", hs_color: [0, 100], brightness_pct: 80 }), opts)).toBe("Turn Desk Lamp on red at 80%");
    expect(actionText(newAction({ type: "flash", device: "porch_light", until_end: true }), opts)).toBe("Flash Porch Light until it ends");
    expect(triggerText(newTrigger({ type: "sun", event: "sunset", offset_minutes: -15 }))).toBe("15 min before sunset");
  });

  it("says when 'afterwards' happens", () => {
    expect(endText(EMPTY)).toBe("Afterwards (when the sensor goes back): put the lights back");
    expect(endText({ ...EMPTY, triggers: [newTrigger({ type: "time" })] })).toBe("");
    expect(endText({ ...EMPTY, triggers: [newTrigger({ type: "time" })], end_after_minutes: 30 })).toBe("Afterwards (after 30 min): put the lights back");
  });
});
