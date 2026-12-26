import { describe, expect, it } from "vitest";
import { ApiError } from "../../core/api";
import { characterLabel, fillExample, groupEvents, heardOn, saveError, usd } from "./data";
import type { ActivityItem, EventInfo, EventList } from "./types";

const event = (over: Partial<EventInfo>): EventInfo => ({
  id: "tank.grey.approaching", category: "tanks", label: "Grey tank filling up", severity: "warning", about: "", builtin: true, private: false, seen: null,
  last_seen_at: null, counts: { active: 5, pending: 0, inactive: 0 },
  placeholders: [{ name: "tank", meaning: "which tank", example: "grey tank one", required: true }, { name: "level", meaning: "", example: "two thirds", required: false }], ...over,
});

describe("Atlas settings helpers", () => {
  it("shows a template the way it will sound", () => {
    expect(fillExample("{tank} is {level} full.  much washing, question?", event({}))).toBe("Grey tank one is two thirds full. Much washing, question?");
    expect(fillExample("{tank} {nope}", event({}))).toBe("Grey tank one {nope}"); // a mistake stays visible
    expect(fillExample("Hello", undefined)).toBe("Hello");
  });

  it("never shows spent money as nothing", () => {
    expect(usd(0)).toBe("$0.00");
    expect(usd(0.00048)).toBe("$0.0005");
    expect(usd(0.00001)).toBe("under $0.0001");
    expect(usd(4.9995)).toBe("$5.00");
  });

  it("groups events by category and finds them", () => {
    const list: EventList = { categories: { tanks: "Tanks", power: "Power" }, conditions: {}, traits: [],
      items: [event({}), event({ id: "power.shore_lost", category: "power", label: "Shore power lost" })] };
    expect(groupEvents(list, "").map(([l, e]) => [l, e.length])).toEqual([["Tanks", 1], ["Power", 1]]);
    expect(groupEvents(list, "SHORE").map(([l]) => l)).toEqual(["Power"]);
    expect(groupEvents(list, "zebra")).toEqual([]);
  });

  it("says where a phrase was heard, and with which voice", () => {
    const a = { deliveries: [{ destination: "Kitchen", status: "accepted", voice: "atlas", detail: null }, { destination: "Bath", status: "accepted", voice: "piper", detail: null },
      { destination: "Bunk", status: "skipped", voice: null, detail: null }] } as ActivityItem;
    expect(heardOn(a)).toBe("Kitchen (Atlas) · Bath (Piper) · Bunk: skipped");
  });

  it("explains refused settings and names the levels", () => {
    expect(saveError(new ApiError(422, "invalid_settings", { errors: [{ msg: "Value error, That does not look like an API key." }] }))).toBe("That does not look like an API key.");
    expect(saveError(new Error("x"))).toBe("x");
    expect([10, 40, 65, 75].map(characterLabel)).toEqual(["Plain", "Light", "Lively", "Full Atlas"]);
  });
});
