import { useEffect, useRef } from "react";
import type { Tab } from "./routes";

/** The pages shown in turn when page rotation is on. */
export const ROTATION: Tab[] = ["home", "floorplan", "lights", "climate", "utilities", "media"];
export const nextPage = (tab: Tab): Tab => ROTATION[(ROTATION.indexOf(tab) + 1) % ROTATION.length];

export interface IdleState {
  now: number; lastActivity: number; lastTurn: number;
  idleMinutes: number; rotateSeconds: number;
  ambient: boolean; dialog: boolean; alarm: boolean;
}

/** What an unattended TV does now. Alarms and open dialogs stop the rotation; an alarm stays visible over ambient. */
export function idleStep(s: IdleState): "ambient" | "rotate" | null {
  if (s.ambient) return null;
  const idle = s.now - s.lastActivity;
  if (s.idleMinutes > 0 && idle >= s.idleMinutes * 60_000) return "ambient";
  const every = s.rotateSeconds * 1_000;
  if (every > 0 && !s.dialog && !s.alarm && idle >= every && s.now - s.lastTurn >= every) return "rotate";
  return null;
}

type Watch = Pick<IdleState, "idleMinutes" | "rotateSeconds" | "ambient" | "dialog" | "alarm"> & { startAmbient: () => void; rotate: () => void };

export function useIdle(w: Watch) {
  const ref = useRef(w);
  ref.current = w;
  const at = useRef({ activity: Date.now(), turn: 0 });
  const activity = useRef(() => { at.current.activity = Date.now(); }).current;
  useEffect(() => {
    const t = setInterval(() => {
      if (document.visibilityState === "hidden") return;
      const step = idleStep({ now: Date.now(), lastActivity: at.current.activity, lastTurn: at.current.turn, ...ref.current });
      if (step === "ambient") ref.current.startAmbient();
      else if (step === "rotate") { at.current.turn = Date.now(); ref.current.rotate(); }
    }, 1_000);
    const seen = () => { if (document.visibilityState === "visible") activity(); }; // turning the TV on counts as using it
    document.addEventListener("visibilitychange", seen);
    for (const e of ["pointermove", "pointerdown", "wheel"]) window.addEventListener(e, activity, { passive: true });
    return () => {
      clearInterval(t);
      document.removeEventListener("visibilitychange", seen);
      for (const e of ["pointermove", "pointerdown", "wheel"]) window.removeEventListener(e, activity);
    };
  }, [activity]);
  return activity;
}
