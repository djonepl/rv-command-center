import { describe, expect, it } from "vitest";
import { announcementsLine, personDetail, personState, secondsAgo, type Person } from "./data";

const at = "2026-12-30T18:00:00Z";
const p: Person = { id: "1", name: "Erica", mode: "enabled", private: false, hidden: false, state: "home", arrived_at: at, departed_at: null, last_seen_at: at, source: "Router" };

describe("presence", () => {
  it("counts the seconds since the last look", () => {
    const t = new Date(at).getTime();
    expect(secondsAgo(at, t + 12_000)).toBe("12 seconds ago");
    expect(secondsAgo(at, t + 600_000)).toBe("10 minutes ago");
    expect(secondsAgo(null)).toBe("never");
  });
  it("says only what is known about a person", () => {
    expect(personDetail(p, new Date(at))).toMatch(/^Home since /);
    expect(personDetail({ ...p, state: "unknown", last_seen_at: null })).toBe("Phone not seen yet");
    expect(personState({ ...p, state: "unknown" })).toBe("Not sure");
  });
  it("shows nothing about somebody who keeps it private", () => {
    const hidden: Person = { id: "2", name: "Oliver", mode: "enabled", private: true, hidden: true };
    expect(personState(hidden)).toBe("Private");
    expect(personDetail(hidden)).toBe("Keeps this private");
  });
  it("mentions critical alerts whenever the speakers are quiet", () => {
    expect(announcementsLine({ state: "home", announcements: "both", routing: true }).where).toBe("Sonos + iPhone");
    expect(announcementsLine({ state: "unknown", announcements: "phones", routing: true })).toEqual({ where: "iPhone only", note: "Critical speaker alerts remain enabled." });
  });
});
