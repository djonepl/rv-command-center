import { useSyncExternalStore } from "react";
import { isWallDisplay } from "../modules/control_center/wall";

/**
 * A phone, upright or on its side. Tablets start at 744 px wide (iPad mini) and keep the normal cards; so does a
 * tablet whose height shrinks while its keyboard is open, because it stays wider than any phone.
 */
export const PHONE = "(max-width: 600px), (max-width: 960px) and (max-height: 500px) and (pointer: coarse)";

const query = () => (typeof window !== "undefined" && typeof window.matchMedia === "function" ? window.matchMedia(PHONE) : null);
const subscribe = (cb: () => void) => {
  const q = query();
  q?.addEventListener("change", cb);
  return () => q?.removeEventListener("change", cb);
};

/** True on phones only. Never on the wall display, whatever its size. */
export const useIsPhone = () => useSyncExternalStore(subscribe, () => (query()?.matches ?? false) && !isWallDisplay());
