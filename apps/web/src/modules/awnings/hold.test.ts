import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createHold, randomId, RENEW_MS } from "./hold";

const calls = () => ({ start: vi.fn(async () => {}), renew: vi.fn(async () => {}), release: vi.fn(async () => {}), ended: vi.fn() });
const ids = () => { let n = 0; return () => `p${++n}`; };

describe("hold to move", () => {
  beforeEach(() => { vi.useFakeTimers(); });
  afterEach(() => { vi.useRealTimers(); });

  it("keeps saying that the button is held, and stops when it is let go", async () => {
    const c = calls(), h = createHold(c, ids());
    h.down();
    await vi.advanceTimersByTimeAsync(RENEW_MS * 3 + 10);
    expect(c.renew.mock.calls).toEqual([["p1", 1], ["p1", 2], ["p1", 3], ["p1", 4]]);
    h.up();
    expect(c.release).toHaveBeenCalledWith("p1");
    await vi.advanceTimersByTimeAsync(2000);
    expect(c.renew).toHaveBeenCalledTimes(4);
    expect(c.ended).toHaveBeenCalledExactlyOnceWith(null);
  });
  it("releases at once while the start is still on its way, and never continues it", async () => {
    let arrive = () => {};
    const c = { ...calls(), start: vi.fn(() => new Promise<void>((r) => { arrive = r; })) }, h = createHold(c, ids());
    h.down();
    h.up();
    expect(c.release).toHaveBeenCalledWith("p1");
    arrive();
    await vi.advanceTimersByTimeAsync(2000);
    expect(c.renew).not.toHaveBeenCalled();
  });
  it("lets go by itself when the server refuses or cannot be reached, and starts again only with a new press", async () => {
    const c = { ...calls(), renew: vi.fn(async () => { throw new Error("offline"); }) }, h = createHold(c, ids());
    h.down();
    await vi.advanceTimersByTimeAsync(2000);
    expect(h.held).toBe(false);
    expect(c.ended).toHaveBeenCalledExactlyOnceWith(new Error("offline"));
    expect(c.start).toHaveBeenCalledTimes(1);
    h.down();
    expect(c.start).toHaveBeenLastCalledWith("p2");
  });
  it("makes ids without a secure connection", () => {
    expect(randomId()).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
  });
});
