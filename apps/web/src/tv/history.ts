import { useCallback, useLayoutEffect, useRef } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import type { Dialog } from "./context";
import { parseTvPath, tvPath, type Tab, type View } from "./routes";

/** Kept with each history entry, so Android's Back button and a page reload both keep their place. */
export interface TvState { depth: number; dialog?: Dialog; ambient?: boolean }

/**
 * TV navigation on top of the browser's history. Home is always at the bottom (depth 0): Back
 * closes a dialog, then leaves a detail page, then a tab, and at Home it is left to the Android app.
 */
export function useTvHistory(startView: Tab) {
  const location = useLocation();
  const navigate = useNavigate();
  const route = parseTvPath(location.pathname);
  const { profile, view, param } = route;
  const state = location.state as Partial<TvState> | null;
  const settled = typeof state?.depth === "number";
  const depth = settled ? state!.depth! : 0;
  const pending = useRef<string | null>(null); // the tab to show once history has gone back far enough
  const key = useRef("");

  useLayoutEffect(() => {
    if (key.current === location.key + location.pathname) return; // once per entry
    key.current = location.key + location.pathname;
    const home = tvPath(profile);
    if (!settled) {
      // Opened directly: put Home underneath, then the page that was asked for (or this TV's start screen).
      const to = !route.known ? null : view !== "home" ? tvPath(profile, view, param) : startView !== "home" ? tvPath(profile, startView) : null;
      navigate(home, { replace: true, state: { depth: 0 } satisfies TvState });
      if (to) navigate(to, { state: { depth: 1 } satisfies TvState });
    } else if (pending.current && depth === 1) {
      const to = pending.current;
      pending.current = null;
      navigate(to, { replace: true, state: { depth: 1 } satisfies TvState });
    }
  });

  const goTab = useCallback((tab: Tab, p?: string | null) => {
    const to = tvPath(profile, tab, p);
    if (tab === view && !state?.dialog && (p ?? null) === param) return;
    if (tab === "home") { if (depth > 0) navigate(-depth); return; }
    if (depth > 1) { pending.current = to; navigate(-(depth - 1)); return; }
    navigate(to, { replace: depth === 1, state: { depth: 1 } satisfies TvState });
  }, [profile, view, param, depth, state?.dialog, navigate]);

  const push = useCallback((to: string, extra: Partial<TvState> = {}) => navigate(to, { state: { depth: depth + 1, ...extra } satisfies TvState }), [navigate, depth]);
  const open = useCallback((v: View, p?: string | null) => push(tvPath(profile, v, p)), [push, profile]);
  const openDialog = useCallback((dialog: Dialog) => push(location.pathname, { dialog }), [push, location.pathname]);
  const startAmbient = useCallback(() => push(location.pathname, { dialog: state?.dialog, ambient: true }), [push, location.pathname, state?.dialog]);
  /** False at Home: there is nothing to go back to in here. */
  const back = useCallback(() => { if (depth > 0) navigate(-1); return depth > 0; }, [navigate, depth]);

  return { profile, view, param, settled: settled && !pending.current, dialog: state?.dialog ?? null, ambient: !!state?.ambient, depth, goTab, open, openDialog, startAmbient, back };
}
