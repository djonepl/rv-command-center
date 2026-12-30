import { describe, expect, it } from "vitest";
import { latest, outcome, phoneName, type Delivery } from "./data";

const push: Delivery = { id: "1", channel: "push", round: 1, recipient: "Luke", device: "iPhone", status: "accepted", detail: "Home Assistant accepted it.", attempts: 1,
  created_at: "", next_attempt_at: null, finished_at: null, opened_at: null, fallback: false };

describe("notifications", () => {
  it("never says that a phone got something unless it was opened", () => {
    expect(outcome(push).text).toContain("not confirmed");
    expect(outcome({ ...push, opened_at: "2026-12-30T00:00:00Z" }).text).toBe("Opened on the phone");
    expect(outcome({ ...push, detail: "accepted it, but the RV has no internet connection" }).text).toContain("offline");
    expect(outcome({ ...push, status: "failed", detail: "HTTP 500" }).tone).toBe("error");
  });
  it("shows the last round of each phone", () => {
    expect(latest([push, { ...push, id: "2", round: 2 }, { ...push, id: "3", device: "iPad" }]).map((d) => d.id)).toEqual(["2", "3"]);
  });
  it("names a phone after its service", () => expect(phoneName("notify.mobile_app_djs_iphone")).toBe("Djs iphone"));
});
