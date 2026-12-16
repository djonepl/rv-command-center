import { describe, expect, it } from "vitest";
import { clock, groupLabel, nextRepeat, pickPlayer, positionAt } from "./data";
import type { SonosPlayer } from "./types";

const none = { play_pause: false, next: false, previous: false, volume_set: false, volume_mute: false, shuffle: false, repeat: false, seek: false };
const base: SonosPlayer = {
  entity_id: "media_player.kitchen_kitchen", name: "Kitchen", state: "idle", available: true, title: null, artist: null, album: null,
  playlist: null, duration: null, position: null, position_updated_at: null, artwork_url: null, source: null, spotify: false,
  account_owner: null, volume: 30, muted: false, shuffle: false, repeat: "off", group: [], group_leader: null, supports: none, last_updated: null,
};
const kitchen = { ...base, state: "playing", title: "Harvest Moon", artist: "Neil Young", duration: 300, position: 40, position_updated_at: "2026-12-16T18:00:00Z" };
const outside = { ...base, entity_id: "media_player.outside_outside", name: "Outside" };

describe("speaker selection", () => {
  it("picks the playing speaker unless one was chosen by hand", () => {
    expect(pickPlayer([base, { ...outside, state: "playing", title: "x" }], null)?.name).toBe("Outside");
    expect(pickPlayer([kitchen, outside], "media_player.outside_outside")?.name).toBe("Outside");
    // A manual choice that is no longer listed falls back to auto.
    expect(pickPlayer([kitchen, outside], "media_player.gone")?.name).toBe("Kitchen");
    expect(pickPlayer([], null)).toBeNull();
  });
  it("prefers a group's leader and then a paused speaker with a track", () => {
    const group = [{ entity_id: kitchen.entity_id, name: "Kitchen" }, { entity_id: outside.entity_id, name: "Outside" }];
    const follower = { ...outside, state: "playing", title: "Harvest Moon", group, group_leader: kitchen.entity_id };
    expect(pickPlayer([follower, { ...kitchen, group, group_leader: kitchen.entity_id }], null)?.name).toBe("Kitchen");
    expect(pickPlayer([base, { ...outside, state: "paused", title: "x" }], null)?.name).toBe("Outside");
    expect(groupLabel(follower)).toBe("Kitchen + Outside");
  });
});

describe("progress", () => {
  const at = Date.parse("2026-12-16T18:00:00Z");
  it("counts forward while playing, capped at the duration", () => {
    expect(positionAt(kitchen, at + 10_000)).toBe(50);
    expect(positionAt(kitchen, at + 10_000, 5_000)).toBe(55); // server clock 5 s ahead of this screen
    expect(positionAt(kitchen, at + 10_000_000)).toBe(300);
  });
  it("freezes while paused", () => {
    expect(positionAt({ ...kitchen, state: "paused" }, at + 60_000)).toBe(40);
    expect(positionAt({ ...kitchen, position: null }, at)).toBeNull();
  });
  it("formats times", () => {
    expect(clock(0)).toBe("0:00");
    expect(clock(65.9)).toBe("1:05");
    expect(clock(3725)).toBe("1:02:05");
    expect(clock(null)).toBe("–:––");
    expect([nextRepeat("off"), nextRepeat("all"), nextRepeat("one"), nextRepeat(null)]).toEqual(["all", "one", "off", "all"]);
  });
});
