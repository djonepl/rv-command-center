import { describe, expect, it } from "vitest";
import { armedLabel, batteryLabel, captureLabel, connectivityLabel, tempLabel, wifiLabel } from "./data";
import type { CameraNow } from "./types";

const cam = (over: Partial<CameraNow>): CameraNow => ({
  key: "front", entity_id: "camera.outside_front", name: "Front", order: 10, dashboard: true, source: "configured", present: true,
  available: true, ha_state: "idle", battery: "ok", battery_low: false, wifi_strength: -62, sync_signal_strength: null, temperature_f: 55,
  temperature_c: null, motion_enabled: true, motion_detected: false, thumbnail_at: null, metadata_updated_at: null,
  image: { available: true, version: "a", width: 1280, height: 720, thumbnail_at: null, retrieved_at: null, changed_at: null, last_error: null, last_error_at: null },
  capture: { status: null, requested_at: null, finished_at: null, message: null, can_capture: true, blocked_reason: null, retry_after: null },
  floorplan: null,
  diagnostics: { battery_voltage_raw: 122, battery_level_raw: null, temperature_calibrated: null, firmware: null, sync_module: null, last_record: null, recent_clips: null, brand: "Blink", entity_id: "camera.outside_front", ha_state: "idle", ha_last_changed: null },
  ...over,
});

describe("camera labels", () => {
  it("shows Blink's battery word, never a percentage", () => {
    expect(batteryLabel(cam({ battery: "low" }))).toBe("Low");
    expect(batteryLabel(cam({ battery: "ok" }))).toBe("OK");
    expect(batteryLabel(cam({ battery: null }))).toBe("Unavailable");
  });
  it("treats missing values as unavailable, not zero", () => {
    expect(wifiLabel(null)).toBe("Unavailable");
    expect(wifiLabel(-62)).toBe("-62 dBm");
    expect(tempLabel(cam({ temperature_f: null, temperature_c: null }), true)).toBe("Unavailable");
    expect(tempLabel(cam({}), true)).toBe("55°F");
    expect(tempLabel(cam({}), false)).toBe("13°C");
  });
  it("keeps connectivity and armed apart", () => {
    expect(connectivityLabel({ connectivity: "online" })).toBe("Online");
    expect(armedLabel(false)).toBe("Disarmed");
    expect(armedLabel(null)).toBe("Unknown");
  });
  it("explains a capture that brought no new image", () => {
    expect(captureLabel(cam({ capture: { ...cam({}).capture, status: "no_new_image" } }))).toBe("Capture requested — no new image received.");
  });
});
