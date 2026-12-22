/**
 * Where the focus goes for an arrow key. Pure geometry, so every move is repeatable and testable.
 * remote.ts turns the elements on screen into rectangles and applies the answer.
 */
export type Dir = "up" | "down" | "left" | "right";
export interface Box { left: number; top: number; right: number; bottom: number }

const cx = (b: Box) => (b.left + b.right) / 2;
const cy = (b: Box) => (b.top + b.bottom) / 2;
const vertical = (d: Dir) => d === "up" || d === "down";

/** How far `to` lies beyond `from` in the direction: edge to edge, or null when it is not on that side. */
function gap(from: Box, to: Box, dir: Dir): number | null {
  const ahead = dir === "right" ? cx(to) - cx(from) : dir === "left" ? cx(from) - cx(to) : dir === "down" ? cy(to) - cy(from) : cy(from) - cy(to);
  if (ahead <= 1) return null;
  const g = dir === "right" ? to.left - from.right : dir === "left" ? from.left - to.right : dir === "down" ? to.top - from.bottom : from.top - to.bottom;
  const size = Math.min(vertical(dir) ? from.bottom - from.top : from.right - from.left, vertical(dir) ? to.bottom - to.top : to.right - to.left);
  return g < -size / 2 ? null : Math.max(0, g); // overlapping by more than half: beside it, not beyond it
}

/** Shared length on the other axis, as a share of the smaller box. */
function overlap(a: Box, b: Box, dir: Dir): number {
  const [a0, a1, b0, b1] = vertical(dir) ? [a.left, a.right, b.left, b.right] : [a.top, a.bottom, b.top, b.bottom];
  return Math.max(0, Math.min(a1, b1) - Math.max(a0, b0)) / Math.max(1, Math.min(a1 - a0, b1 - b0));
}

/**
 * Rows and columns: left and right stay in the row; up and down take the nearest row, then the
 * closest item in it. Returns the index of the target, or -1 at the edge.
 */
export function pickGrid(from: Box, to: Box[], dir: Dir): number {
  const ahead = to.map((b, i) => ({ b, i, g: gap(from, b, dir) })).filter((c): c is { b: Box; i: number; g: number } => c.g !== null
    && (vertical(dir) || overlap(from, c.b, dir) > 0.25));
  if (!ahead.length) return -1;
  const nearest = ahead.reduce((m, c) => (c.g < m.g ? c : m));
  const tolerance = (vertical(dir) ? nearest.b.bottom - nearest.b.top : nearest.b.right - nearest.b.left) * 0.5;
  const line = ahead.filter((c) => c.g <= nearest.g + tolerance);
  const off = (b: Box) => (vertical(dir) ? Math.abs(cx(b) - cx(from)) : Math.abs(cy(b) - cy(from)));
  return line.reduce((m, c) => {
    const d = off(c.b) - off(m.b);
    return d < -1 || (Math.abs(d) <= 1 && (c.g < m.g || (c.g === m.g && c.i < m.i))) ? c : m;
  }).i;
}

/** Scattered markers (the floorplan): the closest one roughly that way, else the closest on that side. */
export function pickFree(from: Box, to: Box[], dir: Dir): number {
  const x = cx(from), y = cy(from);
  let best = -1;
  let score = Infinity;
  for (const cone of [true, false]) {
    to.forEach((b, i) => {
      const dx = cx(b) - x, dy = cy(b) - y;
      const main = dir === "right" ? dx : dir === "left" ? -dx : dir === "down" ? dy : -dy;
      const side = Math.abs(vertical(dir) ? dx : dy);
      if (main <= 2 || (cone && side > main * 1.2)) return;
      const s = main + side * 2;
      if (s < score) { score = s; best = i; }
    });
    if (best >= 0) return best;
  }
  return best;
}
