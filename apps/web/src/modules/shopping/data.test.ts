import { describe, expect, it } from "vitest";
import { GROUP_ORDER, parseShorthand, sortItems, splitItems, syncState } from "./data";
import type { ShopItem, ShopList } from "./types";

const item = (uid: string, name: string, group_id: number, status: ShopItem["status"] = "needs_action"): ShopItem =>
  ({ uid, name, quantity: "", status, group_id, color: null });

const list = (items: ShopItem[], over: Partial<ShopList> = {}): ShopList => ({
  entity_id: "todo.x", name: "X", outstanding: 0, items, loaded: true, fetched_at: "2026-12-15T12:00:00Z", last_error: null,
  last_error_at: null, stale: false, syncing: false, categories: GROUP_ORDER.map((g) => ({ group_id: g, name: "", color: g ? "#123" : null })),
  can_edit: true, ha: { state: "connected", live: "connected" }, ...over,
});

describe("shopping", () => {
  it("reads the Milk:2 shorthand", () => {
    expect(parseShorthand("Milk:2")).toEqual({ name: "Milk", quantity: "2" });
    expect(parseShorthand("Ground beef: 2 lb")).toEqual({ name: "Ground beef", quantity: "2 lb" });
    expect(parseShorthand("Milk", "1 gallon")).toEqual({ name: "Milk", quantity: "1 gallon" });
    expect(parseShorthand("Eggs:")).toEqual({ name: "Eggs", quantity: "" });
  });
  it("orders by Buy Me a Pie's groups, then A–Z, uncategorized last", () => {
    const sorted = sortItems([item("1", "zucchini", 7), item("2", "Bread", 1), item("3", "apples", 7), item("4", "Tape", 0), item("5", "Milk", 12)],
      list([]).categories);
    expect(sorted.map((i) => i.name)).toEqual(["apples", "zucchini", "Bread", "Milk", "Tape"]);
  });
  it("splits purchased items and keeps them", () => {
    const { open, done } = splitItems(list([item("1", "Eggs", 15), item("2", "Bread", 1, "completed")]));
    expect(open.map((i) => i.name)).toEqual(["Eggs"]);
    expect(done.map((i) => i.name)).toEqual(["Bread"]);
  });
  it("says when the list is stale or offline", () => {
    expect(syncState(list([]), false, true)).toBe("live");
    expect(syncState(list([]), true, true)).toBe("syncing");
    expect(syncState(list([], { stale: true }), false, true)).toBe("stale");
    expect(syncState(list([], { ha: { state: "error", live: "disconnected" } }), false, true)).toBe("stale");
    expect(syncState(list([]), false, false)).toBe("offline");
  });
});
