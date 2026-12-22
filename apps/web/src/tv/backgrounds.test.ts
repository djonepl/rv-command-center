import { describe, expect, it, vi } from "vitest";
import type { LocationNow, WeatherNow } from "../modules/control_center/types";
import { BackgroundSource, baseUrl, candidates, MANIFEST_TTL_MS, parseManifest, safePath } from "./backgrounds";
import { minutesIn, periodAt, stateCode, sunTimes } from "./sun";

const M = { version: 1, default: { any: "default/any.png", night: "default/night.webp" }, states: { tx: { sunset: "TX/sunset.webp", any: "TX/any.webp" }, UT: {} } };

describe("manifest", () => {
  it("falls back from state and time of day to the general picture", () => {
    const m = parseManifest(M);
    expect(candidates(m, "TX", "sunset")).toEqual(["TX/sunset.webp", "TX/any.webp", "default/any.png"]);
    expect(candidates(m, "TX", "night")).toEqual(["TX/any.webp", "default/night.webp", "default/any.png"]);
    expect(candidates(m, "UT", "day")).toEqual(["default/any.png"]);
    expect(candidates(m, null, "day")).toEqual(["default/any.png"]);
    expect(candidates(null, "TX", "day")).toEqual([]);
  });

  it("refuses paths that leave its folder", () => {
    for (const bad of ["../x.png", "/x.png", "http://a/x.png", "//a/x.png", "a/../x.png", "x.svg", "a//b.png", "x.png?k=1", "a\\b.png", 5, null]) expect(safePath(bad)).toBe(false);
    expect(safePath("TX/sunset-2.webp")).toBe(true);
    expect(() => parseManifest({ version: 2 })).toThrow();
    expect(() => parseManifest(null)).toThrow();
  });

  it("checks the address", () => {
    expect(baseUrl("http://apps.home/backgrounds", "http://control.home/tv")).toEqual({ url: "http://apps.home/backgrounds/" });
    expect(baseUrl("/backgrounds/", "http://control.home/tv")).toEqual({ url: "http://control.home/backgrounds/" });
    expect(baseUrl("http://apps.home/b/", "https://control.home/tv")).toHaveProperty("error"); // browsers block that mix
    expect(baseUrl("http://a:b@apps.home/", "http://control.home/tv")).toHaveProperty("error");
    expect(baseUrl("file:///x/", "http://control.home/tv")).toHaveProperty("error");
  });
});

describe("loading", () => {
  const setup = (o: { ok?: boolean; bad?: string[] } = {}) => {
    const s = { clock: 0, ok: o.ok ?? true, bad: o.bad ?? [] };
    const fetch = vi.fn(async () => { if (!s.ok) throw new TypeError("failed"); return new Response(JSON.stringify(M)); });
    const load = vi.fn(async (u: string) => !s.bad.some((b) => u.endsWith(b)));
    return { s, fetch, load, src: new BackgroundSource("http://h/", { fetch, load, now: () => s.clock }) };
  };

  it("uses the next picture when one does not load, and does not ask for it again", async () => {
    const { src, load } = setup({ bad: ["TX/sunset.webp"] });
    expect(await src.pick("TX", "sunset")).toBe("http://h/TX/any.webp");
    expect(src.error).toContain("TX/sunset.webp");
    await src.pick("TX", "sunset");
    expect(load).toHaveBeenCalledTimes(2);
  });

  it("waits longer after each failure, then recovers", async () => {
    const { s, src, fetch } = setup({ ok: false });
    expect(await src.pick("TX", "day")).toBeNull();
    expect(src.error).toContain("CORS");
    s.clock += 60_000; await src.pick("TX", "day");
    expect(fetch).toHaveBeenCalledTimes(1);
    s.clock += 5 * 60_000; await src.pick("TX", "day");
    expect(fetch).toHaveBeenCalledTimes(2);
    s.clock += 6 * 60_000; await src.pick("TX", "day");
    expect(fetch).toHaveBeenCalledTimes(2);
    s.ok = true; s.clock += 5 * 60_000;
    expect(await src.pick("TX", "day")).toBe("http://h/TX/any.webp");
    expect(src.error).toBeNull();
  });

  it("lets a lookup that starts during the download wait for the same manifest", async () => {
    const { src, fetch } = setup();
    const [first, second] = await Promise.all([src.pick(null, "day"), src.pick("TX", "day")]);
    expect([first, second]).toEqual(["http://h/default/any.png", "http://h/TX/any.webp"]);
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("keeps the last manifest while the host is away", async () => {
    const { s, src } = setup();
    await src.pick("TX", "day");
    s.ok = false; s.clock += MANIFEST_TTL_MS;
    expect(await src.pick("TX", "day")).toBe("http://h/TX/any.webp");
    expect(src.error).not.toBeNull();
  });
});

describe("time of day and state", () => {
  const sun = { rise: 7 * 60 + 12, set: 17 * 60 + 27 };
  it("has 45 minutes either side of sunrise and sunset", () => {
    expect(periodAt(sun.rise - 46, sun)).toBe("night");
    expect(periodAt(sun.rise - 45, sun)).toBe("sunrise");
    expect(periodAt(sun.rise + 46, sun)).toBe("day");
    expect(periodAt(sun.set - 45, sun)).toBe("sunset");
    expect(periodAt(sun.set + 46, sun)).toBe("night");
    expect(periodAt(0, sun)).toBe("night");
  });

  it("uses the RV's time zone, not the TV's", () => {
    const t = new Date("2026-12-22T23:20:00Z");
    expect(minutesIn("America/Chicago", t)).toBe(17 * 60 + 20);
    expect(minutesIn("Not/AZone", t)).toBe(t.getHours() * 60 + t.getMinutes());
  });

  it("falls back from Weather to Location to fixed hours", () => {
    const w = { sunrise: "2026-12-22T07:12", sunset: "2026-12-22T17:27" };
    expect(sunTimes(w as WeatherNow, undefined)).toEqual({ ...sun, known: true });
    expect(sunTimes(undefined, w as LocationNow)).toEqual({ ...sun, known: true });
    expect(sunTimes(undefined, undefined).known).toBe(false);
  });

  it("reads the state code in any of its forms", () => {
    const loc = (a: object | null) => ({ address: a }) as unknown as LocationNow;
    expect(stateCode(loc({ state_code: "TX" }))).toBe("TX");
    expect(stateCode(loc({ state_code: "US-co" }))).toBe("CO");
    expect(stateCode(loc({ state: "New Mexico" }))).toBe("NM");
    expect(stateCode(loc({ state: "Ontario" }))).toBeNull();
    expect(stateCode(loc(null))).toBeNull();
    expect(stateCode(undefined)).toBeNull();
  });
});
