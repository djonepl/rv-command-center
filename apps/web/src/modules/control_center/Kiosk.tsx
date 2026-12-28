import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useMe, useSystemInfo } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { AlertBell } from "./AlertBell";
import { useRealtime } from "../../core/realtime";
import { CardGrid } from "./Dashboard";
import { useCCSettings, useControlCenterLiveSync, useLocationNow } from "./data";
import { RvSizeChip } from "../rv_info/RvSizeChip";
import { inWindow } from "./format";

const WALL_KEY = "rvcc:wall-display";

/** Whether this browser is the wall display. Stored per device, not per account. */
export const isWallDisplay = () => localStorage.getItem(WALL_KEY) === "1";
export const setWallDisplay = (on: boolean) => (on ? localStorage.setItem(WALL_KEY, "1") : localStorage.removeItem(WALL_KEY));

function useClock(ms = 1000) {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), ms);
    return () => clearInterval(t);
  }, [ms]);
  return now;
}

/** Ask the browser to keep the screen on (works over HTTPS; Fully Kiosk also has its own setting). */
function useWakeLock() {
  useEffect(() => {
    let lock: { release: () => Promise<void> } | null = null;
    const nav = navigator as Navigator & { wakeLock?: { request: (t: "screen") => Promise<{ release: () => Promise<void> }> } };
    const request = () => nav.wakeLock?.request("screen").then((l) => { lock = l; }).catch(() => undefined);
    request();
    const again = () => document.visibilityState === "visible" && request();
    document.addEventListener("visibilitychange", again);
    return () => {
      document.removeEventListener("visibilitychange", again);
      lock?.release().catch(() => undefined);
    };
  }, []);
}

/** Full-screen, glanceable dashboard for the wall tablet: big type, clock, dims at night. */
export function Kiosk() {
  useControlCenterLiveSync();
  useWakeLock();
  const navigate = useNavigate();
  const now = useClock();
  const settings = useCCSettings().data;
  const info = useSystemInfo().data;
  const loc = useLocationNow().data;
  const { connection } = useRealtime();
  const me = useMe().data;
  const [wokenAt, setWokenAt] = useState(0);

  const night = settings ? inWindow(now.getHours(), settings.night_dim_start, settings.night_dim_end) : false;
  const dimmed = night && now.getTime() - wokenAt > 60_000; // a tap brightens it for a minute

  useEffect(() => {
    // The wall display is always dark: easier to read across a room and kinder at night.
    const html = document.documentElement;
    const previous = html.dataset.theme;
    html.classList.add("kiosk-mode");
    html.dataset.theme = "dark";
    return () => {
      html.classList.remove("kiosk-mode");
      if (previous) html.dataset.theme = previous; else delete html.dataset.theme;
    };
  }, []);

  return (
    <div className={`kiosk ${dimmed ? "dimmed" : ""}`} onPointerDown={() => setWokenAt(Date.now())}>
      <header className="kiosk-head">
        <div>
          <div className="kiosk-clock">{now.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}</div>
          <div className="muted">{now.toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" })}{loc?.place ? ` · ${loc.place}` : ""}</div>
        </div>
        <span className="grow" />
        <RvSizeChip kiosk />
        {info?.demo_mode && <span className="badge demo">Demo data</span>}
        <span className={`badge conn-${connection}`}>● {connection === "online" ? "Live" : connection === "offline" ? "Server unreachable" : "Connecting"}</span>
        <AlertBell kiosk />
        {me && atLeast(me.role, "adult") && (
          <button className="kiosk-menu" onClick={() => navigate("/control-center?customize=1")}>Customize</button>
        )}
        <button className="kiosk-menu" onClick={() => navigate("/control-center")}>Menu</button>
      </header>
      {connection === "offline" && <div className="banner">Showing the last data received. It will update when the server is back.</div>}
      <CardGrid kiosk />
    </div>
  );
}

/**
 * On the wall display, return to the kiosk after a period without touches anywhere else,
 * so a family member who opened the checklist does not leave the tablet on that page.
 */
export function useKioskReturn(pathname: string) {
  const navigate = useNavigate();
  const seconds = useCCSettings(isWallDisplay()).data?.kiosk_return_seconds ?? 120;
  useEffect(() => {
    if (!isWallDisplay() || pathname.startsWith("/kiosk")) return;
    let timer = setTimeout(() => navigate("/kiosk"), seconds * 1000);
    const reset = () => {
      clearTimeout(timer);
      timer = setTimeout(() => navigate("/kiosk"), seconds * 1000);
    };
    const events = ["pointerdown", "keydown", "scroll"] as const;
    events.forEach((e) => window.addEventListener(e, reset, { passive: true }));
    return () => {
      clearTimeout(timer);
      events.forEach((e) => window.removeEventListener(e, reset));
    };
  }, [pathname, seconds, navigate]);
}
