import { useEffect, useLayoutEffect, useRef, type RefObject } from "react";
import { byFid, fidOf, focusEl, reachable } from "./remote";

/** The frame around the pages: focus there is never remembered as a place on the page. */
const FRAME = '[data-group="nav"], [data-group="header"], [data-always]';

/**
 * Keeps the focus somewhere useful: remembers it per screen and dialog, restores it on return, and
 * puts it back when a live update removes the focused control. `layer` names the current screen or dialog.
 */
export function useFocusKeeper(root: RefObject<HTMLElement | null>, layer: string) {
  const memory = useRef(new Map<string, string>());
  const layerRef = useRef(layer);
  const waiting = useRef(false); // the screen had nothing to focus yet (still loading), so the bottom bar holds the focus
  const placing = useRef(false);

  const api = useRef({
    lastContent: () => memory.current.get(layerRef.current) ?? null,
    restore: () => {
      const el = root.current;
      if (!el) return;
      const all = reachable(el);
      const content = all.filter((x) => !x.closest(FRAME));
      waiting.current = content.length === 0;
      const to = byFid(el, memory.current.get(layerRef.current)) ?? content.find((x) => x.hasAttribute("data-default")) ?? content[0]
        ?? all.find((x) => x.getAttribute("aria-current") === "page") ?? all[0];
      placing.current = true;
      focusEl(to);
      placing.current = false;
    },
  }).current;

  useLayoutEffect(() => {
    const same = layerRef.current === layer;
    layerRef.current = layer;
    const el = root.current, active = document.activeElement;
    // After choosing a tab the focus stays on the bottom bar, ready for the next tab.
    const stays = !waiting.current && active instanceof HTMLElement && el?.contains(active) && fidOf(active) !== null && (same || active.closest('[data-group="nav"], [data-always]')) && reachable(el).includes(active);
    if (!stays) api.restore();
  }, [layer, root, api]);

  useEffect(() => {
    const el = root.current;
    if (!el) return;
    const onFocus = (e: FocusEvent) => {
      const t = e.target as HTMLElement;
      const fid = fidOf(t);
      if (!placing.current) waiting.current = false; // someone moved on by themselves
      if (!fid || t.closest(FRAME)) return;
      memory.current.set(layerRef.current, t.dataset.sub ?? fid);
    };
    const check = () => {
      const active = document.activeElement;
      if (!active || active === document.body || !el.contains(active)) api.restore();
      else if (waiting.current && reachable(el).some((x) => !x.closest(FRAME))) api.restore();
    };
    const observer = new MutationObserver(check);
    observer.observe(el, { childList: true, subtree: true });
    el.addEventListener("focusin", onFocus);
    return () => { observer.disconnect(); el.removeEventListener("focusin", onFocus); };
  }, [root, api]);

  return api;
}
