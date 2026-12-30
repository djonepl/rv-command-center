import { describe, expect, it } from "vitest";
import { pointIn, turnsFor, unrotate, type Angle } from "../../core/rotation";
import { clamp, fit, HOME, ICON, LABEL_SCALE, MARGIN, MAX_SCALE, originOf, placeMarkers, TOUCH, zoomTo, type Spot } from "./planView";

const AREA = { w: 844, h: 333 };
const BASE = fit(AREA, 1440 / 486);

describe("a turned view", () => {
  it("fills the long edge of an upright phone and is not turned again on a phone held sideways", () => {
    expect(turnsFor(390, 844)).toEqual([90, 270, 0]);
    expect(turnsFor(844, 390)[0]).toBe(0);
  });

  it("reads a finger in the view's own directions", () => {
    // A 390 x 844 screen: at 90° the view's top left corner is the screen's top right one.
    expect(unrotate(390, 0, 390, 844, 90)).toEqual({ x: 0, y: 0 });
    expect(unrotate(0, 844, 390, 844, 90)).toEqual({ x: 844, y: 390 });
    expect(unrotate(0, 844, 390, 844, 270)).toEqual({ x: 0, y: 0 });
    expect(unrotate(390, 844, 390, 844, 180)).toEqual({ x: 0, y: 0 });
    expect(unrotate(12, 34, 390, 844, 0)).toEqual({ x: 12, y: 34 });
  });

  it("gives an element's own width and height whatever the turn", () => {
    const el = { getBoundingClientRect: () => ({ left: 10, top: 20, width: 40, height: 200 }) } as Element;
    const at = (a: Angle) => pointIn({ clientX: 10, clientY: 120 }, el, a);
    expect(at(90)).toEqual({ x: 100, y: 40, width: 200, height: 40 });
    expect(at(0)).toEqual({ x: 0, y: 100, width: 40, height: 200 });
  });
});

describe("zoom and pan", () => {
  it("shows the whole plan with a margin at first", () => {
    expect(BASE.w).toBeCloseTo(AREA.w - 2 * MARGIN);
    const o = originOf(HOME, AREA, BASE);
    expect(o.x).toBeCloseTo(MARGIN);
    expect(o.y).toBeGreaterThanOrEqual(MARGIN);
  });

  it("keeps the spot between the fingers under them", () => {
    const from = { x: 500, y: 200 }, to = { x: 460, y: 180 };
    const v = zoomTo(HOME, 3, from, to, AREA, BASE);
    const before = originOf(HOME, AREA, BASE), after = originOf(v, AREA, BASE);
    expect((to.x - after.x) / (BASE.w * v.scale)).toBeCloseTo((from.x - before.x) / BASE.w);
    expect((to.y - after.y) / (BASE.h * v.scale)).toBeCloseTo((from.y - before.y) / BASE.h);
  });

  it("stays within its limits", () => {
    expect(zoomTo(HOME, 50, { x: 0, y: 0 }, { x: 0, y: 0 }, AREA, BASE).scale).toBe(MAX_SCALE);
    expect(zoomTo({ scale: 2, cx: 0.4, cy: 0.5 }, 0.2, { x: 0, y: 0 }, { x: 0, y: 0 }, AREA, BASE)).toEqual(HOME);
    const far = originOf(clamp({ scale: 3, cx: -4, cy: 9 }, AREA, BASE), AREA, BASE);
    expect(far.x).toBeCloseTo(MARGIN);
    expect(far.y + BASE.h * 3).toBeCloseTo(AREA.h - MARGIN);
  });
});

describe("markers", () => {
  const spots: Spot[] = [[45, 92], [48, 92], [51, 92], [45, 97], [40, 97], [55, 97], [33, 88], [30, 58], [32, 66], [35, 62], [2, 50], [97, 50]]
    .map(([x, y], i) => ({ id: `m${i}`, x, y, label: { w: 90, h: 38 } }));
  const boxes = (scale: number) => {
    const plan = { w: BASE.w * scale, h: BASE.h * scale };
    const placed = placeMarkers(spots, plan, scale);
    return spots.map((s) => {
      const p = placed.get(s.id)!, x = (s.x / 100) * plan.w + p.dx, y = (s.y / 100) * plan.h + p.dy, r = ICON / 2;
      return { side: p.side, shift: Math.hypot(p.dx, p.dy), x, y, box: [x - r - (p.side === "left" ? 90 : 0), y - (p.side ? 19 : r), x + r + (p.side === "right" ? 90 : 0), y + (p.side ? 19 : r)] };
    });
  };
  const clashes = (all: ReturnType<typeof boxes>) => all.flatMap((a, i) => all.slice(i + 1).filter((b) => a.box[0] < b.box[2] && b.box[0] < a.box[2] && a.box[1] < b.box[3] && b.box[1] < a.box[3])).length;

  it("are icons only, each with its own room for a finger, while the whole plan is shown", () => {
    const all = boxes(1);
    expect(all.every((m) => m.side === null)).toBe(true);
    all.forEach((a, i) => all.slice(i + 1).forEach((b) => expect(Math.max(Math.abs(a.x - b.x), Math.abs(a.y - b.y))).toBeGreaterThan(TOUCH - 2)));
  });

  it("show texts that cover nothing when zoomed in, and return to their true spots", () => {
    for (const scale of [LABEL_SCALE, 2.5, 4]) expect(clashes(boxes(scale))).toBe(0);
    const near = boxes(4);
    expect(near.filter((m) => m.side).length).toBeGreaterThan(boxes(LABEL_SCALE).filter((m) => m.side).length);
    expect(Math.max(...near.map((m) => m.shift))).toBeLessThan(Math.max(...boxes(1).map((m) => m.shift)));
  });
});
