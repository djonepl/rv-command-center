export type RepeatMode = "off" | "all" | "one";
export type SonosAction = "play_pause" | "next" | "previous" | "volume" | "mute" | "shuffle" | "repeat" | "seek";

export interface PlayerSupports {
  play_pause: boolean; next: boolean; previous: boolean; volume_set: boolean; volume_mute: boolean;
  shuffle: boolean; repeat: boolean; seek: boolean;
}

export interface SonosPlayer {
  entity_id: string;
  name: string;
  /** Home Assistant state: playing, paused, idle, buffering, off, unavailable, missing (not in Home Assistant). */
  state: string;
  available: boolean;
  title: string | null;
  artist: string | null;
  album: string | null;
  playlist: string | null;
  duration: number | null;
  position: number | null;
  position_updated_at: string | null;
  /** RV Central's own artwork address (proxied); changes with the artwork. Null = show the music icon. */
  artwork_url: string | null;
  source: string | null;
  spotify: boolean;
  /** Reserved: the Spotify account owner's name, when one is configured. Never guessed. */
  account_owner: string | null;
  volume: number | null;
  muted: boolean | null;
  shuffle: boolean | null;
  repeat: RepeatMode | null;
  group: { entity_id: string; name: string }[];
  group_leader: string | null;
  supports: PlayerSupports;
  last_updated: string | null;
  /** Where the speaker shows on the RV floorplan, in %. Null = not placed. */
  floorplan?: { x: number; y: number } | null;
}

export interface SonosNow {
  players: SonosPlayer[];
  can_control: boolean;
  control_role: string;
  ha_state: string;
  server_time: string;
}

export interface SpeakerConfig { entity_id: string; name: string; enabled: boolean; floorplan?: { x: number; y: number } | null }
