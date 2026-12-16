import { describe, expect, it } from "vitest";
import { pack, type PackItem } from "./pack";

const G = 10;
const item = (id: string, height: number, span: PackItem["span"] = 1): PackItem => ({ id, span, height });
const byId = (items: ReturnType<typeof pack>["items"]) => Object.fromEntries(items.map((p) => [p.id, p]));

/** Every column of every band must be covered from its top to its bottom with no holes or overlaps. */
function assertNoHoles(r: ReturnType<typeof pack>) {
  const lastBand = Math.max(...r.items.map((p) => p.band));
  const bands = new Map<number, typeof r.items>();
  r.items.forEach((p) => bands.set(p.band, [...(bands.get(p.band) ?? []), p]));
  for (const [band, items] of bands) {
    const cols = items[0].cols;
    const top = Math.min(...items.map((p) => p.top));
    const bottom = Math.max(...items.map((p) => p.top + p.height));
    for (let c = 0; c < cols; c++) {
      const inCol = items.filter((p) => p.col <= c && c < p.col + p.span).sort((a, b) => a.top - b.top);
      let y = top;
      for (const p of inCol) {
        expect(p.top).toBe(y);
        y = p.top + p.height + G;
      }
      if (band !== lastBand) expect(y - G).toBe(bottom);
    }
  }
}

describe("pack", () => {
  it("keeps the user's order and fills each column to the same bottom line", () => {
    const r = pack([item("a", 100), item("b", 300), item("c", 200), item("d", 120), item("e", 90)], 3, G);
    const p = byId(r.items);
    expect([p.a.col, p.b.col, p.c.col]).toEqual([0, 1, 2]);
    expect(p.d.col).toBe(0); // under the shortest column
    assertNoHoles(r);
    const bottoms = r.items.map((x) => x.top + x.height);
    expect(new Set(bottoms.filter((b) => b === r.height)).size).toBe(1);
  });

  it("does not blow a card up far past its size at the end of the board", () => {
    const r = pack([item("tall", 900), item("small", 100)], 2, G);
    expect(byId(r.items).small.height).toBe(100);
  });

  it("puts full-width cards on their own row, in order", () => {
    const r = pack([item("a", 100), item("fp", 400, "full"), item("b", 100), item("c", 150), item("w", 50, "full")], 3, G);
    const p = byId(r.items);
    expect(p.fp).toMatchObject({ col: 0, span: 3, top: 110 });
    expect(p.b.top).toBe(520);
    expect(p.a).toMatchObject({ span: 1, cols: 1 }); // a lone card before a full one spreads across the row
    expect(p.b.cols).toBe(2);
    assertNoHoles(r);
  });

  it("spreads two cards across four columns instead of leaving empty columns", () => {
    const r = pack([item("np", 330), item("sl", 450)], 4, G);
    const p = byId(r.items);
    expect(p.np).toMatchObject({ cols: 2, col: 0, height: 450 });
    expect(p.sl).toMatchObject({ cols: 2, col: 1, height: 450 });
  });

  it("mixes wide and normal cards without holes", () => {
    const r = pack([item("a", 200), item("b", 120), item("w", 300, 2), item("c", 260), item("d", 80), item("e", 140, 2)], 4, G);
    assertNoHoles(r);
  });

  it("skips cards with nothing to show", () => {
    const r = pack([item("a", 100), item("gone", 0), item("b", 100)], 2, G);
    expect(r.items.map((p) => p.id)).toEqual(["a", "b"]);
  });

  it("stacks on one column", () => {
    const r = pack([item("a", 100), item("b", 50, 2)], 1, G);
    expect(r.items.map((p) => p.top)).toEqual([0, 110]);
    expect(r.height).toBe(160);
  });
});
