import { describe, expect, it } from "vitest";
import { armedLabel, batteryLabel, captureLabel, captureTone, connectivityLabel, imageAge, tempLabel, wifiLabel } from "./data";
import type { CameraNow } from "./types";

const cam = (over: Partial<CameraNow>): CameraNow => ({
  key: "front", entity_id: "camera.outside_front", name: "Front", order: 10, dashboard: true, source: "configured", present: true,
  available: true, ha_state: "idle", battery: "ok", battery_low: false, wifi_strength: -62, sync_signal_strength: null, temperature_f: 55,
  temperature_c: null, motion_enabled: true, motion_detected: false, thumbnail_at: null, metadata_updated_at: null,
  image: { available: true, version: "a", width: 1280, height: 720, thumbnail_at: null, retrieved_at: null, changed_at: null, time_source: "thumbnail", taken_at: null, last_error: null, last_error_at: null },
  capture: { status: null, pending: false, requested_at: null, finished_at: null, message: null, detail: null, confirmed_at: null, can_capture: true, blocked_reason: null, retry_after: null },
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
  it("never calls a timed-out request a failure", () => {
    const at = (status: CameraNow["capture"]["status"], pending = false) => captureLabel(cam({ capture: { ...cam({}).capture, status, pending } }));
    expect(at("timed_out_checking", true)).toBe("Request timed out — checking for new image…");
    expect(at("confirmed")).toBe("Capture confirmed.");
    expect(at("no_new_image")).toBe("No new image received within the verification period.");
    expect(at("rejected")).toBe("Capture request rejected.");
    expect(at("syncing", true)).toBe("Capture requested — waiting for Blink synchronization.");
    expect(at("awaiting_snapshot")).toBe("Waiting for updated snapshot");
    expect(captureTone(cam({ capture: { ...cam({}).capture, status: "awaiting_snapshot" } }))).toBe("muted");
  });
  it("says Received when only the arrival time is known", () => {
    const ago = () => "5 min ago";
    expect(imageAge(cam({ image: { ...cam({}).image, taken_at: "2026-12-15T10:00:00Z", time_source: "received" } }), ago, 0)).toBe("Received 5 min ago");
    expect(imageAge(cam({ image: { ...cam({}).image, taken_at: "2026-12-15T10:00:00Z" } }), ago, 0)).toBe("Taken 5 min ago");
  });
});
