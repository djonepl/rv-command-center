import { describe, expect, it } from "vitest";
import { splitRows } from "./Dashboard";

const wide = new Set(["fp", "tanks"]);
const half = new Set(["h1", "h2", "h3"]);

describe("splitRows", () => {
  it("keeps full-width cards exactly where the user put them", () => {
    expect(splitRows(["a", "fp", "b", "c", "d"], wide, 3)).toEqual([
      { kind: "cols", ids: ["a"] }, { kind: "wide", ids: ["fp"] }, { kind: "cols", ids: ["b", "c", "d"] },
    ]);
  });
  it("stacks two full-width cards in a row directly under each other", () => {
    expect(splitRows(["loc", "stay", "wx", "fp", "tanks", "net", "sl", "inv"], wide, 3)).toEqual([
      { kind: "cols", ids: ["loc", "stay", "wx"] }, { kind: "wide", ids: ["fp"] }, { kind: "wide", ids: ["tanks"] },
      { kind: "cols", ids: ["net", "sl", "inv"] },
    ]);
  });
  it("groups neighbouring half-width cards", () => {
    expect(splitRows(["h1", "h2", "a", "h3"], wide, 3, half)).toEqual([
      { kind: "half", ids: ["h1", "h2"] }, { kind: "cols", ids: ["a"] }, { kind: "half", ids: ["h3"] },
    ]);
  });
});
