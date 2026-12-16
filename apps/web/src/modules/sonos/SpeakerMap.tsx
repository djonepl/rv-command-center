import { useEffect, useRef } from "react";
import { hasMedia, isPlaying, stateText, useSonosCommand } from "./data";
import type { SonosPlayer } from "./types";

type Pos = { x: number; y: number };

/** A Sonos speaker on the floorplan. While it plays it glows, pulses and shows moving equalizer bars. */
export function SpeakerIcon({ p, onClick, editing = false }: { p: SonosPlayer; onClick?: () => void; editing?: boolean }) {
  const playing = isPlaying(p);
  const label = `${p.name} speaker: ${!p.available ? "unavailable" : playing ? `playing${p.title ? ` ${p.title}` : ""}` : stateText(p).toLowerCase()}`;
  return (
    <button type="button" className={`fp-spk ${playing && !editing ? "fp-spk-on" : ""} ${p.available ? "" : "fp-na"}`}
      onClick={onClick} title={label} aria-label={label} tabIndex={editing ? -1 : undefined}>
      <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true">
        <rect x="5" y="2.5" width="14" height="19" rx="3" fill="none" stroke="currentColor" strokeWidth="1.9" />
        <circle cx="12" cy="14.5" r="3.6" fill="none" stroke="currentColor" strokeWidth="1.9" />
        <circle cx="12" cy="7" r="1.3" fill="currentColor" />
      </svg>
      {playing && !editing && <span className="fp-eq" aria-hidden="true"><i /><i /><i /></span>}
    </button>
  );
}

/** What the speaker plays, opened from its icon: track, artist, and play/pause when the person may control it. */
export function SpeakerPopover({ p, pos, canControl, onClose, onError }: {
  p: SonosPlayer; pos: Pos; canControl: boolean; onClose: () => void; onError: (m: string) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const cmd = useSonosCommand(onError);
  useEffect(() => {
    const away = (e: PointerEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) onClose(); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("pointerdown", away); document.removeEventListener("keydown", esc); };
  }, [onClose]);
  const playing = isPlaying(p);
  const style = { left: `${Math.min(Math.max(pos.x, 18), 82)}%`, top: `${pos.y}%`, transform: `translate(-50%, ${pos.y > 50 ? "calc(-100% - 22px)" : "22px"})` };
  return (
    <div ref={ref} className="fp-pop tile spk-pop" style={style} role="dialog" aria-label={`${p.name} speaker`}>
      <div className="row">
        {p.artwork_url && hasMedia(p) ? <img className="spk-art" src={p.artwork_url} alt="" /> : null}
        <div className="grow">
          <strong>{p.name}</strong>
          <div className="small muted">{stateText(p)}{p.group.length > 1 ? ` · grouped with ${p.group.filter((g) => g.entity_id !== p.entity_id).map((g) => g.name).join(", ")}` : ""}</div>
        </div>
        <button type="button" aria-label="Close" onClick={onClose}>×</button>
      </div>
      {hasMedia(p) && (
        <div className="spk-track">
          <div className="spk-title">{p.title ?? "—"}</div>
          {p.artist && <div className="small muted">{p.artist}</div>}
        </div>
      )}
      {canControl && p.supports.play_pause && p.available && hasMedia(p) && (
        <div className="row">
          <button type="button" className="primary" disabled={cmd.isPending} onClick={() => cmd.mutate({ entity_id: p.entity_id, action: "play_pause" })}>
            {playing ? "Pause" : "Play"}
          </button>
        </div>
      )}
    </div>
  );
}
