import { useRef, useState, type PointerEvent as RPointerEvent } from "react";
import { Link } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { errorMessage, put } from "../../core/api";
import { useDismiss } from "../shopping/data";
import { useNow } from "../tbb_power/cards";
import { batteryLabel, captureLabel, useCapture } from "./data";
import { Icon } from "../../core/Icon";
import { ShotAge, Snapshot } from "./CameraTile";
import type { CameraNow, CamerasNow } from "./types";

type Pos = { x: number; y: number };

export function CameraIcon({ c, onClick }: { c: CameraNow; onClick?: () => void }) {
  return (
    <button type="button" className={`fp-cam ${c.battery_low ? "fp-cam-low" : ""} ${c.available ? "" : "fp-na"}`} onClick={onClick}
      title={`${c.name} camera${c.battery_low ? " · low battery" : ""}${c.available ? "" : " · unavailable"}`} aria-label={`${c.name} camera`}>
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M3 8h11a2 2 0 0 1 2 2v6a2 2 0 0 1-2 2H3zM16 12l5-3v8l-5-3" />
      </svg>
    </button>
  );
}

/** Snapshot and status of a camera, opened from its floorplan icon. On phones it shows as a sheet above the bottom bar. */
export function CameraPopover({ c, pos, onClose }: { c: CameraNow; pos: Pos; onClose: () => void }) {
  const ref = useDismiss<HTMLDivElement>(onClose);
  const now = useNow(15_000);
  const [msg, setMsg] = useState<string | null>(null);
  const cap = useCapture(setMsg);
  const status = msg ?? captureLabel(c);
  const wait = c.capture.retry_after;
  const style = { left: `${Math.min(Math.max(pos.x, 20), 80)}%`, top: `${pos.y}%`, transform: `translate(-50%, ${pos.y > 50 ? "calc(-100% - 22px)" : "22px"})` };
  return (
    <div ref={ref} className="fp-pop tile cam-pop" style={style} role="dialog" aria-label={`${c.name} camera`}>
      <header className="cam-pop-head">
        <div className="grow">
          <strong className="cam-pop-title">{c.name}</strong>
          <div className="cam-pop-meta">
            <ShotAge c={c} now={now} />
            {c.available
              ? <span className={`badge ${c.battery_low ? "cam-badge-low" : ""}`}>Battery {batteryLabel(c)}</span>
              : <span className="badge ds-offline">{c.present ? "Unavailable" : "Not in Home Assistant"}</span>}
          </div>
        </div>
        <button type="button" className="icon-button" aria-label="Close" onClick={onClose}><Icon name="close" size={18} /></button>
      </header>
      <div className="cam-pop-shot"><Snapshot c={c} /></div>
      {status && <p className={`small cam-pop-status ${c.capture.status === "new_image" && !msg ? "good" : c.capture.status === "pending" ? "muted" : "notice"}`}>{status}</p>}
      <div className="cam-pop-actions">
        <button type="button" onClick={() => cap.one.mutate(c.key)} disabled={!c.capture.can_capture || cap.one.isPending || c.capture.status === "pending"}
          title={c.capture.blocked_reason ?? (wait ? `Wait ${wait} s` : "Ask the camera for a new picture. Uses some battery.")}>
          {c.capture.status === "pending" ? "Capturing…" : wait ? `Capture (${wait} s)` : "Capture"}
        </button>
        <Link to={`/cameras#cam-${c.key}`} className="button-link primary-link">Open in Cameras</Link>
      </div>
    </div>
  );
}

/** The RV floorplan (shared with Compass Connect) with camera icons. Admins place icons; positions are percentages. */
export function CameraMap({ data, admin, onError }: { data: CamerasNow; admin: boolean; onError: (m: string) => void }) {
  const qc = useQueryClient();
  const plan = data.floorplan;
  const box = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [edit, setEdit] = useState(false);
  const [draft, setDraft] = useState<Record<string, Pos | null>>({});
  const [placing, setPlacing] = useState<string | null>(null);
  const [drag, setDrag] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  if (!plan) {
    return <p className="muted small">No floorplan yet. {admin ? "Upload one under Modules › Compass Connect › Floorplan to place cameras on it." : ""}</p>;
  }
  const posOf = (c: CameraNow): Pos | null => (c.key in draft ? draft[c.key] : c.floorplan);
  const placed = data.cameras.filter((c) => posOf(c));
  const unplaced = data.cameras.filter((c) => !posOf(c));
  const at = (e: { clientX: number; clientY: number }): Pos | null => {
    const r = box.current?.getBoundingClientRect();
    if (!r) return null;
    const x = ((e.clientX - r.left) / r.width) * 100;
    const y = ((e.clientY - r.top) / r.height) * 100;
    if (x < 0 || x > 100 || y < 0 || y > 100) return null;
    return { x: Math.round(x * 10) / 10, y: Math.round(y * 10) / 10 };
  };
  const save = async () => {
    setSaving(true);
    try {
      await put("/api/cameras/positions", { positions: draft });
      await qc.invalidateQueries({ queryKey: ["cameras"] });
      setDraft({});
      setEdit(false);
    } catch (err) {
      onError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  };
  const openCam = open ? data.cameras.find((c) => c.key === open) : undefined;
  return (
    <div className="fp">
      <div ref={box} className={`fp-box ${edit ? "fp-edit" : ""} ${placing ? "fp-placing" : ""}`} style={{ aspectRatio: `${plan.width} / ${plan.height}` }}
        onClick={(e) => { if (edit && placing) { const p = at(e); if (p) { setDraft({ ...draft, [placing]: p }); setPlacing(null); } } }}
        onPointerMove={(e: RPointerEvent) => { if (drag) { const p = at(e); if (p) setDraft({ ...draft, [drag]: p }); } }}
        onPointerUp={() => setDrag(null)}>
        <img src={`/api/compass/floorplan?v=${plan.version}`} alt="RV floorplan" draggable={false} />
        {placed.map((c) => {
          const p = posOf(c)!;
          return (
            <div key={c.key} className="fp-item" style={{ left: `${p.x}%`, top: `${p.y}%` }}
              onPointerDown={(e) => { if (edit) { e.preventDefault(); e.stopPropagation(); setDrag(c.key); (e.target as Element).setPointerCapture?.(e.pointerId); } }}>
              {edit ? <span className="fp-edit-icon"><CameraIcon c={c} /><span className="fp-label">{c.name}</span></span>
                : <CameraIcon c={c} onClick={() => setOpen(c.key)} />}
            </div>
          );
        })}
        {openCam && !edit && openCam.floorplan && <CameraPopover c={openCam} pos={openCam.floorplan} onClose={() => setOpen(null)} />}
      </div>
      {admin && (
        <div className="fp-tools">
          {!edit ? <button type="button" onClick={() => setEdit(true)}>Place cameras</button> : (
            <>
              <p className="small muted">Drag a camera to move it. To add one, pick it below and then tap its spot on the plan.</p>
              <div className="chips">
                {unplaced.map((c) => <button key={c.key} type="button" className={placing === c.key ? "active" : ""} onClick={() => setPlacing(placing === c.key ? null : c.key)}>{c.name}</button>)}
                {placed.map((c) => <button key={`rm-${c.key}`} type="button" className="fp-remove" onClick={() => setDraft({ ...draft, [c.key]: null })}>Remove {c.name}</button>)}
              </div>
              <div className="row">
                <button type="button" className="primary" disabled={saving || Object.keys(draft).length === 0} onClick={save}>Save positions</button>
                <button type="button" onClick={() => { setDraft({}); setEdit(false); setPlacing(null); }}>Cancel</button>
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
}
