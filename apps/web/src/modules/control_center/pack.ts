/**
 * Dashboard packing: cards on a grid of equal columns, in the user's order, with no holes.
 *
 * Each card spans 1 column, 2 columns ("wide") or the whole row ("full"). Full-width cards cut the
 * board into bands; inside a band the cards are packed skyline style: each card goes to the lowest
 * spot where it fits, leftmost first, preferring spots that leave no unfillable hole. Then cards are
 * stretched down so every column of the band ends at the same line. A card above a gap grows into
 * it, so neighbouring cards always meet edge to edge and the band is a clean rectangle.
 *
 * A band with fewer cards than columns (two cards on a four-column board) is spread across the
 * whole width instead of leaving empty columns on the right.
 */

export type Span = 1 | 2 | "full";

export interface PackItem { id: string; span: Span; height: number }

export interface Placed { id: string; col: number; span: number; cols: number; top: number; height: number; band: number }

export interface Packed { items: Placed[]; height: number }

export function pack(items: PackItem[], cols: number, gap: number): Packed {
  const out: Placed[] = [];
  let y = 0;
  let band: PackItem[] = [];
  let bandNo = 0;
  let last = false;
  const flush = () => {
    if (band.length === 0) return;
    const r = packBand(band, cols, gap, y, bandNo++, last);
    out.push(...r.items);
    y = r.bottom + gap;
    band = [];
  };
  for (const it of items) {
    if (it.height <= 0) continue; // a card with nothing to show takes no space
    if (it.span === "full" || cols === 1) {
      flush();
      out.push({ id: it.id, col: 0, span: cols, cols, top: y, height: it.height, band: bandNo++ });
      y += it.height + gap;
    } else band.push(it);
  }
  last = true;
  flush();
  const height = out.reduce((m, p) => Math.max(m, p.top + p.height), 0);
  return { items: out, height };
}

function packBand(items: PackItem[], cols: number, gap: number, top: number, bandNo: number, last = false): { items: Placed[]; bottom: number } {
  // Spread a short band across the width: two normal cards on four columns become two halves.
  const want = items.reduce((n, it) => n + Math.min(it.span as number, cols), 0);
  const c = Math.max(1, Math.min(cols, want));
  const colBottom = Array<number>(c).fill(top); // where the next card in each column may start
  const owner = Array<number>(c).fill(-1); // index into placed of the lowest card in each column
  const placed: Placed[] = [];

  // A card above a gap can grow into it only when it is the lowest card in every column it covers.
  const growable = (j: number) => owner[j] !== -1 && (() => {
    const p = placed[owner[j]];
    for (let k = p.col; k < p.col + p.span; k++) if (owner[k] !== owner[j]) return false;
    return true;
  })();
  const grow = (idx: number, to: number) => {
    const p = placed[idx];
    if (to <= p.top + p.height) return;
    p.height = to - p.top;
    for (let k = p.col; k < p.col + p.span; k++) colBottom[k] = to + gap;
  };

  for (const it of items) {
    const span = Math.min(it.span as number, c);
    let best = -1, bestTop = Infinity, bestHoles = Infinity;
    for (let i = 0; i + span <= c; i++) {
      const at = Math.max(...colBottom.slice(i, i + span));
      let holes = 0;
      for (let j = i; j < i + span; j++) if (colBottom[j] < at && !growable(j)) holes += at - colBottom[j];
      if (holes < bestHoles || (holes === bestHoles && at < bestTop)) { best = i; bestTop = at; bestHoles = holes; }
    }
    // Close the gaps above the new card by growing the cards over them.
    for (let j = best; j < best + span; j++) if (colBottom[j] < bestTop && growable(j)) grow(owner[j], bestTop - gap);
    const idx = placed.push({ id: it.id, col: best, span, cols: c, top: bestTop, height: it.height, band: bandNo }) - 1;
    for (let j = best; j < best + span; j++) { colBottom[j] = bestTop + it.height + gap; owner[j] = idx; }
  }

  // Even out the bottom edge: the lowest card in each column grows to the band's bottom line. At the very
  // end of the board a card is not blown up to far more than its own size just to square the edge.
  const bottom = Math.max(...colBottom) - gap;
  for (let j = 0; j < c; j++) {
    if (colBottom[j] - gap >= bottom || !growable(j)) continue;
    const p = placed[owner[j]];
    if (last && bottom - (p.top + p.height) > Math.max(120, p.height * 0.6)) continue;
    grow(owner[j], bottom);
  }
  return { items: placed, bottom };
}

/** How many columns fit: kiosk tablets get 4 in landscape and 2 in portrait. */
export function columnsFor(width: number, minWidth: number, gap: number, max: number): number {
  return Math.max(1, Math.min(max, Math.floor((width + gap) / (minWidth + gap))));
}
