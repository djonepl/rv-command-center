import { describe, expect, it } from "vitest";
import { apron, basisText, brief, consistencyText, cycleNote, drawn, errorText, eventText, figuresText, headline, livePosition, loadText, percent, restText, scaleOf, sessionsOf, speedText, stopwatch, travelText, trendText, weatherProblem, when } from "./data";
import type { Awning, AwningWeather, Cycle, HistoryItem, LoadRun, LoadSummary } from "./types";

const T = Date.parse("2026-12-30T18:00:00Z");
const awning = (x: Partial<Awning>) => ({ status: "partial", position: 70, confidence: "estimated", motor: "stopped", place: { x: 50, y: 80, width: 30, reach: 30, side: "down" }, ...x }) as Awning;
const moving = (x: Partial<Awning>) => awning({ status: "moving", motor: "opening", start_position: 20, full_seconds: 20, moving_since: "2026-12-30T17:59:55Z", ...x });

describe("awning positions", () => {
  it("marks every estimate, and never shows an unknown position as a number", () => {
    expect([percent(awning({})), percent(awning({ confidence: "visual", position: 100, status: "extended" }))]).toEqual(["≈ 70%", "100%"]);
    expect([percent(awning({ position: null, status: "unknown", confidence: "unknown" })), brief(awning({ position: null, status: "unknown", confidence: "unknown" }))]).toEqual(["?", "Unknown"]);
  });
  it("tells an estimated 0% from a confirmed one", () => {
    const est = awning({ position: 0, status: "estimated_retracted" }), sure = awning({ position: 0, status: "confirmed_retracted", confidence: "visual" });
    expect([headline(est), headline(sure), percent(est), percent(sure)]).toEqual(["Probably retracted", "Confirmed retracted", "≈ 0%", "0%"]);
  });
  it("says how far off an estimate may be, and never calls it retracted", () => {
    expect(errorText(awning({ error: 3.4, may_be_in: false }))).toBe("May be off by about 3 points either way.");
    const near = awning({ position: 3.2, error: 4.6, may_be_in: true });
    expect(errorText(near)).toContain("only a look can tell");
    expect(headline(near)).toBe("Partially extended");
    for (const x of [{ confidence: "visual" }, { confidence: "uncertain" }, { status: "moving" }, { error: null }] as Partial<Awning>[]) expect(errorText(awning({ error: 3, may_be_in: false, ...x }))).toBeNull();
  });
  it("follows the motor between two readings, and stops at the ends", () => {
    expect(livePosition(moving({}), T)).toBe(45);
    expect(livePosition(moving({ motor: "closing" }), T)).toBe(0);
    expect(livePosition(moving({ motor: "closing", start_position: 80 }), T)).toBe(55);
    expect(livePosition(moving({}), T + 60_000)).toBe(100);
    expect(livePosition(moving({ start_position: null, position: null }), T)).toBeNull();
    expect(livePosition(awning({}), T)).toBe(70);
  });
  it("draws the fabric to scale, and an outline when nobody knows", () => {
    expect(drawn(awning({}), T)).toEqual({ part: 0.7, outline: false });
    expect(drawn(awning({ position: null, status: "unknown" }), T)).toEqual({ part: 1, outline: true });
  });
  it("needs room beside the plan only while an awning may be out", () => {
    expect(apron([awning({ status: "confirmed_retracted" }), awning({ status: "estimated_retracted" })])).toEqual({ top: 0, bottom: 0 });
    expect(apron([awning({}), awning({ place: { x: 1, y: 10, width: 10, reach: 25, side: "up" } })])).toEqual({ top: 18, bottom: 13 });
    expect(apron([awning({ place: { x: 1, y: 40, width: 10, reach: 25, side: "down" } })])).toEqual({ top: 0, bottom: 0 });
  });
});

describe("awning texts", () => {
  it("writes times and the stopwatch", () => {
    expect([stopwatch(0), stopwatch(7.46), stopwatch(75.2)]).toEqual(["0:00.0", "0:07.4", "1:15.2"]);
    const tz = "America/Chicago";
    expect([when("2026-12-30T15:05:00Z", tz, T), when("2026-12-30T03:00:00Z", tz, T), when("2026-12-20T18:00:00Z", tz, T), when(null, tz, T)])
      .toEqual(["Today at 9:05 AM", "Yesterday at 9:00 PM", "Dec 20 at 12:00 PM", "—"]);
  });
  it("says when the weather protection is degraded", () => {
    const w = (problem: AwningWeather["problem"]) => weatherProblem({ problem } as AwningWeather);
    expect(w(null)).toBeNull();
    for (const p of ["none", "old", "no_forecast"] as const) expect(w(p)).toContain("degraded");
  });
  it("describes the history", () => {
    const e = (x: Partial<HistoryItem>) => eventText({ id: "1", at: "", awning: "front", ...x } as HistoryItem);
    expect(e({ type: "movement", direction: "extend", seconds: 10, from: 0, to: 50 })).toBe("Extended for 10.0 s, 0% to 50%");
    expect(e({ type: "movement", direction: "retract", seconds: null, from: null, to: null })).toBe("Retracted, time not known, ? to ?");
    expect(e({ type: "resumed", seconds: 240 })).toBe("Motor status back after 4 min");
    expect(e({ type: "confirmed", as: "custom", position: 40 })).toBe("Position set to 40%");
  });
});

describe("how good the estimate is", () => {
  it("puts the comparisons into words", () => {
    expect(figuresText({ count: 0, bias: null, typical: null, worst: null, within: 0 })).toBe("No comparison yet");
    expect(figuresText({ count: 1, bias: -2, typical: 2, worst: 2, within: 1 })).toBe("Off by −2.0 points, seen once");
    expect(figuresText({ count: 3, bias: 4.1, typical: 4.1, worst: 5.2, within: 2 })).toBe("Usually off by 4.1 points, at most 5.2, mostly further in");
    expect(travelText({ points: 1, needed: 4, result: "too_few", bulge: null })).toContain("1 of 4 looks");
    expect(travelText({ points: 4, needed: 4, result: "uneven", bulge: -7.5 })).toContain("8 points less far");
  });
});

describe("awning calibration", () => {
  const run = (x: Partial<Cycle>) => ({ id: "1", session: "a", direction: "extend", seconds: 23.91, parts: 1, continuous: true, choice: "auto", used: true, flags: [], diff_pct: 0, at: "2026-12-30T10:00:00Z", by: "Luke", ...x }) as Cycle;
  it("asks for a review of an interrupted outlier until somebody has decided", () => {
    const odd = run({ seconds: 29.04, parts: 2, continuous: false, used: false, flags: ["interrupted", "outlier"], diff_pct: 21.5 });
    expect(cycleNote(run({}))).toBeNull();
    expect(cycleNote(odd)).toEqual({ text: "Please review: far from the others (+21.5%), not counted, an uninterrupted one is better", review: true });
    expect(cycleNote({ ...odd, choice: "exclude" })?.review).toBe(false);
    expect(cycleNote({ ...odd, choice: "use", used: true })).toEqual({ text: "Far from the others (+21.5%), counted by hand", review: false });
  });
  it("keeps a first run after a rest apart, without asking for a review", () => {
    const first = run({ seconds: 26.1, used: false, flags: ["after_rest"], diff_pct: 12.7, first: true, rest_minutes: 38 });
    expect(cycleNote(first)).toEqual({ text: "First run after a rest, kept apart from the repeated ones (+12.7%)", review: false });
    expect([first, run({ first: false, rest_minutes: 1.4 }), run({ first: true, rest_minutes: 600 }), run({ first: false, rest_minutes: null })].map(restText))
      .toEqual(["First run after 38 min of rest", "1 min after the last one", "First run after 10 h of rest", null]);
  });
  it("says what a time is made of", () => {
    expect(basisText({ quality: "high", samples: 3, method: "median", sessions: 2 })).toBe("Median of 3 measurements from 2 sessions");
    expect([basisText({ quality: "low", samples: 1 }), basisText({ quality: "manual", samples: 0 })]).toEqual(["One measurement", "Entered by hand"]);
    expect([consistencyText({ consistency: "unknown", samples: 1, spread_pct: 0 }), consistencyText({ consistency: "good", samples: 2, spread_pct: 1.2 })]).toEqual(["Needs two measurements", "Good, varies by 1.2%"]);
  });
  it("numbers the sessions from the oldest and keeps every time on the axis", () => {
    const list = sessionsOf([run({ session: "b", at: "2026-12-30T12:00:00Z" }), run({ session: "a" }), run({ session: "a", id: "2" })]);
    expect(list.map((s) => [s.id, s.n, s.cycles.length])).toEqual([["b", 2, 1], ["a", 1, 2]]);
    const s = scaleOf([23.91, 29.04]);
    expect(s.at(23.91)).toBeGreaterThan(0);
    expect(s.at(29.04)).toBeLessThan(100);
    expect(Number.isFinite(scaleOf([24, 24]).at(24))).toBe(true);
  });
});

describe("an awning that is slower than its calibration", () => {
  const start = Date.parse("2026-12-31T16:00:00Z");
  const inwards = awning({ status: "moving", motor: "closing", start_position: 100, position: 100, full_seconds: 30.49, moving_since: "2026-12-31T16:00:00Z" });
  it("says still retracting instead of 0%, and does not draw it as in", () => {
    expect([percent(inwards, start + 29_000), headline(inwards, start + 29_000)]).toEqual(["≈ 5%", "Retracting now"]);
    const late = start + 32_000;
    expect([percent(inwards, late), headline(inwards, late), brief(inwards, late)]).toEqual(["?", "Still retracting", "Still retracting"]);
    expect(drawn(inwards, late).part).toBeGreaterThan(0.05);
  });
  it("does not call it probably retracted afterwards", () => {
    const a = awning({ status: "estimated_retracted", position: 0, doubtful: true, error: 23.7 });
    expect(headline(a)).toBe("May not be fully retracted");
    expect(errorText(a)).toMatch(/slower than its calibration/);
  });
  it("tells how much slower", () => {
    expect(speedText({ change_pct: 11.1, count: 2, widened_pct: 11.7 })).toBe("The last 2 full runs took about 11.1% longer than the calibrated times.");
    expect(speedText({ change_pct: null, count: 0, widened_pct: null })).toBeNull();
  });
});

describe("motor load", () => {
  it("never says that an awning is in", () => {
    const r = (x: Partial<LoadRun>) => loadText({ faults: [], rise: true, went_on_after_s: null, ...x } as LoadRun);
    expect([r({}), r({ rise: false, went_on_after_s: 0.27 }), r({ rise: null }), r({ faults: [0x1234] })])
      .toEqual(["Load rose at the end", "No rise at the end, went on after 0.3 s", "End not known", "Reported code 0x1234"]);
  });
  it("compares only with enough runs", () => {
    const t = (x: Partial<LoadSummary>) => trendText({ usual: 5.12, before: null, change: null, ...x } as LoadSummary);
    expect([t({ usual: null }), t({}), t({ before: 4.5, change: 0.138 }), t({ before: 5.12, change: 0 })])
      .toEqual(["Not known yet", "5.1 A. More runs are needed for a comparison", "5.1 A, 14% more than before (4.5 A)", "5.1 A, the same as before (5.1 A)"]);
  });
});
