import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { installRemote, keyOf, move, type RemoteOptions } from "./remote";
import { pickFree, pickGrid, type Box } from "./spatial";
import { fillPlan, separate } from "./spread";

const at = (x: number, y: number, w = 100, h = 100): Box => ({ left: x, top: y, right: x + w, bottom: y + h });

describe("arrow geometry", () => {
  const grid = [0, 1, 2, 3, 4, 5, 6, 7, 8].map((i) => at((i % 3) * 110, Math.floor(i / 3) * 110));

  it("walks a 3 x 3 grid and stops at the edges", () => {
    expect(pickGrid(grid[4], grid, "left")).toBe(3);
    expect(pickGrid(grid[4], grid, "right")).toBe(5);
    expect(pickGrid(grid[4], grid, "up")).toBe(1);
    expect(pickGrid(grid[4], grid, "down")).toBe(7);
    expect(pickGrid(grid[2], grid, "right")).toBe(-1); // never wraps to the next row
    expect(pickGrid(grid[0], grid, "up")).toBe(-1);
  });

  it("goes down to the nearest item of a row with other widths", () => {
    const row = [at(0, 110, 200), at(210, 110, 200)];
    expect(pickGrid(at(230, 0), row, "down")).toBe(1);
    expect(pickGrid(at(0, 0), row, "down")).toBe(0);
  });

  it("reaches every floorplan marker in the direction pressed", () => {
    const from = at(100, 100, 10, 10);
    const list = [at(200, 110, 10, 10), at(150, 300, 10, 10), at(100, 40, 10, 10)];
    expect(pickFree(from, list, "right")).toBe(0);
    expect(pickFree(from, list, "down")).toBe(1);
    expect(pickFree(from, list, "up")).toBe(2);
    expect(pickFree(from, list, "left")).toBe(-1);
  });

  it("moves overlapping markers apart, inside the picture, the same way each time", () => {
    const items = [0, 1, 2].map(() => ({ x: 5, y: 5, w: 20, h: 20 }));
    const out = separate(items, 200, 100);
    for (let a = 0; a < 3; a++) {
      expect(out[a].x).toBeGreaterThanOrEqual(10);
      for (let b = a + 1; b < 3; b++) expect(Math.max(Math.abs(out[a].x - out[b].x), Math.abs(out[a].y - out[b].y))).toBeGreaterThan(19);
    }
    expect(separate(items, 200, 100)).toEqual(out);
    expect(separate([{ x: 50, y: 50, w: 20, h: 20 }], 200, 100)).toEqual([{ x: 50, y: 50 }]); // alone: exactly where it was placed
  });
});

describe("floorplan size", () => {
  it("fills the width, and stretches a picture only so far", () => {
    expect(fillPlan(1.78, 1800, 650)).toEqual({ w: 1800, h: 650 }); // the uploaded plan: 1.56 times wider
    expect(fillPlan(2.96, 1800, 650)).toEqual({ w: 1800, h: 650 }); // a wide one hardly changes
    expect(fillPlan(1, 1800, 650)).toEqual({ w: 1105, h: 650 });
    expect(fillPlan(8, 1600, 650)).toEqual({ w: 1600, h: 340 });
  });
});

describe("remote keys", () => {
  const key = (k: string, code = 0) => keyOf({ key: k, keyCode: code, ctrlKey: false, altKey: false, metaKey: false });
  it("understands browser names, and codes when there is no name", () => {
    expect([key("ArrowUp"), key("Enter"), key("Escape"), key("GoBack")]).toEqual(["up", "ok", "back", "back"]);
    expect([key("Unidentified", 23), key("Unidentified", 21), key("", 4)]).toEqual(["ok", "left", "back"]);
    expect(key("a", 65)).toBeNull();
    expect(keyOf({ key: "ArrowLeft", keyCode: 37, ctrlKey: false, altKey: true, metaKey: false })).toBeNull(); // browser shortcut
  });
});

describe("remote", () => {
  let root: HTMLElement, clock: number, remove: () => void, clicks: string[];
  let o: { [K in keyof RemoteOptions]: RemoteOptions[K] };
  const place = (id: string, b: Box, attrs = "") => `<button data-fid="${id}" data-box="${[b.left, b.top, b.right, b.bottom]}" ${attrs}></button>`;
  const press = (k: string, type = "keydown", repeat = false) => {
    const e = new KeyboardEvent(type, { key: k, repeat, bubbles: true, cancelable: true });
    window.dispatchEvent(e);
    return e;
  };
  const tap = (k: string) => { clock += 500; const e = press(k); clock += 50; press(k, "keyup"); return e; };
  const focus = (id: string) => root.querySelector<HTMLElement>(`[data-fid="${id}"]`)!.focus();
  const now = () => (document.activeElement as HTMLElement).dataset.fid;

  beforeEach(() => {
    clock = 1_000; clicks = [];
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
      const [left, top, right, bottom] = (this.dataset.box ?? "0,0,0,0").split(",").map(Number);
      return { left, top, right, bottom, width: right - left, height: bottom - top, x: left, y: top, toJSON: () => null } as DOMRect;
    });
    document.body.innerHTML = `<div id="r">
      <div data-group="page">${place("a", at(0, 0), "data-default")}${place("b", at(110, 0))}${place("b:more", at(190, 30, 20, 40), 'data-sub="b"')}</div>
      <nav data-group="nav">${place("nav:home", at(0, 200))}${place("nav:lights", at(110, 200), 'aria-current="page"')}</nav></div>`;
    root = document.getElementById("r")!;
    root.addEventListener("click", (e) => clicks.push((e.target as HTMLElement).dataset.fid!));
    o = { root: () => root, asleep: () => false, wake: vi.fn(), activity: vi.fn(), okBlockedUntil: () => 0, back: vi.fn(() => true), lastContent: () => null, restore: vi.fn() };
    remove = installRemote({ ...o, asleep: () => o.asleep(), okBlockedUntil: () => o.okBlockedUntil(), back: () => o.back(), lastContent: () => o.lastContent() }, window, () => clock);
  });
  afterEach(() => { remove(); vi.restoreAllMocks(); document.body.innerHTML = ""; });

  it("reaches the control inside a tile and comes back", () => {
    focus("b");
    tap("ArrowRight"); expect(now()).toBe("b:more");
    tap("ArrowLeft"); expect(now()).toBe("b");
    tap("ArrowLeft"); expect(now()).toBe("a");
  });

  it("goes down to the open tab and back up to where it was", () => {
    focus("a");
    tap("ArrowDown"); expect(now()).toBe("nav:lights");
    o.lastContent = () => "b";
    tap("ArrowUp"); expect(now()).toBe("b");
  });

  it("keeps the focus in an open dialog", () => {
    root.insertAdjacentHTML("beforeend", `<div data-scope>${place("d", at(0, 100))}</div>`);
    focus("d");
    expect(move(root, "up", null)).toBe(false);
    expect(now()).toBe("d");
  });

  it("sends one command however long OK is held", () => {
    focus("a");
    press("Enter");
    for (let i = 0; i < 20; i++) { clock += 50; press("Enter", "keydown", i % 2 === 0); } // some remotes don't mark repeats
    clock += 50; press("Enter", "keyup");
    expect(clicks).toEqual(["a"]);
    tap("Enter");
    expect(clicks).toEqual(["a", "a"]);
  });

  it("only wakes with the first press, also while it stays down", () => {
    let asleep = true;
    o.asleep = () => asleep;
    focus("a");
    press("Enter"); asleep = false;
    for (let i = 0; i < 5; i++) { clock += 50; press("Enter", "keydown", true); }
    press("Enter", "keyup");
    expect(o.wake).toHaveBeenCalledTimes(1);
    expect(clicks).toEqual([]);
    tap("Enter");
    expect(clicks).toEqual(["a"]);
  });

  it("ignores OK just after an alert has taken the focus", () => {
    focus("a");
    o.okBlockedUntil = () => clock + 100;
    tap("Enter"); expect(clicks).toEqual([]);
    o.okBlockedUntil = () => 0;
    tap("Enter"); expect(clicks).toEqual(["a"]);
  });

  it("leaves Back to the Android app only when there is nowhere to go back to", () => {
    expect(tap("Escape").defaultPrevented).toBe(true);
    o.back = () => false;
    expect(tap("Escape").defaultPrevented).toBe(false);
    expect(tap("x").defaultPrevented).toBe(false); // and never touches other keys
  });
});
