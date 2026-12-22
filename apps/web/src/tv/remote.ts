import { useEffect, useRef } from "react";
import { pickFree, pickGrid, type Box, type Dir } from "./spatial";

/**
 * The TV remote: arrows, OK and Back as keyboard events, for the whole TV app in one place.
 *
 * Markup it understands:
 *   data-fid="..."          a focusable control with a stable name (focus survives live updates by it)
 *   data-group="..."        arrows stay inside a group first; data-free makes it a scattered one (floorplan)
 *   data-sub="<fid>"        a second control inside the control named <fid>, reached with Right from it
 *   data-adjust             Left and Right change its value ("tv-adjust" event) instead of moving
 *   data-pager              receives "tv-page" when Left or Right runs off its edge
 *   data-scope              an open dialog: focus stays inside (plus anything marked data-always)
 *   data-default            where focus goes the first time a screen opens
 */
export type Key = Dir | "ok" | "back";

const KEYS: Record<string, Key> = {
  ArrowUp: "up", ArrowDown: "down", ArrowLeft: "left", ArrowRight: "right", Up: "up", Down: "down", Left: "left", Right: "right",
  Enter: "ok", " ": "ok", Select: "ok", Accept: "ok",
  Escape: "back", Backspace: "back", GoBack: "back", BrowserBack: "back", Back: "back",
};
// Only for browsers that report no key name: DOM codes, then Android's own D-pad codes.
const CODES: Record<number, Key> = { 13: "ok", 23: "ok", 27: "back", 4: "back", 461: "back", 10009: "back", 37: "left", 38: "up", 39: "right", 40: "down", 19: "up", 20: "down", 21: "left", 22: "right" };

export function keyOf(e: Pick<KeyboardEvent, "key" | "keyCode" | "ctrlKey" | "altKey" | "metaKey">): Key | null {
  if (e.ctrlKey || e.altKey || e.metaKey) return null;
  if (e.key && e.key !== "Unidentified") return KEYS[e.key] ?? null;
  return CODES[e.keyCode] ?? null;
}

const SEL = "[data-fid]";
const visible = (el: HTMLElement) => { const r = el.getBoundingClientRect(); return r.width > 0 && r.height > 0; };
const box = (el: Element): Box => { const { left, top, right, bottom } = el.getBoundingClientRect(); return { left, top, right, bottom }; };
export const fidOf = (el: Element | null) => (el instanceof HTMLElement ? el.dataset.fid ?? null : null);

/** The controls the arrows may reach now: the open dialog's, or the whole screen's. */
export function reachable(root: HTMLElement): HTMLElement[] {
  const scopes = root.querySelectorAll<HTMLElement>("[data-scope]");
  const scope = scopes[scopes.length - 1];
  const all = [...root.querySelectorAll<HTMLElement>(SEL)].filter(visible);
  return scope ? all.filter((el) => scope.contains(el) || el.closest("[data-always]")) : all;
}

export function focusEl(el: HTMLElement | undefined | null): boolean {
  if (!el) return false;
  el.focus({ preventScroll: true });
  el.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  return document.activeElement === el;
}

export const byFid = (root: HTMLElement, fid: string | null | undefined) => (fid ? reachable(root).find((el) => el.dataset.fid === fid) : undefined);

/** Moves the focus. Returns false at an edge (nothing that way). */
export function move(root: HTMLElement, dir: Dir, lastContent: string | null): boolean {
  const all = reachable(root);
  const cur = all.find((el) => el === document.activeElement);
  if (!cur) return focusEl(all.find((el) => el.hasAttribute("data-default")) ?? all[0]);
  if (cur.hasAttribute("data-adjust") && (dir === "left" || dir === "right")) {
    cur.dispatchEvent(new CustomEvent("tv-adjust", { detail: dir === "right" ? 1 : -1 }));
    return true;
  }
  const owner = cur.dataset.sub ? all.find((el) => el.dataset.fid === cur.dataset.sub) : undefined;
  if (owner && dir === "left") return focusEl(owner);
  if (!owner && dir === "right") {
    const sub = all.find((el) => el.dataset.sub === cur.dataset.fid);
    if (sub) return focusEl(sub);
  }
  const from = owner ?? cur;
  const group = cur.closest<HTMLElement>("[data-group]");
  const others = all.filter((el) => el !== cur && el !== from && !el.dataset.sub);
  const pick = (list: HTMLElement[], free: boolean) => list[(free ? pickFree : pickGrid)(box(from), list.map(box), dir)];
  const inside = group ? others.filter((el) => group.contains(el)) : [];
  let to = pick(inside, !!group?.hasAttribute("data-free"));
  if (!to && (dir === "left" || dir === "right")) {
    const pager = cur.closest("[data-pager]");
    if (pager) {
      const ev = new CustomEvent("tv-page", { detail: { dir, from }, cancelable: true });
      pager.dispatchEvent(ev);
      if (ev.defaultPrevented) return true;
    }
  }
  if (!to) {
    const outside = others.filter((el) => !inside.includes(el));
    // Coming up from the bottom bar goes back to where you were on the page, else to its main control.
    if (dir === "up" && group?.dataset.group === "nav") to = (outside.find((el) => el.dataset.fid === lastContent) ?? outside.find((el) => el.hasAttribute("data-default")))!;
    to ??= pick(outside, false);
    // Going down into the bottom bar lands on the open tab.
    const nav = to?.closest<HTMLElement>('[data-group="nav"]');
    if (nav && nav !== group) to = nav.querySelector<HTMLElement>('[aria-current="page"]') ?? to;
  }
  return focusEl(to);
}

/** Two presses closer than this without a release in between are one held key (some remotes don't mark repeats). */
const HELD_MS = 350;
const ARROW_REPEAT_MS = 85;

export interface RemoteOptions {
  root: () => HTMLElement | null;
  /** The ambient screen is showing: the first press only wakes. */
  asleep: () => boolean;
  wake: () => void;
  activity: () => void;
  /** OK is ignored until this time (an alert just took the focus). */
  okBlockedUntil: () => number;
  /** Returns true when Back was used. False at the root lets the Android app or browser handle it. */
  back: () => boolean;
  lastContent: () => string | null;
  /** Nothing had focus (content still loading): put it somewhere sensible first. */
  restore: () => void;
}

/** Installs the one key handler. Every handled event is consumed; everything else passes through untouched. */
export function installRemote(o: RemoteOptions, target: Window = window, now: () => number = () => performance.now()): () => void {
  const last = new Map<Key, number>();
  const swallowed = new Set<Key>();
  let lastMove = -Infinity;
  const eat = (e: Event) => { e.preventDefault(); e.stopPropagation(); };

  const down = (e: KeyboardEvent) => {
    const key = keyOf(e);
    if (o.asleep()) {
      if (key) { swallowed.add(key); last.set(key, now()); eat(e); }
      o.activity();
      o.wake();
      return;
    }
    if (!key) return;
    const t = now();
    const held = e.repeat || t - (last.get(key) ?? -Infinity) < HELD_MS && last.has(key);
    last.set(key, t);
    o.activity();
    if (swallowed.has(key)) {
      if (held) return eat(e);
      swallowed.delete(key); // the release was never delivered
    }
    const root = o.root();
    if (!root) return;
    if (key === "back") {
      if (held) return eat(e);
      if (o.back()) eat(e);
      return;
    }
    eat(e);
    if (key === "ok") {
      if (held || t < o.okBlockedUntil()) return;
      const el = document.activeElement;
      if (el instanceof HTMLElement && el.dataset.fid && root.contains(el)) el.click();
      else o.restore();
      return;
    }
    if (held && t - lastMove < ARROW_REPEAT_MS) return;
    lastMove = t;
    if (!fidOf(document.activeElement)) return o.restore();
    move(root, key, o.lastContent());
  };
  const up = (e: KeyboardEvent) => {
    const key = keyOf(e);
    if (!key) return;
    last.delete(key);
    if (swallowed.delete(key) || key === "ok") eat(e); // a button must not click again on release
  };
  const blur = () => { last.clear(); swallowed.clear(); };
  target.addEventListener("keydown", down, true);
  target.addEventListener("keyup", up, true);
  target.addEventListener("blur", blur);
  return () => {
    target.removeEventListener("keydown", down, true);
    target.removeEventListener("keyup", up, true);
    target.removeEventListener("blur", blur);
  };
}

export function useRemote(options: RemoteOptions) {
  const ref = useRef(options);
  ref.current = options;
  useEffect(() => installRemote({
    root: () => ref.current.root(), asleep: () => ref.current.asleep(), wake: () => ref.current.wake(), activity: () => ref.current.activity(),
    okBlockedUntil: () => ref.current.okBlockedUntil(), back: () => ref.current.back(), lastContent: () => ref.current.lastContent(), restore: () => ref.current.restore(),
  }), []);
}
