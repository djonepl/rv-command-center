import { useEffect, useRef, useState, type ReactNode } from "react";
import type { CardProps } from "../control_center/cards";
import { Icon } from "../../core/Icon";
import { clock, groupLabel, hasMedia, isPlaying, nextRepeat, pickPlayer, positionAt, stateText, useSonos, useSonosCommand } from "./data";
import type { SonosPlayer } from "./types";

const VOLUME_DEBOUNCE_MS = 350;
const SEEK_DEBOUNCE_MS = 450;
/** A speaker chosen by hand (or by using its controls) goes back to Auto after this long untouched (wall tablet). */
const MANUAL_RESET_MS = 15 * 60_000;

const GLYPH: Record<string, string> = {
  play: "M8 5.5v13l11-6.5z",
  pause: "M7 5h3.5v14H7zm6.5 0H17v14h-3.5z",
  next: "M6 6v12l8.5-6zM16 6h2v12h-2z",
  previous: "M18 6v12l-8.5-6zM6 6h2v12H6z",
};

function Glyph({ name, size = 22 }: { name: keyof typeof GLYPH; size?: number }) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d={GLYPH[name]} /></svg>;
}

function Stroke({ d, size = 20, children }: { d: string; size?: number; children?: ReactNode }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={d} />{children}
    </svg>
  );
}
const SHUFFLE = "M3 7h3.5c2 0 3.2 1 4.3 2.7l2.4 4.6C14.3 16 15.5 17 17.5 17H21m0 0-2.5-2.5M21 17l-2.5 2.5M3 17h3.5c1.4 0 2.4-.5 3.2-1.4M14.3 8.4C15.1 7.5 16.1 7 17.5 7H21m0 0-2.5-2.5M21 7l-2.5 2.5";
const REPEAT = "M17 3l3 3-3 3M4 11V9a3 3 0 0 1 3-3h13M7 21l-3-3 3-3M20 13v2a3 3 0 0 1-3 3H4";
const VOLUME = "M4 9h4l5-4v14l-5-4H4zm12.5-.5a5 5 0 0 1 0 7M19 6a8.5 8.5 0 0 1 0 12";
const MUTED = "M4 9h4l5-4v14l-5-4H4zm12 0 5 6m0-6-5 6";

/** Spotify's mark (green circle, three arcs), shown when Spotify is the playback source. */
export function SpotifyMark({ size = 16 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" className="sn-spotify-mark">
      <circle cx="12" cy="12" r="12" fill="#1DB954" />
      <path d="M6.2 9.3c3.9-1.1 8.3-.8 11.7 1.1M6.8 12.6c3.2-.9 6.7-.6 9.6 1M7.4 15.7c2.6-.7 5.2-.4 7.5.8" stroke="#000" strokeWidth="1.7" strokeLinecap="round" fill="none" />
    </svg>
  );
}

/** Animated equalizer bars while playing; still bars otherwise. */
export function Equalizer({ playing, small = false }: { playing: boolean; small?: boolean }) {
  return (
    <span className={`sn-eq ${playing ? "on" : ""} ${small ? "sm" : ""}`} aria-hidden="true">
      <i /><i /><i /><i />
    </span>
  );
}

function Artwork({ p, size }: { p: SonosPlayer; size: "lg" | "sm" }) {
  const [failed, setFailed] = useState<string | null>(null);
  const url = p.artwork_url;
  return (
    <div className={`sn-art sn-art-${size}`}>
      {url && failed !== url
        // The address changes with the track's artwork, so the browser loads the new image itself.
        ? <img key={url} src={url} alt={p.album ? `${p.album} artwork` : "Album artwork"} loading="lazy" onError={() => setFailed(url)} />
        : <span className="sn-art-icon"><Icon name="music" size={size === "lg" ? 44 : 20} /></span>}
    </div>
  );
}

function Source({ p }: { p: SonosPlayer }) {
  if (p.spotify) return <span className="sn-source sn-source-spotify"><SpotifyMark /> Spotify{p.account_owner ? ` · ${p.account_owner}` : ""}</span>;
  if (p.source) return <span className="sn-source">{p.source}</span>;
  return null;
}

/** Counts the position forward every second while playing (no requests); frozen while paused. */
function useTick(active: boolean) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    setNow(Date.now());
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [active]);
  return now;
}

/** A value that follows the server except while the user is changing it; the change is sent after a pause. */
function useDebounced(server: number | null, delay: number, send: (v: number) => void, resetKey: string) {
  const [local, setLocal] = useState<number | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const hold = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => { clearTimeout(timer.current); clearTimeout(hold.current); }, []);
  useEffect(() => { setLocal(null); clearTimeout(timer.current); }, [resetKey]);
  const change = (v: number) => {
    setLocal(v);
    clearTimeout(timer.current);
    clearTimeout(hold.current);
    timer.current = setTimeout(() => {
      send(v);
      // Keep showing the chosen value until Home Assistant reports it (or a few seconds pass).
      hold.current = setTimeout(() => setLocal(null), 3000);
    }, delay);
  };
  return [local ?? server, change] as const;
}

function Player({ p, canControl, skew, onError, onUse }: { p: SonosPlayer; canControl: boolean; skew: number; onError: (m: string) => void; onUse: () => void }) {
  const cmd = useSonosCommand(onError);
  // Using a speaker's controls keeps it on the card (pausing it must not switch to another speaker).
  const send = (action: Parameters<typeof cmd.mutate>[0]["action"], value?: boolean | number | string) => {
    onUse();
    cmd.mutate({ entity_id: p.entity_id, action, value });
  };
  const playing = isPlaying(p);
  const now = useTick(p.state === "playing");
  const pos = positionAt(p, now, skew);
  const [volume, setVolume] = useDebounced(p.volume, VOLUME_DEBOUNCE_MS, (v) => send("volume", v), p.entity_id);
  const [seek, setSeek] = useDebounced(null, SEEK_DEBOUNCE_MS, (v) => send("seek", v), `${p.entity_id}|${p.title}|${p.position_updated_at}`);
  const s = p.supports;
  const shown = seek ?? pos;
  const duration = p.duration && p.duration > 0 ? p.duration : null;
  const pct = duration && shown !== null ? Math.min(100, (shown / duration) * 100) : 0;
  const can = (k: keyof typeof s) => canControl && s[k];

  return (
    <div className="sn-player">
      <div className="sn-main">
        <Artwork p={p} size="lg" />
        <div className="sn-info">
          <div className="sn-title-row">
            <Equalizer playing={playing} />
            <strong className="sn-title" title={p.title ?? undefined}>{p.title ?? "Unknown track"}</strong>
          </div>
          {p.artist && <div className="sn-artist">{p.artist}</div>}
          {p.playlist ? <div className="sn-meta muted small" title={p.playlist}>Playlist · {p.playlist}</div>
            : p.album ? <div className="sn-meta muted small" title={p.album}>{p.album}</div> : null}
          <div className="sn-where small">
            <Source p={p} />
            <span className="sn-speaker"><Icon name="speaker" size={15} /> {groupLabel(p)}</span>
            {p.state !== "playing" && <span className="badge">{stateText(p)}</span>}
          </div>
        </div>
      </div>

      <div className="sn-progress">
        <input type="range" className="sn-seek" min={0} max={duration ?? 1} step={1} value={duration ? Math.round(shown ?? 0) : 0}
          style={{ ["--pct" as string]: `${pct}%` }} aria-label="Playback position"
          disabled={!can("seek") || !duration} onChange={(e) => setSeek(Number(e.target.value))} />
        <div className="sn-times small muted">
          <span>{clock(shown)}</span>
          <span>{duration && shown !== null ? `-${clock(duration - shown)}` : clock(duration)}</span>
        </div>
      </div>

      <div className="sn-controls" role="group" aria-label="Playback controls">
        <button type="button" className={`sn-btn sn-toggle ${p.shuffle ? "on" : ""}`} aria-pressed={Boolean(p.shuffle)} aria-label="Shuffle"
          disabled={!can("shuffle")} onClick={() => send("shuffle", !p.shuffle)}><Stroke d={SHUFFLE} /></button>
        <button type="button" className="sn-btn" aria-label="Previous track" disabled={!can("previous")} onClick={() => send("previous")}><Glyph name="previous" /></button>
        <button type="button" className="sn-btn sn-play" aria-label={playing ? "Pause" : "Play"} disabled={!can("play_pause")} onClick={() => send("play_pause")}>
          <Glyph name={playing ? "pause" : "play"} size={28} />
        </button>
        <button type="button" className="sn-btn" aria-label="Next track" disabled={!can("next")} onClick={() => send("next")}><Glyph name="next" /></button>
        <button type="button" className={`sn-btn sn-toggle ${p.repeat && p.repeat !== "off" ? "on" : ""}`} aria-label={`Repeat: ${p.repeat ?? "off"}`}
          disabled={!can("repeat")} onClick={() => send("repeat", nextRepeat(p.repeat))}>
          <Stroke d={REPEAT}>{p.repeat === "one" && <text x="12" y="14.5" fontSize="7.5" textAnchor="middle" fill="currentColor" stroke="none">1</text>}</Stroke>
        </button>
      </div>

      <div className="sn-volume">
        <button type="button" className={`sn-btn sn-mute ${p.muted ? "on" : ""}`} aria-pressed={Boolean(p.muted)} aria-label={p.muted ? "Unmute" : "Mute"}
          disabled={!can("volume_mute")} onClick={() => send("mute", !p.muted)}><Stroke d={p.muted ? MUTED : VOLUME} /></button>
        <input type="range" min={0} max={100} step={1} value={volume ?? 0} aria-label={`${p.name} volume`} style={{ ["--pct" as string]: `${volume ?? 0}%` }}
          disabled={!can("volume_set") || volume === null} onChange={(e) => setVolume(Number(e.target.value))} />
        <span className="sn-vol-num small">{volume === null ? "—" : `${volume}%`}</span>
      </div>
    </div>
  );
}

/** Dashboard card: what the household's Sonos speakers play, with controls for the selected speaker. */
export function NowPlayingCard(_: CardProps) {
  const q = useSonos();
  const [manual, setManualState] = useState<{ id: string; at: number } | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const setManual = (id: string | null) => setManualState(id ? { id, at: Date.now() } : null);
  useEffect(() => {
    if (!manual) return;
    const t = setTimeout(() => setManualState(null), Math.max(0, manual.at + MANUAL_RESET_MS - Date.now()));
    return () => clearTimeout(t);
  }, [manual]);
  useEffect(() => { if (!msg) return; const t = setTimeout(() => setMsg(null), 6000); return () => clearTimeout(t); }, [msg]);
  const players = q.data?.players ?? [];
  const manualId = manual?.id ?? null;
  const sel = pickPlayer(players, manualId);
  const skew = q.data ? Date.parse(q.data.server_time) - q.dataUpdatedAt : 0;
  const anyMedia = players.some(hasMedia);
  // Other speakers playing something else (not in the selected speaker's group).
  const others = sel ? players.filter((p) => p.entity_id !== sel.entity_id && isPlaying(p) && !sel.group.some((m) => m.entity_id === p.entity_id)) : [];

  return (
    <section className={`tile cc-card sn-card ${anyMedia ? "" : "sn-idle"}`}>
      <header className="cc-card-head">
        <h3>NOW PLAYING</h3>
      </header>
      {!q.data ? <p className="muted cc-empty">{q.isError ? "Sonos unavailable." : "Loading…"}</p>
        : players.length === 0 ? <p className="muted cc-empty">No speakers chosen. Add them under Modules › Sonos.</p>
        : (
          <>
            {players.length > 1 && (anyMedia || manualId) && (
              <div className="sn-speakers" role="radiogroup" aria-label="Speaker">
                <button type="button" role="radio" aria-checked={manualId === null} className={`sn-chip ${manualId === null ? "on" : ""}`} onClick={() => setManual(null)}>Auto</button>
                {players.map((p) => (
                  <button key={p.entity_id} type="button" role="radio" aria-checked={manualId === p.entity_id}
                    className={`sn-chip ${sel?.entity_id === p.entity_id ? "sel" : ""} ${manualId === p.entity_id ? "on" : ""} ${p.available ? "" : "off"}`}
                    onClick={() => setManual(p.entity_id)} title={stateText(p)}>
                    {isPlaying(p) && <Equalizer playing small />}{p.name}
                  </button>
                ))}
              </div>
            )}
            {sel && hasMedia(sel)
              ? <Player key={sel.entity_id} p={sel} canControl={q.data.can_control} skew={skew} onError={setMsg} onUse={() => setManual(sel.entity_id)} />
              : (
                <div className="sn-idle-row">
                  <span className="sn-art sn-art-sm"><span className="sn-art-icon"><Icon name="music" size={20} /></span></span>
                  <div className="grow">
                    <div>Nothing playing{manualId && sel ? ` on ${sel.name}` : ""}</div>
                    <div className="muted small">{players.map((p) => `${p.name} ${stateText(p).toLowerCase()}`).join(" · ")}</div>
                  </div>
                </div>
              )}
            {others.length > 0 && (
              <ul className="sn-others">
                {others.map((p) => (
                  <li key={p.entity_id}>
                    <button type="button" onClick={() => setManual(p.entity_id)}>
                      <Artwork p={p} size="sm" />
                      <span className="grow sn-other-text"><span>{p.title ?? "Playing"}{p.artist ? ` · ${p.artist}` : ""}</span>
                        <span className="muted small">{groupLabel(p)}{p.spotify ? " · Spotify" : ""}</span></span>
                      <Equalizer playing small />
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
      {msg && <p className="small notice" role="alert">{msg}</p>}
    </section>
  );
}
