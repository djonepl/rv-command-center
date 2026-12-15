import { describe, expect, it } from "vitest";
import { splitRows } from "./Dashboard";

const wide = new Set(["fp"]);

describe("splitRows", () => {
  it("puts a full-width card after a full row of column cards", () => {
    expect(splitRows(["a", "fp", "b", "c", "d"], wide, 3)).toEqual([
      { wide: false, ids: ["a", "b", "c"] }, { wide: true, ids: ["fp"] }, { wide: false, ids: ["d"] },
    ]);
  });
  it("keeps a full-width card first when it is first", () => {
    expect(splitRows(["fp", "a", "b"], wide, 3)).toEqual([{ wide: true, ids: ["fp"] }, { wide: false, ids: ["a", "b"] }]);
  });
  it("puts it at the end when there are too few cards", () => {
    expect(splitRows(["a", "fp", "b"], wide, 4)).toEqual([{ wide: false, ids: ["a", "b"] }, { wide: true, ids: ["fp"] }]);
  });
  it("keeps the exact order in one column", () => {
    expect(splitRows(["a", "fp", "b"], wide, 1)).toEqual([
      { wide: false, ids: ["a"] }, { wide: true, ids: ["fp"] }, { wide: false, ids: ["b"] },
    ]);
  });
});
