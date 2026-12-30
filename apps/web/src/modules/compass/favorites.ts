import type { DeviceNow } from "./types";

export const MAX_FAVORITES = 5;

/** The favorite lights in the person's order. Until they pick some (or once none is left), the first lights of the dashboard. */
export function favoriteLights(lights: DeviceNow[], keys: string[]): DeviceNow[] {
  const picked = keys.map((k) => lights.find((d) => d.key === k)).filter((d): d is DeviceNow => !!d).slice(0, MAX_FAVORITES);
  return picked.length ? picked : lights.slice(0, MAX_FAVORITES);
}
