import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import { LightTile, presetsFor } from "./LightControl";
import { scheduleText, shownState, stepLight } from "./data";
import type { CompassNow, DeviceNow, LightSchedule, LightStep } from "./types";

const step = (key: string, name: string, pct: number | null): LightStep => ({ key, name, entity_id: `light.${key}`, found: true, available: true, is_on: pct !== null, brightness_pct: pct, last_brightness_pct: pct, pending: null });
const schedule = (over: Partial<LightSchedule> = {}): LightSchedule => ({ mode: "automatic", paused: false, ends_at: null, remaining_seconds: null, minutes: 60, timer_entity: "timer.stair_manual", available: true, ...over });
const stairs = (over: Partial<DeviceNow> = {}) => ({
  key: "stair_lights", kind: "dimmable_light", submodule: "lighting", name: "Stair Lights", room: "Stairs", found: true, available: true, can_control: true, control_blocked: null, pending: null,
  is_on: true, brightness_pct: 20, last_brightness_pct: 20, effect_list: [], max_brightness_pct: 50, steps: [step("top", "Top", 40), step("middle", "Middle", 20), step("bottom", "Bottom", null)], schedule: schedule(), ...over,
}) as DeviceNow;

function show(d: DeviceNow) {
  const calls: [string, unknown][] = [];
  const now = { devices: [d], scenes: [] } as unknown as CompassNow;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => { if (init?.method === "POST") calls.push([url, init.body ? JSON.parse(String(init.body)) : null]); return new Response(JSON.stringify(init?.method === "POST" ? d : now), { status: 200, headers: { "content-type": "application/json" } }); }));
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  render(<QueryClientProvider client={qc}><LightTile d={d} onError={() => undefined} /></QueryClientProvider>);
  return calls;
}

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("Stair lights", () => {
  it("shows three steps, each with its own light, and no slider above 50%", () => {
    show(stairs());
    const art = screen.getAllByRole("img", { name: "Top step on 40%, Middle step on 20%, Bottom step off" });
    expect([...art[0].querySelectorAll("[data-step]")].map((g) => [g.getAttribute("data-step"), g.classList.contains("on")])).toEqual([["top", true], ["middle", true], ["bottom", false]]);
    const sliders = screen.getAllByRole("slider") as HTMLInputElement[];
    expect(sliders.map((s) => [s.getAttribute("aria-label"), s.max])).toEqual([
      ["Stair Lights brightness", "50"], ["Stair Lights: Top brightness", "50"], ["Stair Lights: Middle brightness", "50"], ["Stair Lights: Bottom brightness", "50"]]);
    expect(within(screen.getByRole("group", { name: "Stair Lights presets" })).getAllByRole("button").map((b) => b.textContent)).toEqual(["5%", "10%", "20%", "25%", "50%"]);
    expect(presetsFor(100)).toEqual([10, 25, 50, 75, 100]);
  });

  it("commands one step or all of them", async () => {
    const calls = show(stairs());
    fireEvent.click(screen.getByRole("switch", { name: "Stair Lights: Bottom" }));
    fireEvent.click(screen.getByRole("button", { name: "10%" }));
    await vi.waitFor(() => expect(calls).toHaveLength(2));
    expect(calls).toEqual([["/api/compass/devices/stair_lights/command", { step: "bottom", action: "on" }], ["/api/compass/devices/stair_lights/command", { action: "on", brightness_pct: 10 }]]);
  });

  it("offers to resume only while overridden, with the time left", async () => {
    show(stairs());
    expect(screen.getByRole("status").textContent).toBe("Automatic schedule active");
    expect(screen.queryByRole("button", { name: "Resume Automatic Schedule" })).toBeNull();
    cleanup();
    const calls = show(stairs({ schedule: schedule({ mode: "override", ends_at: new Date(Date.now() + 42 * 60_000 + 500).toISOString() }) }));
    expect(screen.getByRole("status").textContent).toBe("Manual override");
    expect(screen.getByText(/^4[12]:\d\d$/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Resume Automatic Schedule" }));
    await vi.waitFor(() => expect(calls[0]?.[0]).toBe("/api/compass/devices/stair_lights/resume"));
  });

  it("counts down and says when it does not know", () => {
    const now = Date.parse("2026-12-31T22:00:00Z");
    const left = (ends: string) => scheduleText(schedule({ mode: "override", ends_at: ends }), now).left;
    expect([left("2026-12-31T23:00:00Z"), left("2026-12-31T22:01:05+00:00"), left("2026-12-31T21:59:00Z")]).toEqual(["1:00:00", "1:05", "0:00"]);
    expect(scheduleText(schedule({ mode: "override", paused: true, remaining_seconds: 90 }), now).left).toBe("1:30");
    expect(scheduleText(schedule({ mode: "unknown", available: false }), now).note).toContain("timer.stair_manual");
  });

  it("shows a brightness above the limit as it is, but keeps the slider at the limit", () => {
    show(stairs({ brightness_pct: 80 }));
    expect((screen.getByRole("slider", { name: "Stair Lights brightness" }) as HTMLInputElement).value).toBe("50");
    expect(screen.getByText("80%", { selector: ".dimmer-pct" })).toBeTruthy();
  });

  it("lets a command for all steps show on every step", () => {
    const d = stairs({ pending: { action: "on", brightness_pct: 30, sent_at: "", status: "sent", error: null } });
    expect(d.steps!.map((s) => shownState(stepLight(d, s)))).toEqual(Array(3).fill({ on: true, brightness: 30 }));
  });
});
