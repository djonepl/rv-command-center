import { afterEach, describe, expect, it, vi } from "vitest";
import { api, ApiError, errorMessage, OfflineError } from "./api";
import { atLeast } from "./types";

afterEach(() => vi.unstubAllGlobals());

describe("roles", () => {
  it("ranks admin > adult > member > viewer", () => {
    expect(atLeast("admin", "adult")).toBe(true);
    expect(atLeast("member", "adult")).toBe(false);
    expect(atLeast("viewer", "viewer")).toBe(true);
  });
});

describe("api", () => {
  it("raises OfflineError when the server is unreachable, so the UI never assumes a save worked", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    await expect(api("/api/x", { method: "POST", json: {} })).rejects.toBeInstanceOf(OfflineError);
  });

  it("turns structured server errors into friendly messages", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: { code: "last_admin" } }), { status: 409 })));
    const err = await api("/api/x").catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(errorMessage(err)).toBe("At least one active admin is required.");
  });
});
