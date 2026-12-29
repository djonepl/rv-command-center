import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, expect, it, vi } from "vitest";
import { ErrorBoundary } from "./ErrorBoundary";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
afterEach(() => vi.restoreAllMocks());

function Broken(): never { throw new Error("broken page"); }

it("keeps the rest of the screen and tries again on the next page", async () => {
  vi.spyOn(console, "error").mockImplementation(() => undefined);
  const el = document.createElement("div");
  const root = createRoot(el);
  await act(async () => root.render(<><nav>Menu</nav><ErrorBoundary resetKey="/a"><Broken /></ErrorBoundary></>));
  expect(el.textContent).toContain("Menu");
  expect(el.querySelector("[role=alert]")).not.toBeNull();
  await act(async () => root.render(<><nav>Menu</nav><ErrorBoundary resetKey="/b"><p>Next page</p></ErrorBoundary></>));
  expect(el.textContent).toBe("MenuNext page");
});
