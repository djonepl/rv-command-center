import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { MobileLightingCard, rowStatus } from "./MobileLighting";
import { favoriteLights } from "./favorites";
import type { CompassNow, DeviceNow } from "./types";

const light = (key: string, over: Partial<DeviceNow> = {}): DeviceNow => ({
  key, kind: "switched_light", kind_label: "Light", submodule: "lighting", name: key, room: "Kitchen", icon: "bulb", order: 1, installed: "installed", enabled: true,
  dashboard: true, floorplan: null, entity_id: `light.${key}`, found: true, available: true, state: "off", unit: null, last_changed: null, reported_at: null,
  controls: ["on", "off"], raw_diagnostics: null, visible: true, can_control: true, control_blocked: null, control_role: "member", pending: null, is_on: false, ...over,
});
const LIGHTS = ["a", "b", "c", "d", "e", "f", "g"].map((k) => light(k, k === "b" ? { is_on: true, kind: "color_light", brightness_pct: 40, color: { mode: "hs", hs_color: [90, 80] } as DeviceNow["color"] } : {}));

function show(favorite_lights: string[]) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  qc.setQueryData(["compass", "current", false], NOW);
  qc.setQueryData(["cc", "mobile"], { favorite_lights, hidden_layers: [] });
  return render(<QueryClientProvider client={qc}><MemoryRouter><MobileLightingCard /></MemoryRouter></QueryClientProvider>);
}
const NOW = { devices: LIGHTS, scenes: [], health: { status: "healthy" } } as unknown as CompassNow;
const names = () => screen.getAllByRole("switch").map((e) => e.getAttribute("aria-label"));

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

describe("Lighting on a phone", () => {
  it("starts with the person's favorites in their order, or the first five", () => {
    expect(favoriteLights(LIGHTS, ["f", "gone", "a"]).map((d) => d.key)).toEqual(["f", "a"]);
    expect(favoriteLights(LIGHTS, []).map((d) => d.key)).toEqual(["a", "b", "c", "d", "e"]);
    expect(favoriteLights(LIGHTS, ["gone"])).toHaveLength(5);
  });

  it("says brightness, but no hue, in a row", () => {
    expect(rowStatus(LIGHTS[1])).toBe("40% brightness");
    expect(rowStatus(LIGHTS[0])).toBe("Off");
    expect(rowStatus(light("x", { available: false }))).toBe("Unavailable");
  });

  it("opens to every light and closes again", () => {
    show(["g", "b"]);
    expect(names()).toEqual(["g", "b"]);
    expect(screen.getByText("1 on")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: /Show all 7 lights/ }));
    expect(names()).toEqual(["g", "b", "a", "c", "d", "e", "f"]);
    fireEvent.click(screen.getByRole("button", { name: /Show favorites/ }));
    expect(names()).toEqual(["g", "b"]);
  });

  it("switches a light with its switch only, and offers more controls only where there are some", () => {
    const calls: string[] = [];
    vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => { calls.push(`${url} ${init?.body ?? ""}`); return new Response(JSON.stringify(url.includes("/command") ? LIGHTS[6] : NOW), { status: 200, headers: { "content-type": "application/json" } }); }));
    show(["g", "b"]);
    expect(screen.getAllByRole("button", { name: /brightness/ })).toHaveLength(1);
    fireEvent.click(screen.getByText("g"));
    expect(calls.filter((c) => c.includes("/command"))).toHaveLength(0);
    fireEvent.click(screen.getByRole("switch", { name: "g" }));
    return vi.waitFor(() => expect(calls.some((c) => c.includes("/devices/g/command") && c.includes('"on"'))).toBe(true));
  });
});
