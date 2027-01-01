import { useEffect, useRef, useState, type SyntheticEvent, type PointerEvent as RPointerEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { errorMessage, put } from "../../core/api";
import { useModules } from "../../core/hooks";
import { AwningLayer, PlanFabric } from "../awnings/PlanLayer";
import { apron, savePlaces, useAwnings } from "../awnings/data";
import type { Awning, Place } from "../awnings/types";
import { CameraIcon, CameraPopover } from "../cameras/CameraMap";
import { useCameras } from "../cameras/data";
import { useOutlets } from "../outlets/data";
import { usePropane } from "../propane/data";
import type { TankNow } from "../propane/types";
import { useSonos } from "../sonos/data";
import type { SonosPlayer } from "../sonos/types";
import { SpeakerIcon, SpeakerPopover } from "../sonos/SpeakerMap";
import { OutletLayer } from "../outlets/OutletMap";
import { Bulb, Dimmer } from "./LightControl";
import { ColorControls, lightCss } from "./ColorControl";
import { StairArt, StairControls } from "./Stairs";
import { isDimmable, isLight, onPlan, shownState, useCommand } from "./data";
import { useSmart } from "../smart_devices/data";
import type { SmartDevice } from "../smart_devices/types";
import { SmartMarker, SmartPopover } from "../smart_devices/FloorplanLayer";
import { DeviceDetail, Modal } from "../smart_devices/DeviceViews";
import { DeviceEditor } from "../smart_devices/DeviceEditor";
import type { CompassNow, DeviceNow } from "./types";

type Pos = { x: number; y: number };
const LONG_PRESS_MS = 500;

/** A small marker for non-light equipment placed on the plan (tank %, pump/heater on/off). */
function Marker({ d }: { d: DeviceNow }) {
  if (d.kind === "holding_tank") {
    return <span className={`fp-chip tk-col-${d.tank_type} ${d.severity ? `fp-${d.severity}` : ""}`} title={d.valve_open ? `${d.name}: left open` : undefined}>{d.available && d.value != null ? `${Math.round(d.value)}%` : "?"}</span>;
  }
  const on = d.is_on;
  return <span className={`fp-chip ${on ? "fp-chip-on" : ""}`}>{d.name}: {on == null ? "?" : on ? "on" : "off"}</span>;
}

/** A propane tank's percent on the plan (Propane module). Last known values are shown dimmed, never as 0. */
function PropaneChip({ t }: { t: TankNow }) {
  const sev = t.availability !== "ok" ? "fp-stale" : t.level_status === "critical" ? "fp-critical" : t.level_status === "warning" ? "fp-warning" : "";
  const label = t.percent == null ? "?" : `${Math.round(t.percent)}%`;
  return <span className={`fp-chip fp-chip-lp ${sev}`} title={`${t.name}: ${label}${t.availability !== "ok" ? " (last known)" : ""}`}>{label}</span>;
}

const LP = "lp:"; // edit-mode keys of propane tanks, so they never clash with Compass device keys
const SN = "sn:"; // edit-mode keys of Sonos speakers
const SD = "sd:"; // edit-mode keys of smart devices (sensors, doors, leaks)

const AW = "aw:"; // edit-mode keys of awnings: the middle of their line at the wall

/** Tap switches the light; hold (or right-click) opens the controls of a dimmable one. */
export function useLightPress(d: DeviceNow, onOpen: () => void, onError: (m: string) => void) {
  const cmd = useCommand(onError);
  const { on } = shownState(d);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const long = useRef(false);
  const dimmable = isDimmable(d);
  useEffect(() => () => clearTimeout(timer.current), []);
  const up = () => clearTimeout(timer.current);
  return {
    onPointerDown: () => {
      long.current = false;
      if (!dimmable) return;
      timer.current = setTimeout(() => { long.current = true; onOpen(); }, LONG_PRESS_MS);
    },
    onPointerUp: up, onPointerLeave: up, onPointerCancel: up,
    onLostPointerCapture: up, // the finger turned out to be moving the plan
    onContextMenu: (e: SyntheticEvent) => { if (dimmable) { e.preventDefault(); onOpen(); } },
    onClick: () => {
      if (long.current) { long.current = false; return; }
      if (d.can_control) cmd.mutate({ key: d.key, action: on ? "off" : "on" });
      else if (dimmable) onOpen();
    },
  };
}

function LightIcon({ d, onOpen, onError }: { d: DeviceNow; onOpen: () => void; onError: (m: string) => void }) {
  const { on, brightness } = shownState(d);
  const dimmable = isDimmable(d);
  const color = lightCss(d);
  const press = useLightPress(d, onOpen, onError);
  return (
    <button type="button" className={`fp-light ${on ? "fp-on" : ""} ${d.available ? "" : "fp-na"} ${d.pending?.status === "sent" ? "fp-pending" : ""}`}
      title={`${d.name}: ${!d.available ? "unavailable" : on ? `on${dimmable && brightness != null ? ` ${brightness}%` : ""}` : "off"}${d.can_control ? `. Tap to switch${dimmable ? `, hold for ${d.kind === "color_light" ? "color and " : d.steps ? "steps, schedule and " : ""}brightness` : ""}.` : ` (${d.control_blocked?.message ?? "no control"})`}`}
      aria-label={`${d.name}, ${!d.available ? "unavailable" : on ? "on" : "off"}`} aria-pressed={on ?? undefined}
      disabled={!d.can_control && !dimmable} {...press}>
      {d.steps ? <StairArt d={d} size={34} /> : <Bulb on={on} unavailable={!d.available} size={26} color={color} />}
      {!d.available && <span className="fp-badge" aria-hidden="true">!</span>}
      {dimmable && on && brightness != null && <span className="fp-pct">{brightness}%</span>}
    </button>
  );
}

/** Popover for a dimmable light on the plan: name, switch, slider, presets. */
function LightPopover(props: { d: DeviceNow; pos: Pos; presets?: CompassNow["light_presets"]; onClose: () => void; onError: (m: string) => void }) {
  // A color light's wheel and the steps of the stairs don't fit inside the plan: they open as a dialog over the page instead.
  return props.d.kind === "color_light" || props.d.steps ? <ColorLightDialog {...props} /> : <PlanPopover {...props} />;
}

function ColorLightDialog({ d, presets, onClose, onError }: { d: DeviceNow; presets?: CompassNow["light_presets"]; onClose: () => void; onError: (m: string) => void }) {
  const cmd = useCommand(onError);
  const { on } = shownState(d);
  return (
    <Modal title={d.name} onClose={onClose}>
      <div className="row fp-dialog-power">
        <span className="grow small muted">{d.room}</span>
        <button type="button" className={on ? "primary" : ""} disabled={!d.can_control} onClick={() => cmd.mutate({ key: d.key, action: on ? "off" : "on" })}>{on ? "On" : "Off"}</button>
      </div>
      {d.steps ? <StairControls d={d} onError={onError} /> : <><Dimmer d={d} onError={onError} /><ColorControls d={d} presets={presets} onError={onError} /></>}
      {!d.can_control && d.control_blocked && <p className="small muted">{d.control_blocked.message}</p>}
    </Modal>
  );
}

function PlanPopover({ d, pos, presets, onClose, onError }: { d: DeviceNow; pos: Pos; presets?: CompassNow["light_presets"]; onClose: () => void; onError: (m: string) => void }) {
  const cmd = useCommand(onError);
  const { on } = shownState(d);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const away = (e: PointerEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) onClose(); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("pointerdown", away); document.removeEventListener("keydown", esc); };
  }, [onClose]);
  const style = { left: `${Math.min(Math.max(pos.x, 18), 82)}%`, top: `${pos.y}%`, transform: `translate(-50%, ${pos.y > 50 ? "calc(-100% - 22px)" : "22px"})` };
  return (
    <div ref={ref} className={`fp-pop tile ${d.kind === "color_light" ? "fp-pop-color" : ""}`} style={style} role="dialog" aria-label={`${d.name} controls`}>
      <div className="row">
        <strong className="grow">{d.name}</strong>
        <button type="button" className={on ? "primary" : ""} disabled={!d.can_control} onClick={() => cmd.mutate({ key: d.key, action: on ? "off" : "on" })}>{on ? "On" : "Off"}</button>
        <button type="button" aria-label="Close" onClick={onClose}>×</button>
      </div>
      <Dimmer d={d} onError={onError} />
      {d.kind === "color_light" && <ColorControls d={d} presets={presets} onError={onError} />}
      {!d.can_control && d.control_blocked && <p className="small muted">{d.control_blocked.message}</p>}
    </div>
  );
}

/**
 * The RV floorplan (the image uploaded in settings) with each placed device at its real spot.
 * Lights: tap to switch, hold (or right-click) a dimmable light for brightness. Admins can place
 * and move icons in edit mode; positions are percentages, so they survive a replaced image.
 */
export function Floorplan({ data, admin = false, compact = false, onError }: {
  data: CompassNow; admin?: boolean; compact?: boolean; onError: (m: string) => void;
}) {
  const qc = useQueryClient();
  const plan = data.floorplan;
  const box = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [edit, setEdit] = useState(false);
  const [draft, setDraft] = useState<Record<string, Pos | null>>({});
  const [placing, setPlacing] = useState<string | null>(null);
  const [drag, setDrag] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  // Cameras placed on the same plan (Security & Cameras module): tap for the snapshot and status.
  const camerasOn = !!useModules().data?.find((m) => m.id === "cameras")?.enabled;
  const cams = useCameras(camerasOn);
  const [camOpen, setCamOpen] = useState<string | null>(null);
  // Smart outlets placed on the same plan: tap for the outlet's controls and details.
  const outletsOn = !!useModules().data?.find((m) => m.id === "outlets")?.enabled;
  const outlets = useOutlets(outletsOn);
  // Propane tanks (Propane module) can show their percent on the plan too.
  const propaneOn = !!useModules().data?.find((m) => m.id === "propane")?.enabled;
  const propane = usePropane(propaneOn);
  const lpTanks = propaneOn ? propane.data?.tanks ?? [] : [];
  // Sonos speakers (Sonos module): placed like the rest, glowing while they play.
  const sonosOn = !!useModules().data?.find((m) => m.id === "sonos")?.enabled;
  const sonos = useSonos(sonosOn);
  const speakers = sonosOn ? sonos.data?.players ?? [] : [];
  const [spkOpen, setSpkOpen] = useState<string | null>(null);
  // Smart devices (sensors, leak detectors, doors and hatches of any brand): one marker per device.
  const smartOn = !!useModules().data?.find((m) => m.id === "smart_devices")?.enabled;
  const smart = useSmart(smartOn, admin);
  const sensors = smartOn ? (smart.data?.devices ?? []).filter((d) => d.enabled && d.show_floorplan) : [];
  const [sdOpen, setSdOpen] = useState<string | null>(null);
  const [sdFull, setSdFull] = useState<string | null>(null);
  const [sdEdit, setSdEdit] = useState<SmartDevice | null>(null);
  const [adding, setAdding] = useState(false);
  // Awnings (Awnings module): fabric as far out as they are, drawn under everything else.
  const awningsOn = !!useModules().data?.find((m) => m.id === "awnings")?.enabled;
  const awningData = useAwnings(awningsOn).data;
  const awnings = awningsOn && awningData?.show_on_plan ? awningData.awnings : [];
  if (!plan) {
    return <p className="muted small">No floorplan yet. {admin ? "Upload one under Modules › Compass Connect › Floorplan." : "An admin can upload one."}</p>;
  }
  const posOf = (d: DeviceNow): Pos | null => (d.key in draft ? draft[d.key] : d.floorplan);
  const placed = data.devices.filter((d) => posOf(d) && onPlan(d));
  const unplaced = data.devices.filter((d) => !posOf(d) && onPlan(d) && (isLight(d) || ["holding_tank", "water_pump", "tank_heater"].includes(d.kind)));
  const lpPos = (t: TankNow): Pos | null => (LP + t.key in draft ? draft[LP + t.key] : t.floorplan ?? null);
  const lpPlaced = lpTanks.filter((t) => lpPos(t));
  const lpUnplaced = lpTanks.filter((t) => !lpPos(t));
  const snPos = (p: SonosPlayer): Pos | null => (SN + p.entity_id in draft ? draft[SN + p.entity_id] : p.floorplan ?? null);
  const snPlaced = speakers.filter((p) => snPos(p));
  const snUnplaced = speakers.filter((p) => !snPos(p));
  const sdPos = (d: SmartDevice): Pos | null => (SD + d.key in draft ? draft[SD + d.key] : d.floorplan ?? null);
  const sdPlaced = sensors.filter((d) => sdPos(d));
  const sdUnplaced = sensors.filter((d) => !sdPos(d));
  const awPlace = (a: Awning): Place => { const p = draft[AW + a.key]; return p ? { ...a.place, x: Math.round((p.x - a.place.width / 2) * 10) / 10, y: p.y } : a.place; };
  const room = apron(edit ? awnings.map((a) => ({ ...a, place: awPlace(a), status: "extended" as const })) : awnings); // free space for the fabric beside the picture, only while one is out
  const closeAll = () => { setOpen(null); setCamOpen(null); setSpkOpen(null); setSdOpen(null); };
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
      const own = Object.fromEntries(Object.entries(draft).filter(([k]) => !k.startsWith(LP) && !k.startsWith(SN) && !k.startsWith(SD) && !k.startsWith(AW)));
      const pick = (prefix: string) => Object.fromEntries(Object.entries(draft).filter(([k]) => k.startsWith(prefix)).map(([k, v]) => [k.slice(prefix.length), v]));
      const lp = pick(LP);
      const sn = pick(SN);
      const sd = pick(SD);
      const moved = awnings.filter((a) => draft[AW + a.key]);
      if (moved.length) await savePlaces(Object.fromEntries(moved.map((a) => [a.key, awPlace(a)])));
      if (Object.keys(sd).length) await put("/api/smart-devices/positions", { positions: sd });
      if (Object.keys(own).length) await put("/api/compass/positions", { positions: own });
      if (Object.keys(lp).length) await put("/api/propane/positions", { positions: lp });
      if (Object.keys(sn).length) await put("/api/sonos/positions", { positions: sn });
      await Promise.all(["compass", "propane", "sonos", "smart", "awnings"].map((k) => qc.invalidateQueries({ queryKey: [k] })));
      setDraft({});
      setEdit(false);
    } catch (err) {
      onError(errorMessage(err));
    } finally {
      setSaving(false);
    }
  };
  const openDev = open ? data.devices.find((d) => d.key === open) : undefined;

  return (
    <div className={`fp ${compact ? "fp-compact" : ""}`}>
      <div ref={box} className={`fp-box ${edit ? "fp-edit" : ""} ${placing ? "fp-placing" : ""}`} style={{ aspectRatio: `${plan.width} / ${plan.height}`, ...(room.top || room.bottom ? { marginTop: `${(room.top * plan.height) / plan.width}%`, marginBottom: `${(room.bottom * plan.height) / plan.width}%` } : {}) }}
        onClick={(e) => {
          if (!edit || !placing) return;
          const p = at(e);
          if (p) { setDraft({ ...draft, [placing]: p }); setPlacing(null); }
        }}
        onPointerMove={(e: RPointerEvent) => { if (drag) { const p = at(e); if (p) setDraft({ ...draft, [drag]: p }); } }}
        onPointerUp={() => setDrag(null)}>
        <img src={`/api/compass/floorplan?v=${plan.version}`} alt="RV floorplan" draggable={false} />
        {!edit && awningData && awnings.length > 0 && <AwningLayer data={awningData} />}
        {edit && awnings.map((a) => {
          const p = awPlace(a), k = AW + a.key;
          return (
            <div key={k}>
              <PlanFabric a={{ ...a, position: 100, status: "extended", motor: "stopped" }} risk={false} now={0} place={p} />
              <div className="fp-item" style={{ left: `${p.x + p.width / 2}%`, top: `${p.y}%` }}
                onPointerDown={(e) => { e.preventDefault(); e.stopPropagation(); setDrag(k); (e.target as Element).setPointerCapture?.(e.pointerId); }}>
                <span className="fp-edit-icon" title={`${a.name}: drag to move`}><span className="fp-label">{a.name}</span></span>
              </div>
            </div>
          );
        })}
        {placed.map((d) => {
          const p = posOf(d)!;
          return (
            <div key={d.key} className="fp-item" style={{ left: `${p.x}%`, top: `${p.y}%` }}
              onPointerDown={(e) => { if (edit) { e.preventDefault(); e.stopPropagation(); setDrag(d.key); (e.target as Element).setPointerCapture?.(e.pointerId); } }}>
              {edit ? (
                <span className="fp-edit-icon" title={`${d.name}: drag to move`}>{d.steps ? <StairArt d={d} size={30} /> : isLight(d) ? <Bulb on={false} size={22} /> : <Marker d={d} />}<span className="fp-label">{d.name}</span></span>
              ) : isLight(d) ? (
                <LightIcon d={d} onOpen={() => setOpen(d.key)} onError={onError} />
              ) : <Marker d={d} />}
            </div>
          );
        })}
        {lpPlaced.map((t) => {
          const p = lpPos(t)!;
          const k = LP + t.key;
          return (
            <div key={k} className="fp-item" style={{ left: `${p.x}%`, top: `${p.y}%` }}
              onPointerDown={(e) => { if (edit) { e.preventDefault(); e.stopPropagation(); setDrag(k); (e.target as Element).setPointerCapture?.(e.pointerId); } }}>
              {edit ? <span className="fp-edit-icon" title={`${t.name}: drag to move`}><PropaneChip t={t} /><span className="fp-label">{t.name}</span></span> : <PropaneChip t={t} />}
            </div>
          );
        })}
        {snPlaced.map((sp) => {
          const p = snPos(sp)!;
          const k = SN + sp.entity_id;
          return (
            <div key={k} className="fp-item" style={{ left: `${p.x}%`, top: `${p.y}%` }}
              onPointerDown={(e) => { if (edit) { e.preventDefault(); e.stopPropagation(); setDrag(k); (e.target as Element).setPointerCapture?.(e.pointerId); } }}>
              {edit ? <span className="fp-edit-icon" title={`${sp.name}: drag to move`}><SpeakerIcon p={sp} editing /><span className="fp-label">{sp.name}</span></span>
                : <SpeakerIcon p={sp} onClick={() => { setOpen(null); setCamOpen(null); setSpkOpen(sp.entity_id); }} />}
            </div>
          );
        })}
        {sdPlaced.map((d) => {
          const p = sdPos(d)!;
          const k = SD + d.key;
          return (
            <div key={k} className="fp-item" style={{ left: `${p.x}%`, top: `${p.y}%` }}
              onPointerDown={(e) => { if (edit) { e.preventDefault(); e.stopPropagation(); setDrag(k); (e.target as Element).setPointerCapture?.(e.pointerId); } }}>
              <SmartMarker d={d} editing={edit} onClick={() => { closeAll(); setSdOpen(d.key); }} />
            </div>
          );
        })}
        {(() => {
          const d = sdOpen && !edit ? sensors.find((x) => x.key === sdOpen) : undefined;
          return d?.floorplan ? <SmartPopover d={d} pos={d.floorplan} onClose={() => setSdOpen(null)} onOpenFull={() => { setSdOpen(null); setSdFull(d.key); }} /> : null;
        })()}
        {(() => {
          const sp = spkOpen && !edit ? speakers.find((x) => x.entity_id === spkOpen) : undefined;
          return sp?.floorplan ? <SpeakerPopover p={sp} pos={sp.floorplan} canControl={!!sonos.data?.can_control} onClose={() => setSpkOpen(null)} onError={onError} /> : null;
        })()}
        {!edit && (cams.data?.cameras ?? []).filter((c) => c.floorplan).map((c) => (
          <div key={`cam-${c.key}`} className="fp-item" style={{ left: `${c.floorplan!.x}%`, top: `${c.floorplan!.y}%` }}>
            <CameraIcon c={c} onClick={() => { setOpen(null); setCamOpen(c.key); }} />
          </div>
        ))}
        {(() => {
          const c = camOpen && !edit ? cams.data?.cameras.find((x) => x.key === camOpen) : undefined;
          return c?.floorplan ? <CameraPopover c={c} pos={c.floorplan} onClose={() => setCamOpen(null)} /> : null;
        })()}
        {outlets.data && <OutletLayer data={outlets.data} onError={onError} hidden={edit} />}
        {openDev && !edit && openDev.floorplan && <LightPopover d={openDev} pos={openDev.floorplan} presets={data.light_presets} onClose={() => setOpen(null)} onError={onError} />}
      </div>
      {admin && !compact && (
        <div className="fp-tools">
          {!edit ? (
            <div className="row">
              <button type="button" onClick={() => setEdit(true)}>Place icons</button>
              {smartOn && <button type="button" onClick={() => setAdding(true)}>+ Add device</button>}
            </div>
          ) : (
            <>
              <p className="small muted">Drag an icon to move it. To add one, pick it below and then tap its spot on the plan.</p>
              <div className="chips">
                {unplaced.map((d) => <button key={d.key} type="button" className={placing === d.key ? "active" : ""} onClick={() => setPlacing(placing === d.key ? null : d.key)}>{d.name}</button>)}
                {lpUnplaced.map((t) => <button key={LP + t.key} type="button" className={placing === LP + t.key ? "active" : ""} onClick={() => setPlacing(placing === LP + t.key ? null : LP + t.key)}>Propane: {t.name}</button>)}
                {sdUnplaced.map((d) => <button key={SD + d.key} type="button" className={placing === SD + d.key ? "active" : ""} onClick={() => setPlacing(placing === SD + d.key ? null : SD + d.key)}>{d.type_label}: {d.name}</button>)}
                {snUnplaced.map((p) => <button key={SN + p.entity_id} type="button" className={placing === SN + p.entity_id ? "active" : ""} onClick={() => setPlacing(placing === SN + p.entity_id ? null : SN + p.entity_id)}>Speaker: {p.name}</button>)}
                {sdPlaced.map((d) => <button key={`rm-${SD}${d.key}`} type="button" className="fp-remove" title="Takes the marker off the plan. The device stays set up and nothing changes in Home Assistant." onClick={() => setDraft({ ...draft, [SD + d.key]: null })}>Remove {d.name}</button>)}
                {snPlaced.map((p) => <button key={`rm-${SN}${p.entity_id}`} type="button" className="fp-remove" onClick={() => setDraft({ ...draft, [SN + p.entity_id]: null })}>Remove {p.name} speaker</button>)}
                {lpPlaced.map((t) => <button key={`rm-${LP}${t.key}`} type="button" className="fp-remove" onClick={() => setDraft({ ...draft, [LP + t.key]: null })}>Remove {t.name}</button>)}
                {placed.map((d) => <button key={`rm-${d.key}`} type="button" className="fp-remove" onClick={() => setDraft({ ...draft, [d.key]: null })}>Remove {d.name}</button>)}
              </div>
              <div className="row">
                <button type="button" className="primary" disabled={saving || Object.keys(draft).length === 0} onClick={save}>Save positions</button>
                {smartOn && <button type="button" onClick={() => setAdding(true)}>+ Add device</button>}
                <button type="button" onClick={() => { setDraft({}); setEdit(false); setPlacing(null); }}>Cancel</button>
              </div>
            </>
          )}
        </div>
      )}
      {(() => {
        const d = sdFull ? (smart.data?.devices ?? []).find((x) => x.key === sdFull) : undefined;
        return d ? <DeviceDetail d={d} onClose={() => setSdFull(null)} onEdit={admin ? () => { setSdFull(null); setSdEdit(d); } : undefined} /> : null;
      })()}
      {sdEdit && <DeviceEditor device={sdEdit} onClose={() => setSdEdit(null)} />}
      {adding && (
        <DeviceEditor onClose={() => setAdding(false)} onSaved={(a) => {
          // A new device is never placed by guesswork: open edit mode and let the admin tap its spot.
          setEdit(true);
          setPlacing(a.kind === "smart" ? SD + a.key : a.key);
        }} />
      )}
    </div>
  );
}
