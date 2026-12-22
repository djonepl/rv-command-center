import { useCallback, useState } from "react";
import { TABS, type Profile, type Tab } from "./routes";

/** Settings of one TV: kept in its browser, separately per account and profile. Nothing sensitive goes in here. */
export interface TvPrefs {
  startView: Tab;
  /** Minutes without a key before the ambient screen; 0 = never. */
  idleMinutes: number;
  ambientStyle: "photo" | "dark";
  /** Seconds between pages when nobody is using the TV; 0 = off. */
  rotateSeconds: number;
  /** Empty border on every side, in percent, for TVs that cut off the edges. */
  safeMargin: number;
  textScale: number;
  /** "" = work it out from the profile's name, else the RV's average. */
  room: string;
  locationBackgrounds: boolean;
  viewOnly: boolean;
  /** Buttons under the rooms on Lights: "all-off", "scene:<key>" or "" for an empty place. null = All off + the first scenes. */
  quick: string[] | null;
}

export const DEFAULT_PREFS: TvPrefs = {
  startView: "home", idleMinutes: 5, ambientStyle: "photo", rotateSeconds: 0, safeMargin: 0, textScale: 1, room: "",
  locationBackgrounds: true, viewOnly: false, quick: null,
};

export const IDLE_CHOICES = [0, 1, 2, 5, 10, 15, 30, 60];
export const ROTATE_CHOICES = [0, 15, 30, 60, 120];
export const MARGIN_CHOICES = [0, 1, 2, 3, 4, 5];
export const TEXT_CHOICES = [0.9, 1, 1.1, 1.2];
export const QUICK_SLOTS = 4;

const oneOf = <T,>(v: unknown, list: readonly T[], fallback: T): T => (list.includes(v as T) ? (v as T) : fallback);
const bool = (v: unknown, fallback: boolean) => (typeof v === "boolean" ? v : fallback);

/** Whatever was stored (older version, edited by hand), as valid settings. */
export function cleanPrefs(raw: unknown): TvPrefs {
  const r = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  const d = DEFAULT_PREFS;
  return {
    startView: oneOf(r.startView, TABS, d.startView),
    idleMinutes: oneOf(r.idleMinutes, IDLE_CHOICES, d.idleMinutes),
    ambientStyle: oneOf(r.ambientStyle, ["photo", "dark"] as const, d.ambientStyle),
    rotateSeconds: oneOf(r.rotateSeconds, ROTATE_CHOICES, d.rotateSeconds),
    safeMargin: oneOf(r.safeMargin, MARGIN_CHOICES, d.safeMargin),
    textScale: oneOf(r.textScale, TEXT_CHOICES, d.textScale),
    room: typeof r.room === "string" ? r.room.slice(0, 80) : d.room,
    locationBackgrounds: bool(r.locationBackgrounds, d.locationBackgrounds),
    viewOnly: bool(r.viewOnly, d.viewOnly),
    quick: Array.isArray(r.quick) ? r.quick.slice(0, QUICK_SLOTS).map((q) => (typeof q === "string" ? q.slice(0, 120) : "")) : null,
  };
}

export const prefsKey = (userId: string, profile: Profile) => `rvcc-tv:v1:${userId}:${profile}`;

export function loadPrefs(userId: string, profile: Profile): TvPrefs {
  try {
    return cleanPrefs(JSON.parse(localStorage.getItem(prefsKey(userId, profile)) ?? "null"));
  } catch {
    return { ...DEFAULT_PREFS };
  }
}

export function savePrefs(userId: string, profile: Profile, prefs: TvPrefs) {
  try {
    localStorage.setItem(prefsKey(userId, profile), JSON.stringify(prefs));
  } catch {
    // Storage full or blocked: the settings still apply until the page is reloaded.
  }
}

export function usePrefs(userId: string, profile: Profile) {
  const key = prefsKey(userId, profile);
  const [held, setHeld] = useState(() => ({ key, prefs: loadPrefs(userId, profile) }));
  const current = held.key === key ? held : { key, prefs: loadPrefs(userId, profile) };
  if (current !== held) setHeld(current); // another profile or account in the same page
  const update = useCallback((patch: Partial<TvPrefs>) => {
    setHeld((h) => {
      const prefs = cleanPrefs({ ...h.prefs, ...patch });
      savePrefs(userId, profile, prefs);
      return { key, prefs };
    });
  }, [key, userId, profile]);
  return [current.prefs, update] as const;
}
