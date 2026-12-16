import { describe, expect, it } from "vitest";
import { destinationSummary, newDestination, resultText, statusClass } from "./data";
import type { Delivery } from "./types";

const d = (over: Partial<Delivery>): Delivery => ({
  id: "1", kind: "manual", destination_key: "kitchen", destination_name: "Kitchen", alert_id: null, alert_key: null, severity: "info",
  module: null, message: "Dinner", priority: 25, status: "accepted", detail: null, created_at: "", sent_at: null, finished_at: null, ...over,
});

describe("announcement labels", () => {
  it("never claims a message was heard", () => {
    expect(resultText([d({})])).toBe("Kitchen: accepted by home assistant");
    expect(resultText([d({ status: "queued" })])).toBe("Kitchen: waiting for the speaker");
    expect(resultText([d({ status: "failed", detail: "HTTP 500" })])).toBe("Kitchen: failed (HTTP 500)");
    expect(statusClass("failed")).toBe("error");
  });

  it("summarises a speaker and makes unique ids", () => {
    expect(destinationSummary({ severities: ["critical"], modules: [], quiet_hours: "22:00–07:00", volume: null }))
      .toBe("critical · from every module · current volume · quiet 22:00–07:00");
    expect(newDestination(["speaker", "speaker_2"]).key).toBe("speaker_3");
  });
});
