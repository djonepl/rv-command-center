import { describe, expect, it } from "vitest";
import { before, change, verdict, type Analysis, type Check, type Weighing } from "./rig";

const check = (label: string, status: Check["status"]): Check => ({ key: label, label, actual: null, limit: null, limit_source: null, remaining: null, percent: null, status, missing: [], note: null });
const analysis = (...checks: Check[]): Analysis => ({
  total: null, truck: null, truck_only: null, pin: null, pin_pct: null, pin_problem: null, trailer: null, notes: [], checks,
  count: { exceeded: 0, close: 0, ok: 0, unknown: 0, ...Object.fromEntries(["exceeded", "close", "ok", "unknown"].map((s) => [s, checks.filter((c) => c.status === s).length])) },
});

describe("what a weighing says", () => {
  it("names the exceeded ratings first", () => {
    const v = verdict(analysis(check("Rear axle", "exceeded"), check("GCWR", "unknown")));
    expect(v.tone).toBe("bad");
    expect(v.title).toBe("Over a rating: Rear axle");
    expect(v.text).toContain("1 of 2 ratings could not be checked");
  });
  it("never sounds fine while something is missing", () => {
    expect(verdict(analysis(check("A", "ok"), check("B", "unknown")))).toMatchObject({ tone: "warn", title: "Not everything could be checked" });
    expect(verdict(analysis(check("A", "unknown"))).title).toBe("No rating could be checked yet");
  });
  it("never calls the rig safe", () => {
    for (const a of [analysis(check("A", "ok")), analysis(check("A", "close")), analysis(check("A", "ok"), check("B", "unknown"))]) expect(JSON.stringify(verdict(a))).not.toMatch(/\bsafe\b/i);
  });
});

describe("history", () => {
  it("compares only what both weighings have", () => {
    expect(change(7600, 7400)).toBe("+200 lb");
    expect(change(7400, 7600)).toBe("−200 lb");
    expect(change(7600, null)).toBeNull();
  });
  it("looks for the weighing of the same kind before", () => {
    const w = (id: string, kind: Weighing["kind"]) => ({ id, kind }) as Weighing;
    const list = [w("3", "hitched"), w("2", "truck_only"), w("1", "hitched")];
    expect(before(list, list[0])?.id).toBe("1");
    expect(before(list, list[1])).toBeNull();
  });
});
