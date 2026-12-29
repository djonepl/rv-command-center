/** /tv, /tv/<profile>, /tv[/<profile>]/<view>[/<param>]. The profile only selects this TV's settings; it grants nothing. */
export const PROFILES = ["living-room", "bedroom", "bunkroom"] as const;
export type Profile = "default" | (typeof PROFILES)[number];
export const PROFILE_LABEL: Record<Profile, string> = { default: "Default", "living-room": "Living room", bedroom: "Bedroom", bunkroom: "Bunkroom" };

export const TABS = ["home", "floorplan", "lights", "climate", "utilities", "media", "settings"] as const;
export type Tab = (typeof TABS)[number];
export const TAB_LABEL: Record<Tab, string> = {
  home: "Home", floorplan: "Floorplan", lights: "Lights", climate: "Climate", utilities: "Utilities", media: "Media", settings: "Settings",
};
export const DETAILS = ["weather", "power", "tanks", "water", "propane", "protection", "internet", "alerts"] as const;
export type View = Tab | (typeof DETAILS)[number];

export interface TvRoute { profile: Profile; view: View; param: string | null; known: boolean }

/** Which tab is underlined for a view. */
export const TAB_OF: Record<View, Tab> = {
  home: "home", floorplan: "floorplan", lights: "lights", climate: "climate", utilities: "utilities", media: "media", settings: "settings",
  weather: "home", alerts: "home", power: "utilities", tanks: "utilities", water: "utilities", propane: "utilities", protection: "utilities", internet: "utilities",
};

export const isTvPath = (pathname: string) => pathname === "/tv" || pathname.startsWith("/tv/");

export function parseTvPath(pathname: string): TvRoute {
  const parts = pathname.split("/").filter(Boolean).slice(1).map((p) => { try { return decodeURIComponent(p); } catch { return p; } });
  const profile = (PROFILES as readonly string[]).includes(parts[0]) ? (parts.shift() as Profile) : "default";
  const view = parts[0] ?? "home";
  const known = (TABS as readonly string[]).includes(view) || (DETAILS as readonly string[]).includes(view);
  return { profile, view: known ? (view as View) : "home", param: known ? parts[1] ?? null : null, known };
}

export function tvPath(profile: Profile, view: View = "home", param?: string | null): string {
  const base = profile === "default" ? "/tv" : `/tv/${profile}`;
  if (view === "home") return base;
  return `${base}/${view}${param ? `/${encodeURIComponent(param)}` : ""}`;
}
