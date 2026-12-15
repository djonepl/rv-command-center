import { useRef, useState, type PointerEvent as RPointerEvent } from "react";
import { Link } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { errorMessage, put } from "../../core/api";
import { Icon } from "../../core/Icon";
import { useDismiss } from "../shopping/data";
import { deviceStatusLabel, isPending, kwh, SIGNAL_LABEL, stateLabel } from "./data";
import { OutletControl } from "./OutletControl";
import { OutletIcon } from "./OutletIcon";
import type { OutletNow, OutletsNow } from "./types";

type Pos = { x: number; y: number };

export function OutletMarker({ o, onClick }: { o: OutletNow; onClick?: () => void }) {
  return (
    <button type="button" className={`fp-outlet fp-outlet-${o.state} ${isPending(o) ? "fp-pending" : ""}`} onClick={onClick}
      title={`${o.name}: ${stateLabel(o)}`} aria-label={`${o.name} outlet, ${stateLabel(o)}`}>
      <OutletIcon name={o.icon} size={20} />
      {(o.state === "unavailable" || o.state === "missing") && <span className="fp-badge" aria-hidden="true">!</span>}
    </button>
  );
}

/** Controls and details of an outlet, opened from its floorplan icon. A sheet above the bottom bar on phones. */
export function OutletPopover({ o, data, pos, onClose, onError }: {
  o: OutletNow; data: OutletsNow; pos: Pos; onClose: () => void; onError: (m: string) => void;
}) {
  const ref = useDismiss<HTMLDivElement>(onClose);
  const d = data.devices.find((x) => x.key === o.device);
  const style = { left: `${Math.min(Math.max(pos.x, 20), 80)}%`, top: `${pos.y}%`, transform: `translate(-50%, ${pos.y > 50 ? "calc(-100% - 22px)" : "22px"})` };
  return (
    <div ref={ref} className="fp-pop tile ol-pop" style={style} role="dialog" aria-label={`${o.name} outlet`}>
      <header className="row">
        <strong className="grow">{d?.name ?? "Outlet"}</strong>
        <button type="button" className="icon-button" aria-label="Close" onClick={onClose}><Icon name="close" size={18} /></button>
      </header>
      <OutletControl o={o} data={data} onError={onError} />
      {d && (
        <p className="small muted">
          {[d.manufacturer, d.model].filter(Boolean).join(" ")} · {deviceStatusLabel(d)}
          {d.energy.today && <> · today {kwh(d.energy.today.value)}</>}
          {d.network.signal && <> · Wi-Fi {SIGNAL_LABEL[d.network.signal].toLowerCase()}</>}
        </p>
      )}
      <Link to={`/outlets#plug-${o.device}`} className="button-link primary-link">Open in Outlets</Link>
    </div>
  );
}

/** Outlet icons placed on a floorplan (inside an existing .fp-box). */
export function OutletLayer({ data, onError, hidden = false }: { data: OutletsNow; onError: (m: string) => void; hidden?: boolean }) {
  const [open, setOpen] = useState<string | null>(null);
  if (hidden) return null;
  const all = data.devices.flatMap((d) => d.outlets).filter((o) => o.floorplan);
  const openO = open ? all.find((o) => o.key === open) : undefined;
  return (
    <>
      {all.map((o) => (
        <div key={`ol-${o.key}`} className="fp-item" style={{ left: `${o.floorplan!.x}%`, top: `${o.floorplan!.y}%` }}>
          <OutletMarker o={o} onClick={() => setOpen(o.key)} />
        </div>
      ))}
      {openO?.floorplan && <OutletPopover o={openO} data={data} pos={openO.floorplan} onClose={() => setOpen(null)} onError={onError} />}
    </>
  );
}

/** The RV floorplan (shared with Compass Connect) with outlet icons. Admins place icons; positions are percentages. */
export function OutletMap({ data, admin, onError }: { data: OutletsNow; admin: boolean; onError: (m: string) => void }) {
  const qc = useQueryClient();
  const plan = data.floorplan;
  const box = useRef<HTMLDivElement>(null);
  const [edit, setEdit] = useState(false);
  const [draft, setDraft] = useState<Record<string, Pos | null>>({});
  const [placing, setPlacing] = useState<string | null>(null);
  const [drag, setDrag] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  if (!plan) {
    return <p className="muted small">No floorplan yet. {admin ? "Upload one under Modules › Compass Connect › Floorplan to place outlets on it." : ""}</p>;
  }
  const all = data.devices.flatMap((d) => d.outlets);
  const posOf = (o: OutletNow): Pos | null => (o.key in draft ? draft[o.key] : o.floorplan);
  const placed = all.filter((o) => posOf(o));
  const unplaced = all.filter((o) => !posOf(o));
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
      await put("/api/outlets/positions", { positions: draft });
      await qc.invalidateQueries({ queryKey: ["outlets"] });
      setDraft({});
      setEdit(false);
    } catch (err) {
      onError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  };
  return (
    <div className="fp">
      <div ref={box} className={`fp-box ${edit ? "fp-edit" : ""} ${placing ? "fp-placing" : ""}`} style={{ aspectRatio: `${plan.width} / ${plan.height}` }}
        onClick={(e) => { if (edit && placing) { const p = at(e); if (p) { setDraft({ ...draft, [placing]: p }); setPlacing(null); } } }}
        onPointerMove={(e: RPointerEvent) => { if (drag) { const p = at(e); if (p) setDraft({ ...draft, [drag]: p }); } }}
        onPointerUp={() => setDrag(null)}>
        <img src={`/api/compass/floorplan?v=${plan.version}`} alt="RV floorplan" draggable={false} />
        {edit ? placed.map((o) => {
          const p = posOf(o)!;
          return (
            <div key={o.key} className="fp-item" style={{ left: `${p.x}%`, top: `${p.y}%` }}
              onPointerDown={(e) => { e.preventDefault(); e.stopPropagation(); setDrag(o.key); (e.target as Element).setPointerCapture?.(e.pointerId); }}>
              <span className="fp-edit-icon"><OutletMarker o={o} /><span className="fp-label">{o.name}</span></span>
            </div>
          );
        }) : <OutletLayer data={data} onError={onError} />}
      </div>
      {admin && (
        <div className="fp-tools">
          {!edit ? <button type="button" onClick={() => setEdit(true)}>Place outlets</button> : (
            <>
              <p className="small muted">Drag an outlet to move it. To add one, pick it below and then tap its spot on the plan.</p>
              <div className="chips">
                {unplaced.map((o) => <button key={o.key} type="button" className={placing === o.key ? "active" : ""} onClick={() => setPlacing(placing === o.key ? null : o.key)}>{o.name}</button>)}
                {placed.map((o) => <button key={`rm-${o.key}`} type="button" className="fp-remove" onClick={() => setDraft({ ...draft, [o.key]: null })}>Remove {o.name}</button>)}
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
