import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { useMe, useModules } from "../core/hooks";
import { useRealtime } from "../core/realtime";
import { useCCSettings } from "../modules/control_center/data";
import type { Units } from "../modules/control_center/format";
import type { Alert } from "../modules/control_center/types";
import type { TvPrefs } from "./prefs";
import type { Profile, Tab, View } from "./routes";

export type Dialog =
  | { type: "light"; key: string } | { type: "sensor"; key: string } | { type: "camera"; key: string } | { type: "outlet"; key: string }
  | { type: "choice"; id: string };

export interface TvContextValue {
  profile: Profile;
  view: View;
  param: string | null;
  dialog: Dialog | null;
  prefs: TvPrefs;
  setPrefs: (p: Partial<TvPrefs>) => void;
  goTab: (tab: Tab, param?: string | null) => void;
  /** Opens a detail screen; Back returns here with the focus where it was. */
  open: (view: View, param?: string | null) => void;
  openDialog: (d: Dialog) => void;
  back: () => void;
  toast: (text: string, tone?: "info" | "bad") => void;
  /** Why nothing may be switched right now (connection, view-only), or null. */
  blocked: string | null;
  /** Marks an alert as seen, under the server's own rules (member or above). */
  acknowledge: (a: Alert) => void;
  startAmbient: () => void;
  background: { error: string | null; custom: boolean; configured: boolean };
}

export const TvContext = createContext<TvContextValue | null>(null);
export function useTv(): TvContextValue {
  const v = useContext(TvContext);
  if (!v) throw new Error("useTv outside the TV app");
  return v;
}

/** Which modules are on; screens only ask for data that exists. */
export function useOn() {
  const list = useModules().data;
  return useCallback((id: string) => !!list?.find((m) => m.id === id)?.enabled, [list]);
}

export const useUnits = (): Units => useCCSettings().data?.units ?? "imperial";
export const useUser = () => useMe().data ?? null;

export function useTick(ms: number): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(t);
  }, [ms]);
  return now;
}

/** The server sends something at least every 30 seconds; much longer silence means the link is gone. */
export const SILENT_MS = 75_000;

/** "ok", or why the readings may be old. */
export function useLink(): "ok" | "connecting" | "offline" {
  const { connection, lastContact } = useRealtime();
  const now = useTick(5_000);
  if (connection === "online") return lastContact && now - lastContact.getTime() > SILENT_MS ? "offline" : "ok";
  return connection;
}

/** Runs an action only when it is allowed now; otherwise says why. Nothing is ever stored for later. */
export function useAct() {
  const { blocked, toast } = useTv();
  return useCallback((allowed: boolean, reason: string | null | undefined, run: () => void) => {
    if (blocked) return toast(blocked, "bad");
    if (!allowed) return toast(reason || "This can't be controlled right now.", "bad");
    run();
  }, [blocked, toast]);
}
