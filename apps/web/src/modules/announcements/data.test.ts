import { describe, expect, it } from "vitest";
import { destinationSummary, newDestination, resultText, statusClass, voiceText } from "./data";
import type { Delivery } from "./types";

const d = (over: Partial<Delivery>): Delivery => ({
  id: "1", kind: "manual", destination_key: "kitchen", destination_name: "Kitchen", alert_id: null, alert_key: null, severity: "info",
  module: null, message: "Dinner", original_message: null, priority: 25, status: "accepted", detail: null, created_at: "", sent_at: null, finished_at: null,
  voice_requested: "piper", voice_used: "piper", voice_reason: null, voice_reason_text: null, voice_fallback: false, voice_ms: null, voice_cached: null,
  generating: false, ...over,
});

describe("announcement labels", () => {
  it("never claims a message was heard", () => {
    expect(resultText([d({})])).toBe("Kitchen: accepted by home assistant");
    expect(resultText([d({ status: "queued" })])).toBe("Kitchen: waiting for the speaker");
    expect(resultText([d({ status: "failed", detail: "HTTP 500" })])).toBe("Kitchen: failed (HTTP 500)");
    expect(statusClass("failed")).toBe("error");
  });

  it("says which voice spoke, and why it was not the chosen one", () => {
    expect(voiceText(d({}))).toBe("");
    expect(voiceText(d({ voice_requested: null, voice_used: null }))).toBe(""); // rows from before 0.33.0
    expect(voiceText(d({ voice_requested: "atlas", voice_used: "atlas", voice_ms: 2260, voice_cached: false }))).toBe("Atlas, 2.3 s");
    expect(voiceText(d({ voice_requested: "atlas", voice_used: "atlas", voice_ms: 60, voice_cached: true }))).toBe("Atlas, 0.06 s, from cache");
    const fallback = d({ voice_requested: "atlas", voice_used: "piper", voice_fallback: true, voice_reason_text: "Atlas took too long." });
    expect(voiceText(fallback)).toBe("Piper instead of Atlas: Atlas took too long.");
    expect(voiceText({ ...fallback, voice_fallback: false, voice_reason_text: "Atlas is not turned on for critical alerts." }))
      .toBe("Piper. Atlas is not turned on for critical alerts.");
    expect(resultText([fallback])).toBe("Kitchen: accepted by home assistant. Piper instead of Atlas: Atlas took too long.");
  });

  it("keeps new speakers on Piper until Atlas is chosen", () => {
    expect(newDestination([])).toMatchObject({ voice: "piper", volume: 40 });
  });

  it("summarises a speaker and makes unique ids", () => {
    expect(destinationSummary({ severities: ["critical"], modules: [], quiet_hours: "22:00–07:00", volume: null }))
      .toBe("critical · from every module · current volume · quiet 22:00–07:00");
    expect(newDestination(["speaker", "speaker_2"]).key).toBe("speaker_3");
  });
});
