import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { CompassNow, DeviceNow } from "../modules/compass/types";
import type { NetworkNow } from "../modules/control_center/types";
import type { PropaneNow } from "../modules/propane/types";
import type { SmartNow } from "../modules/smart_devices/types";
import type { TBBNow } from "../modules/tbb_power/types";
import { TvContext, type TvContextValue } from "./context";
import { idleStep, nextPage, ROTATION } from "./idle";
import * as m from "./model";
import { cleanPrefs, DEFAULT_PREFS, loadPrefs, savePrefs } from "./prefs";
import { isTvPath, parseTvPath, tvPath } from "./routes";
import { LightTile, quickActions } from "./views/Lights";

const dev = (p: Partial<DeviceNow>) => ({
  key: "k", kind: "dimmable_light", kind_label: "", submodule: "lighting", name: "Lamp", room: "Kitchen", icon: "bulb", order: 1, installed: "installed", enabled: true,
  dashboard: true, floorplan: null, entity_id: "light.x", found: true, available: true, state: "on", unit: null, last_changed: null, reported_at: null,
  controls: ["on", "off", "brightness"], raw_diagnostics: null, visible: true, can_control: true, control_blocked: null, control_role: "member", pending: null,
  is_on: true, brightness_pct: 78, last_brightness_pct: 78, ...p,
}) as DeviceNow;
const compass = (...devices: DeviceNow[]) => ({ devices, scenes: [], health: { label: "Gateway offline" } }) as unknown as CompassNow;
const tank = (key: string, tank_type: string, value: number | null) => dev({ key, name: key, kind: "holding_tank", tank_type, value, available: value !== null } as Partial<DeviceNow>);

describe("addresses", () => {
  it("reads profile, page and room", () => {
    expect(parseTvPath("/tv")).toEqual({ profile: "default", view: "home", param: null, known: true });
    expect(parseTvPath("/tv/bedroom/lights/Main%20Bath")).toEqual({ profile: "bedroom", view: "lights", param: "Main Bath", known: true });
    expect(parseTvPath("/tv/nothing")).toMatchObject({ view: "home", known: false });
    expect(tvPath("bedroom", "lights", "Main Bath")).toBe("/tv/bedroom/lights/Main%20Bath");
    expect([isTvPath("/tv"), isTvPath("/tv/lights"), isTvPath("/tvs"), isTvPath("/")]).toEqual([true, true, false, false]);
  });
});

describe("settings of one TV", () => {
  it("replaces anything invalid, and keeps TVs and accounts apart", () => {
    expect(cleanPrefs({ textScale: 9, idleMinutes: "x", startView: "nope", quick: ["a", 5, "c", "d", "e"], viewOnly: true })).toEqual({ ...DEFAULT_PREFS, viewOnly: true, quick: ["a", "", "c", "d"] });
    expect(cleanPrefs(null)).toEqual(DEFAULT_PREFS);
    savePrefs("u1", "bedroom", { ...DEFAULT_PREFS, safeMargin: 3 });
    expect(loadPrefs("u1", "bedroom").safeMargin).toBe(3);
    expect(loadPrefs("u1", "living-room").safeMargin).toBe(0);
    expect(loadPrefs("u2", "bedroom").safeMargin).toBe(0);
  });
});

describe("readings", () => {
  it("counts lights and says when some are missing", () => {
    expect(m.lightsSummary(compass(dev({}), dev({ key: "b", is_on: false })))).toMatchObject({ main: "1 on", sub: "" });
    expect(m.lightsSummary(compass(dev({ is_on: false }), dev({ key: "b", available: false, is_on: null })))).toMatchObject({ main: "None on", sub: "1 unavailable", tone: "warn" }); // not "All off"
    expect(m.lightsSummary(compass(dev({ available: false, is_on: null })))).toMatchObject({ main: "Unavailable", tone: "muted" });
    expect(m.lightsSummary(undefined)).toEqual(m.LOADING);
  });

  it("treats a relay on a switch entity like any light", () => {
    const [bath] = m.rooms(compass(dev({ key: "relay", kind: "switched_light", room: "Main Bath", entity_id: "switch.bath", brightness_pct: null })));
    expect(bath).toMatchObject({ name: "Main Bath", on: 1, state: "on", canControl: true });
    expect(m.lightText(bath.lights[0])).toBe("On");
  });

  it("shows five tanks as three bars: the fullest of each, unknown never as empty", () => {
    const five = [tank("Fresh", "fresh", 66), tank("Gray 1", "grey", 33), tank("Gray 2", "grey", null), tank("Black 1", "black", 0), tank("Black 2", "black", 100)];
    const list = m.tankList(compass(...five), undefined);
    expect(list.map((t) => t.value)).toEqual([66, 33, null, 0, 100]);
    const rows = m.tankRows(list);
    expect(rows.map((r) => [r.label, r.value, r.missing])).toEqual([["Fresh", 66, 0], ["Gray", 33, 1], ["Black", 100, 0]]);
    expect(m.tankNote(rows)).toBe("1 tank not reporting");
    expect(m.pct(null)).toBe("—");
  });

  it("puts the driver's propane first and hides a level that is not reported", () => {
    const t = (name: string, availability: string, percent: number) => ({ key: name, name, location: "", availability, percent, status: "normal" });
    const list = m.bottles({ tanks: [t("PSG Side Tank", "unavailable", 40), t("DRV Side Tank", "ok", 81)] } as unknown as PropaneNow);
    expect(list.map((b) => [b.side, b.value])).toEqual([["Driver", 81], ["Passenger", null]]);
  });

  it("never calls protection clear while a sensor is wet or silent", () => {
    const leak = (key: string, state: string) => ({ key, name: key, room: "", leak: { state, active: state === "wet", since: null } });
    const sum = (...d: object[]) => m.protectionSummary(m.guards({ devices: d } as unknown as SmartNow, undefined), true);
    expect(sum(leak("Sink", "dry"))).toMatchObject({ main: "All clear", tone: "ok" });
    expect(sum(leak("Sink", "dry"), leak("Bath", "unavailable"))).toMatchObject({ main: "1 offline", sub: "Bath", tone: "warn" });
    expect(sum(leak("Sink", "wet"), leak("Bath", "unavailable"))).toMatchObject({ main: "Leak", sub: "Sink", tone: "bad" });
    expect(sum()).toMatchObject({ main: "—", tone: "muted" });
    expect(m.protectionSummary([], false)).toEqual(m.LOADING);
  });

  it("keeps leak sensors together and doors together, after anything that needs a look", () => {
    const leak = (key: string, state: string) => ({ key, name: key, room: "", leak: { state, active: state === "wet", since: null } });
    const door = (key: string, state: string) => ({ key, name: key, room: "", contact: { state, open_since: null } });
    const devices = [door("Hatch", "closed"), leak("Sink", "dry"), door("Entry", "open"), leak("Bath", "dry"), door("Bay", "closed"), leak("Kitchen", "wet")];
    expect(m.guards({ devices } as unknown as SmartNow, undefined).map((g) => g.id)).toEqual(["Kitchen", "Entry", "Sink", "Bath", "Hatch", "Bay"]);
  });

  it("shows battery volts, never a percentage made from them", () => {
    const tbb = { devices: [{ key: "s", name: "Solar", kind: "solar_charger", status: "online", measures: [{ key: "battery_voltage", value: 13.28, status: "ok", unit: "V" }] }] } as unknown as TBBNow;
    const info = m.powerInfo([], tbb, undefined);
    expect(info).toMatchObject({ soc: null, volts: 13.28, shore: "unknown" });
    expect(m.powerSummary(info).main).toBe("13.3 V");
    expect(m.powerSummary(m.powerInfo([], undefined, undefined))).toMatchObject({ main: "—", tone: "muted" });
  });

  it("names the connection in use", () => {
    const net = (active_wan: string | null, wans: object[] = []) => ({ status: "live", active_wan, wans }) as unknown as NetworkNow;
    expect(m.internetSummary(net("Starlink", [{ name: "Starlink", state: "up", latency_ms: 31.4 }]))).toMatchObject({ main: "Starlink", sub: "31 ms", kind: "satellite" });
    expect(m.internetSummary(net("T-Mobile", [{ name: "T-Mobile", state: "up", carrier: "T-Mobile" }]))).toMatchObject({ main: "Cellular", sub: "T-Mobile" });
    expect(m.internetSummary(net(null))).toMatchObject({ main: "Offline", tone: "bad" });
  });

  it("matches the TV's room to its profile", () => {
    expect(m.roomFor("", "living-room", ["Bedroom", "Living Room"])).toBe("Living Room");
    expect(m.roomFor("", "bunkroom", ["Bunk Room"])).toBe("Bunk Room");
    expect(m.roomFor("Gone", "bedroom", ["Bedroom"])).toBeNull();
    expect(m.roomFor("", "default", ["Bedroom"])).toBeNull();
  });
});

describe("an unattended TV", () => {
  const s = { now: 600_000, lastActivity: 0, lastTurn: 0, idleMinutes: 5, rotateSeconds: 0, ambient: false, dialog: false, alarm: false };
  it("goes ambient after its own time, or never", () => {
    expect(idleStep(s)).toBe("ambient");
    expect(idleStep({ ...s, lastActivity: 400_000 })).toBeNull();
    expect(idleStep({ ...s, idleMinutes: 0 })).toBeNull();
    expect(idleStep({ ...s, ambient: true })).toBeNull();
  });
  it("turns pages, but not over a dialog or an alarm", () => {
    const r = { ...s, idleMinutes: 0, rotateSeconds: 30 };
    expect(idleStep(r)).toBe("rotate");
    expect(idleStep({ ...r, dialog: true })).toBeNull();
    expect(idleStep({ ...r, alarm: true })).toBeNull();
    expect(idleStep({ ...r, lastTurn: 590_000 })).toBeNull();
    expect(ROTATION.map(nextPage)).toEqual([...ROTATION.slice(1), "home"]);
    expect(nextPage("settings")).toBe("home");
  });
});

describe("switching", () => {
  afterEach(() => { cleanup(); vi.unstubAllGlobals(); });
  const show = (d: DeviceNow, ctx: Partial<TvContextValue> = {}) => {
    const calls = vi.fn(async (_url: string, _init?: RequestInit) => new Response("{}", { status: 200, headers: { "content-type": "application/json" } }));
    vi.stubGlobal("fetch", calls);
    const value = { prefs: DEFAULT_PREFS, blocked: null, toast: vi.fn(), openDialog: vi.fn(), ...ctx } as unknown as TvContextValue;
    render(<MemoryRouter><QueryClientProvider client={new QueryClient()}><TvContext.Provider value={value}><LightTile d={d} /></TvContext.Provider></QueryClientProvider></MemoryRouter>);
    fireEvent.click(screen.getByRole("button"));
    const posts = () => calls.mock.calls.filter(([, i]) => i?.method && i.method !== "GET");
    return { value, posts };
  };
  const relay = { kind: "switched_light", controls: ["on", "off"], brightness_pct: null } as Partial<DeviceNow>;

  it("sends one command for a relay light", async () => {
    const { posts } = show(dev(relay));
    await vi.waitFor(() => expect(posts()).toHaveLength(1));
    expect(posts()[0][0]).toContain("/k/");
    expect(String(posts()[0][1]?.body)).toContain("off");
  });
  it("sends nothing for an account that may only look, and says why", async () => {
    const { posts, value } = show(dev({ ...relay, can_control: false, control_blocked: { code: "role", message: "Your account can't control lights." } as DeviceNow["control_blocked"] }));
    await new Promise((r) => setTimeout(r, 20));
    expect(posts()).toHaveLength(0);
    expect(value.toast).toHaveBeenCalledWith("Your account can't control lights.", expect.anything());
  });
  it("sends nothing while disconnected or set to view only", async () => {
    const { posts, value } = show(dev(relay), { blocked: "Not connected to RVCC. Nothing was switched." });
    await new Promise((r) => setTimeout(r, 20));
    expect(posts()).toHaveLength(0);
    expect(value.toast).toHaveBeenCalledWith("Not connected to RVCC. Nothing was switched.", expect.anything());
  });
  it("opens brightness for a dimmable light instead of switching it", () => {
    const { posts, value } = show(dev({}));
    expect(value.openDialog).toHaveBeenCalledWith({ type: "light", key: "k" });
    expect(posts()).toHaveLength(0);
  });
  it("offers only scenes that still exist", () => {
    const scenes = ["movie", "night"].map((key) => ({ key, name: key })) as never;
    expect(quickActions(scenes, null).map((q) => q.id)).toEqual(["all-off", "scene:movie", "scene:night"]);
    expect(quickActions(scenes, ["scene:gone", "scene:night", ""]).map((q) => q.id)).toEqual(["scene:night"]);
  });
});
