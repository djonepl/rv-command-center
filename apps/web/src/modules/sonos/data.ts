import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, post } from "../../core/api";
import type { SonosAction, SonosNow, SonosPlayer } from "./types";

// Under ["sonos"] so the live sync refreshes it when Home Assistant reports a change. No polling for progress:
// the card counts it forward itself; the slow refetch is only a safety net.
export const useSonos = (enabled = true) =>
  useQuery<SonosNow>({ queryKey: ["sonos", "current"], queryFn: () => api("/api/sonos/current"), enabled, refetchInterval: 120_000 });

export const isPlaying = (p: SonosPlayer) => p.state === "playing" || p.state === "buffering";
export const hasMedia = (p: SonosPlayer) => p.available && (p.state === "playing" || p.state === "paused" || p.state === "buffering") && Boolean(p.title || p.artist);

/**
 * The speaker the card shows. A manual choice wins while that speaker is still listed; otherwise the playing
 * speaker (a group's leader first), then one that is paused with a track, then the first listed.
 */
export function pickPlayer(players: SonosPlayer[], manual: string | null): SonosPlayer | null {
  if (!players.length) return null;
  const chosen = manual ? players.find((p) => p.entity_id === manual) : undefined;
  if (chosen) return chosen;
  const playing = players.filter(isPlaying);
  if (playing.length) return playing.find((p) => !p.group_leader || p.group_leader === p.entity_id) ?? playing[0];
  return players.find(hasMedia) ?? players.find((p) => p.available) ?? players[0];
}

/**
 * Playback position in seconds, counted forward locally from Home Assistant's media_position and
 * media_position_updated_at while playing; frozen while paused. `skewMs` = server clock minus this clock.
 */
export function positionAt(p: SonosPlayer, nowMs: number, skewMs = 0): number | null {
  if (p.position === null) return null;
  let pos = p.position;
  if (p.state === "playing" && p.position_updated_at) {
    const at = Date.parse(p.position_updated_at);
    if (!Number.isNaN(at)) pos += Math.max(0, (nowMs + skewMs - at) / 1000);
  }
  if (p.duration !== null && p.duration > 0) pos = Math.min(pos, p.duration);
  return Math.max(0, pos);
}

export function clock(seconds: number | null): string {
  if (seconds === null || !Number.isFinite(seconds)) return "–:––";
  const s = Math.max(0, Math.floor(seconds));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${sec}` : `${m}:${sec}`;
}

export function stateText(p: SonosPlayer): string {
  switch (p.state) {
    case "playing": return "Playing";
    case "buffering": return "Loading…";
    case "paused": return "Paused";
    case "idle": return "Idle";
    case "off": return "Off";
    case "missing": return "Not in Home Assistant";
    case "unavailable": return "Unavailable";
    default: return p.state.charAt(0).toUpperCase() + p.state.slice(1);
  }
}

/** "Kitchen + Outside" for a group, else the speaker's name. Members' names are ours or Home Assistant's. */
export function groupLabel(p: SonosPlayer): string {
  return p.group.length > 1 ? p.group.map((m) => m.name).join(" + ") : p.name;
}

export const nextRepeat = (r: SonosPlayer["repeat"]): "off" | "all" | "one" => (r === "off" || !r ? "all" : r === "all" ? "one" : "off");

/** One playback control. The card shows the new state when Home Assistant reports it (within about a second). */
export function useSonosCommand(onError?: (msg: string) => void) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ entity_id, action, value }: { entity_id: string; action: SonosAction; value?: boolean | number | string }) =>
      post(`/api/sonos/players/${encodeURIComponent(entity_id)}/command`, { action, value: value ?? null }),
    onMutate: async (v) => {
      // Optimistic only for settings the slider/toggles show; playback follows Home Assistant's report.
      if (!["volume", "mute", "shuffle", "repeat"].includes(v.action)) return;
      await qc.cancelQueries({ queryKey: ["sonos", "current"] });
      qc.setQueryData<SonosNow>(["sonos", "current"], (old) => old && {
        ...old,
        players: old.players.map((p) => p.entity_id !== v.entity_id ? p : {
          ...p,
          ...(v.action === "volume" ? { volume: Number(v.value) } : {}),
          ...(v.action === "mute" ? { muted: Boolean(v.value) } : {}),
          ...(v.action === "shuffle" ? { shuffle: Boolean(v.value) } : {}),
          ...(v.action === "repeat" ? { repeat: v.value as SonosPlayer["repeat"] } : {}),
        }),
      });
    },
    onError: (err) => {
      onError?.(errorMessage(err));
      qc.invalidateQueries({ queryKey: ["sonos"] });
    },
  });
}
