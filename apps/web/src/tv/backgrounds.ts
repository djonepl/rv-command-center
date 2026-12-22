import { useEffect, useState } from "react";
import bundled from "./assets/ambient-default.webp";
import type { Period } from "./sun";

/**
 * The picture behind the ambient screen. A bundled one always works; an optional static host (set by
 * an admin under Modules > Control Center) can add pictures per state and time of day:
 *   {"version": 1, "default": {"any": "default/any.png"}, "states": {"TX": {"sunset": "TX/sunset.webp"}}}
 * Paths are relative to the manifest's folder. Nothing is sent to the host except these requests.
 */
export type Slot = Period | "any";
export interface Manifest { default: Partial<Record<Slot, string>>; states: Record<string, Partial<Record<Slot, string>>> }

export const BUNDLED = bundled;
export const FETCH_TIMEOUT_MS = 6_000;
export const IMAGE_TIMEOUT_MS = 20_000;
export const MANIFEST_TTL_MS = 15 * 60_000;
const RETRY_FIRST_MS = 5 * 60_000;
const RETRY_MAX_MS = 60 * 60_000;
const BAD_IMAGE_MS = 60 * 60_000;
const SLOTS: Slot[] = ["sunrise", "day", "sunset", "night", "any"];

/** A plain relative picture path inside the manifest's folder; anything that could leave it is refused. */
export function safePath(p: unknown): p is string {
  return typeof p === "string" && p.length <= 200 && /^[A-Za-z0-9_][A-Za-z0-9_./-]*\.(png|jpe?g|webp|avif)$/i.test(p)
    && !p.split("/").some((s) => s === "" || s.startsWith("."));
}

function slots(v: unknown): Partial<Record<Slot, string>> {
  const out: Partial<Record<Slot, string>> = {};
  if (v && typeof v === "object") for (const s of SLOTS) { const p = (v as Record<string, unknown>)[s]; if (safePath(p)) out[s] = p; }
  return out;
}

export function parseManifest(raw: unknown): Manifest {
  const r = raw as { version?: unknown; default?: unknown; states?: unknown } | null;
  if (!r || typeof r !== "object" || r.version !== 1) throw new Error("manifest.json is not a version 1 backgrounds manifest");
  const states: Manifest["states"] = {};
  if (r.states && typeof r.states === "object") {
    for (const [k, v] of Object.entries(r.states)) if (/^[A-Za-z]{2}$/.test(k)) states[k.toUpperCase()] = slots(v);
  }
  return { default: slots(r.default), states };
}

/** Most to least specific: state + period, state, default + period, default. The bundled picture comes after all of them. */
export function candidates(m: Manifest | null, state: string | null, period: Period): string[] {
  const s = state ? m?.states[state] : undefined;
  const all = [s?.[period], s?.any, m?.default[period], m?.default.any].filter((p): p is string => !!p);
  return [...new Set(all)];
}

/** The folder address, or the reason it can't be used from this page. */
export function baseUrl(setting: string, page: string): { url: string } | { error: string } {
  let u: URL;
  try { u = new URL(setting.endsWith("/") ? setting : `${setting}/`, page); } catch { return { error: "The backgrounds address is not valid." }; }
  if (u.protocol !== "http:" && u.protocol !== "https:") return { error: "The backgrounds address must start with http:// or https://." };
  if (u.username || u.password) return { error: "The backgrounds address must not contain a password." };
  if (u.protocol === "http:" && new URL(page).protocol === "https:") return { error: "RVCC is open over HTTPS, so the backgrounds must be too." };
  u.search = ""; u.hash = "";
  return { url: u.href };
}

/** One small loader per address: remembers the manifest and failures, so a missing host is not asked again and again. */
export class BackgroundSource {
  private manifest: Manifest | null = null;
  private next = 0;
  private running: Promise<void> | null = null;
  private fails = 0;
  private bad = new Map<string, number>();
  private good: string | null = null; // the picture on screen: not downloaded again
  error: string | null = null;

  constructor(readonly base: string, private deps = { fetch: (u: string, i: RequestInit) => fetch(u, i), load: loadImage, now: () => Date.now() }) {}

  /** Lookups that overlap (the state becomes known while the manifest is on its way) wait for the same download. */
  private refresh(): Promise<void> {
    if (this.running) return this.running;
    if (this.deps.now() < this.next) return Promise.resolve();
    return (this.running = this.download().finally(() => { this.running = null; }));
  }

  private async download() {
    const ctl = new AbortController();
    const timer = setTimeout(() => ctl.abort(), FETCH_TIMEOUT_MS);
    try {
      const res = await this.deps.fetch(`${this.base}manifest.json`, { signal: ctl.signal, credentials: "omit", cache: "no-cache", referrerPolicy: "no-referrer" });
      if (!res.ok) throw new Error(`manifest.json: HTTP ${res.status}`);
      this.manifest = parseManifest(await res.json());
      this.error = null;
      this.fails = 0;
      this.next = this.deps.now() + MANIFEST_TTL_MS;
    } catch (err) {
      this.error = ctl.signal.aborted ? "The backgrounds address did not answer in time."
        : err instanceof TypeError ? "The backgrounds address can't be reached, or it does not allow this page (CORS)."
        : err instanceof SyntaxError ? "manifest.json is not valid JSON." : err instanceof Error ? err.message : "Unknown error";
      this.next = this.deps.now() + Math.min(RETRY_MAX_MS, RETRY_FIRST_MS * 2 ** this.fails++);
    } finally {
      clearTimeout(timer);
    }
  }

  /** The best picture that really loads, or null for the bundled one. */
  async pick(state: string | null, period: Period): Promise<string | null> {
    await this.refresh();
    for (const path of candidates(this.manifest, state, period)) {
      const url = this.base + path;
      if ((this.bad.get(url) ?? 0) > this.deps.now()) continue;
      if (url === this.good) return url;
      if (await this.deps.load(url)) return (this.good = url);
      this.bad.set(url, this.deps.now() + BAD_IMAGE_MS);
      if (this.bad.size > 50) this.bad.delete(this.bad.keys().next().value!);
      this.error = `${path} could not be loaded.`;
    }
    return null;
  }
}

/** Downloads and decodes a picture, so the swap never shows a half-drawn one. */
export function loadImage(url: string): Promise<boolean> {
  return new Promise((resolve) => {
    const img = new Image();
    const done = (ok: boolean) => { clearTimeout(t); img.onload = img.onerror = null; resolve(ok); };
    const t = setTimeout(() => { done(false); img.src = ""; }, IMAGE_TIMEOUT_MS);
    img.referrerPolicy = "no-referrer";
    img.onload = () => (img.decode ? img.decode().then(() => done(true), () => done(false)) : done(true));
    img.onerror = () => done(false);
    img.src = url;
  });
}

const sources = new Map<string, BackgroundSource>();

export interface Background { url: string; error: string | null; custom: boolean }

/** Re-evaluated when the state, the period or the address changes, and every 15 minutes. Keeps the last good picture meanwhile. */
export function useBackground(setting: string, enabled: boolean, state: string | null, period: Period): Background {
  const [bg, setBg] = useState<Background>({ url: BUNDLED, error: null, custom: false });
  const active = enabled && setting.trim() !== "";
  useEffect(() => {
    if (!active) { setBg({ url: BUNDLED, error: null, custom: false }); return; }
    const base = baseUrl(setting.trim(), window.location.href);
    if ("error" in base) { setBg({ url: BUNDLED, error: base.error, custom: false }); return; }
    let src = sources.get(base.url);
    if (!src) { sources.clear(); sources.set(base.url, (src = new BackgroundSource(base.url))); }
    let stop = false;
    const run = async () => {
      const url = await src.pick(state, period);
      if (!stop) setBg({ url: url ?? BUNDLED, error: src.error, custom: url !== null });
    };
    void run();
    const t = setInterval(() => void run(), MANIFEST_TTL_MS + 1_000);
    return () => { stop = true; clearInterval(t); };
  }, [active, setting, state, period]);
  return bg;
}
