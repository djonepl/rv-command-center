import type { Point } from "../../core/rotation";

/** What part of the plan is shown: the zoom, and which spot of the plan (0 to 1) is in the middle of the screen. */
export interface View { scale: number; cx: number; cy: number }
export interface Size { w: number; h: number }

export const HOME: View = { scale: 1, cx: 0.5, cy: 0.5 };
export const MAX_SCALE = 5;
export const DOUBLE_TAP_SCALE = 2.5;

/** Free space kept around the plan, so markers on its edge are never cut off. */
export const MARGIN = 20;

/** The plan at zoom 1: whole, and as large as fits. */
export function fit(area: Size, aspect: number): Size {
  const w = Math.max(1, Math.min(area.w - 2 * MARGIN, (area.h - 2 * MARGIN) * aspect));
  return { w, h: w / aspect };
}

/** Keeps the zoom in range and the plan on the screen: centered while it fits, never dragged further than its margin. */
export function clamp(v: View, area: Size, base: Size): View {
  const scale = Math.min(MAX_SCALE, Math.max(1, v.scale));
  const axis = (c: number, room: number, len: number) => {
    if (len + 2 * MARGIN <= room + 0.5) return 0.5;
    const half = (room / 2 - MARGIN) / len;
    return Math.min(1 - half, Math.max(half, c));
  };
  return { scale, cx: axis(v.cx, area.w, base.w * scale), cy: axis(v.cy, area.h, base.h * scale) };
}

/** Zoom to `scale` so that the spot of the plan that was under `from` ends up under `to` (both in the area's pixels). */
export function zoomTo(v: View, scale: number, from: Point, to: Point, area: Size, base: Size): View {
  const s = Math.min(MAX_SCALE, Math.max(1, scale));
  const fx = v.cx + (from.x - area.w / 2) / (base.w * v.scale);
  const fy = v.cy + (from.y - area.h / 2) / (base.h * v.scale);
  return clamp({ scale: s, cx: fx - (to.x - area.w / 2) / (base.w * s), cy: fy - (to.y - area.h / 2) / (base.h * s) }, area, base);
}

/** Where the plan's top left corner is in the area. */
export const originOf = (v: View, area: Size, base: Size): Point => ({
  x: area.w / 2 - v.cx * base.w * v.scale, y: area.h / 2 - v.cy * base.h * v.scale,
});

// ---- markers that don't cover each other --------------------------------------------------------------------------
/** A marker's round icon as drawn, and the square a finger may hit. */
export const ICON = 34;
export const TOUCH = 44;
/** From this zoom on, markers with room around them also show their name and reading. */
export const LABEL_SCALE = 1.6;

/** `x`, `y`: the true spot in % of the plan. `label`: size of the text beside the icon, when it is shown. */
export interface Spot { id: string; x: number; y: number; label: Size }
/** `dx`, `dy`: how far the marker is moved off its true spot, in pixels. `side`: where the text is, or null for the icon alone. */
export interface Placed { dx: number; dy: number; side: "right" | "left" | null }

const MAX_SHIFT = 56;
const EDGE = 3; // a marker's middle may be this far outside the picture; MARGIN leaves room for the rest

/**
 * Spread markers so each keeps its own 44 px to tap, close to its true spot, and give a text to those whose text
 * covers nothing. Zooming in moves the true spots apart, so markers return to them and more texts fit.
 */
export function placeMarkers(spots: Spot[], plan: Size, scale: number): Map<string, Placed> {
  const home = spots.map((s) => ({ x: (s.x / 100) * plan.w, y: (s.y / 100) * plan.h }));
  const at = home.map((p) => ({ ...p }));
  for (let round = 0; round < 160; round++) {
    let moved = false;
    for (let i = 0; i < at.length; i++) {
      for (let j = i + 1; j < at.length; j++) {
        const dx = at[j].x - at[i].x, dy = at[j].y - at[i].y;
        const ox = TOUCH - Math.abs(dx), oy = TOUCH - Math.abs(dy);
        if (ox <= 0.5 || oy <= 0.5) continue;
        // Apart along the shorter way out; markers on the very same spot go sideways.
        if (ox <= oy) { const m = (ox / 2) * (dx < 0 ? -1 : 1); at[i].x -= m; at[j].x += m; }
        else { const m = (oy / 2) * (dy < 0 ? -1 : 1); at[i].y -= m; at[j].y += m; }
        moved = true;
      }
    }
    at.forEach((p, i) => {
      const dx = p.x - home[i].x, dy = p.y - home[i].y;
      const far = Math.hypot(dx, dy);
      if (far > MAX_SHIFT) { p.x = home[i].x + (dx / far) * MAX_SHIFT; p.y = home[i].y + (dy / far) * MAX_SHIFT; }
      p.x = Math.min(plan.w + EDGE, Math.max(-EDGE, p.x));
      p.y = Math.min(plan.h + EDGE, Math.max(-EDGE, p.y));
    });
    if (!moved) break;
  }
  type Box = [number, number, number, number];
  const boxes: Box[] = at.map((p) => [p.x - ICON / 2, p.y - ICON / 2, p.x + ICON / 2, p.y + ICON / 2]);
  const free = (b: Box, self: number) => boxes.every((o, k) => k === self || b[2] + 3 <= o[0] || o[2] + 3 <= b[0] || b[3] + 3 <= o[1] || o[3] + 3 <= b[1]);
  const out = new Map<string, Placed>();
  spots.forEach((s, i) => {
    let side: Placed["side"] = null;
    if (scale >= LABEL_SCALE) {
      const p = at[i], half = Math.max(ICON, s.label.h) / 2;
      const right: Box = [p.x - ICON / 2, p.y - half, p.x + ICON / 2 + s.label.w, p.y + half];
      const left: Box = [p.x - ICON / 2 - s.label.w, p.y - half, p.x + ICON / 2, p.y + half];
      if (right[2] <= plan.w + MARGIN && free(right, i)) { side = "right"; boxes[i] = right; }
      else if (left[0] >= -MARGIN && free(left, i)) { side = "left"; boxes[i] = left; }
    }
    out.set(s.id, { dx: Math.round((at[i].x - home[i].x) * 10) / 10, dy: Math.round((at[i].y - home[i].y) * 10) / 10, side });
  });
  return out;
}
