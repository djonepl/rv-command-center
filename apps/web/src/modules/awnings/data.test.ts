import { describe, expect, it } from "vitest";
import { apron, brief, drawn, eventText, headline, livePosition, percent, stopwatch, weatherProblem, when } from "./data";
import type { Awning, AwningWeather, HistoryItem } from "./types";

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
