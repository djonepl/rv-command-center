/** How far the floorplan picture may be stretched in one direction to fill the screen. */
export const MAX_STRETCH = 1.7;

/** The floorplan picture's size: it fills the space, stretched if needed, but never beyond recognition. */
export function fillPlan(ratio: number, w: number, h: number): { w: number; h: number } {
  return { w: Math.min(w, h * ratio * MAX_STRETCH), h: Math.min(h, (w / ratio) * MAX_STRETCH) };
}

export interface Spot { x: number; y: number; w: number; h: number }

/**
 * Moves overlapping boxes apart, a little at a time, and keeps them inside the picture. The order of
 * the input decides ties, so the same markers always end up in the same places. x and y are centers.
 */
export function separate(items: Spot[], width: number, height: number, space = 0): { x: number; y: number }[] {
  const at = items.map((s) => ({ x: s.x, y: s.y }));
  const keepIn = (i: number) => {
    const { w, h } = items[i];
    at[i].x = Math.max(w / 2, Math.min(Math.max(w / 2, width - w / 2), at[i].x));
    at[i].y = Math.max(h / 2, Math.min(Math.max(h / 2, height - h / 2), at[i].y));
  };
  at.forEach((_, i) => keepIn(i));
  for (let round = 0; round < 60; round++) {
    let moved = false;
    for (let a = 0; a < items.length; a++) {
      for (let b = a + 1; b < items.length; b++) {
        const dx = at[b].x - at[a].x, dy = at[b].y - at[a].y;
        const ox = (items[a].w + items[b].w) / 2 + space - Math.abs(dx), oy = (items[a].h + items[b].h) / 2 + space - Math.abs(dy);
        if (ox <= 0.5 || oy <= 0.5) continue;
        moved = true;
        // Along the shorter way out; exactly on top of each other goes sideways.
        if (ox <= oy) { const s = (dx < 0 ? -1 : 1) * ox / 2; at[a].x -= s; at[b].x += s; }
        else { const s = (dy < 0 ? -1 : 1) * oy / 2; at[a].y -= s; at[b].y += s; }
        keepIn(a); keepIn(b);
      }
    }
    if (!moved) break;
  }
  return at;
}
