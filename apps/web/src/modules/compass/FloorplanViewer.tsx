import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Link } from "react-router-dom";
import { Icon } from "../../core/Icon";
import { useMe, useModules } from "../../core/hooks";
import { RotationContext, turnsFor } from "../../core/rotation";
import { atLeast } from "../../core/types";
import { AwningDetails, atRisk, useAwningClock } from "../awnings/Views";
import { PlanFabric } from "../awnings/PlanLayer";
import { apron, brief, drawn as fabricPart, useAwnings } from "../awnings/data";
import { CameraPopover } from "../cameras/CameraMap";
import { useCameras } from "../cameras/data";
import { useMobilePrefs, useSaveMobilePrefs } from "../control_center/mobilePrefs";
import { isPending as outletPending, stateLabel, useOutlets } from "../outlets/data";
import { OutletIcon } from "../outlets/OutletIcon";
import { OutletPopover } from "../outlets/OutletMap";
import { LEVEL_LABEL, lb, usePropane } from "../propane/data";
import { DeviceEditor } from "../smart_devices/DeviceEditor";
import { DeviceDetail } from "../smart_devices/DeviceViews";
import { markerLines, markerState, SmartPopover } from "../smart_devices/FloorplanLayer";
import { SmartIcon } from "../smart_devices/SmartIcon";
import { useSmart } from "../smart_devices/data";
import type { SmartDevice } from "../smart_devices/types";
import { isPlaying, stateText as speakerText, useSonos } from "../sonos/data";
import { SpeakerPopover } from "../sonos/SpeakerMap";
import { lightCss } from "./ColorControl";
import { useLightPress } from "./Floorplan";
import { Bulb } from "./LightControl";
import { LightControls } from "./LightSheet";
import { rowStatus } from "./MobileLighting";
import { StairArt } from "./Stairs";
import { PlanSurface, type SurfaceHandle } from "./PlanSurface";
import { isDimmable, isLight, levelLabel, onPlan, pctText, shownState, TANK_TYPE_LABEL } from "./data";
import { placeMarkers, type Placed, type Size } from "./planView";
import type { CompassNow, DeviceNow } from "./types";

/** Everything that can be shown on the plan, by layer. Unknown kinds of equipment land in "equipment" or "sensors". */
export const LAYERS = [
  ["climate", "Temperature & humidity", "thermometer"], ["lighting", "Lighting", "bulb"], ["cameras", "Cameras", "camera"],
  ["doors", "Doors & locks", "door"], ["leaks", "Leak sensors", "drop"], ["tanks", "Tank levels", "tank"], ["propane", "Propane", "flame"],
  ["outlets", "Outlets", "plug"], ["awnings", "Awnings", "awning"], ["speakers", "Speakers", "music"], ["equipment", "Pump & heater", "gauge"], ["sensors", "Other sensors", "sensor"],
] as const;
export type LayerId = (typeof LAYERS)[number][0];

const SMART_LAYER: Record<string, LayerId> = { climate: "climate", leak: "leaks", contact: "doors" };

interface Mark {
  id: string; layer: LayerId; x: number; y: number;
  name: string;
  /** The reading beside the icon when there is room, one line each. */
  lines: string[];
  face: ReactNode;
  tone?: string;
  light?: DeviceNow;
  /** Details, shown in a panel. */
  panel: (close: () => void) => ReactNode;
}

/** Name and readings of something that has no controls (tanks, propane, pump). */
function InfoPanel({ title, rows, to, link, onClose }: { title: string; rows: [string, string | null | undefined][]; to: string; link: string; onClose: () => void }) {
  return (
    <div className="fp-pop tile" role="dialog" aria-label={`${title} details`}>
      <div className="row"><strong className="grow">{title}</strong><button type="button" aria-label="Close" onClick={onClose}>×</button></div>
      <dl className="fpv-facts">{rows.filter(([, v]) => v).map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
      <Link to={to} className="button-link">{link}</Link>
    </div>
  );
}

function deviceMark(d: DeviceNow, onError: (m: string) => void): Mark {
  const base = { id: d.key, x: d.floorplan!.x, y: d.floorplan!.y, name: d.name };
  if (isLight(d)) {
    const { on, brightness } = shownState(d);
    return {
      ...base, layer: "lighting", light: d, tone: `fpv-light ${on ? "fpv-lit" : ""} ${d.available ? "" : "fpv-off"}`,
      lines: [!d.available ? "Unavailable" : on ? (isDimmable(d) && brightness !== null ? `${brightness}%` : "On") : "Off"],
      face: d.steps ? <StairArt d={d} size={28} /> : <Bulb on={on} unavailable={!d.available} size={21} color={lightCss(d)} />,
      panel: (close) => <div className="fp-pop tile" role="dialog" aria-label={`${d.name} controls`}><LightControls d={d} onClose={close} onError={onError} /></div>,
    };
  }
  if (d.kind === "holding_tank") {
    const value = d.available ? pctText(d.value) : "?";
    return {
      ...base, layer: "tanks", lines: [value], face: value, tone: `fpv-text fpv-tank-${d.tank_type} ${d.severity ? `fpv-${d.severity}` : ""}`,
      panel: (close) => <InfoPanel title={d.name} to="/tanks" link="Open Tanks" onClose={close} rows={[
        ["Level", value], ["Status", d.available ? levelLabel(d) ?? "OK" : "Unavailable"], ["Type", TANK_TYPE_LABEL[d.tank_type ?? ""]],
        ["About", d.estimated_gal != null && d.capacity_gal ? `${Math.round(d.estimated_gal)} of ${d.capacity_gal} gal` : null], ["Valve", d.valve_open ? "Left open" : null],
      ]} />,
    };
  }
  const value = !d.available || d.is_on == null ? "?" : d.is_on ? "On" : "Off";
  return {
    ...base, layer: "equipment", lines: [value], face: <Icon name={d.kind === "water_pump" ? "drop" : "zap"} size={19} />, tone: d.is_on ? "fpv-on" : "",
    panel: (close) => <InfoPanel title={d.name} to={d.submodule === "water" ? "/tanks" : "/compass"} link={d.submodule === "water" ? "Open Tanks" : "Open Compass"} onClose={close}
      rows={[["State", value], ["Kind", d.kind_label]]} />,
  };
}

/** Everything placed on the plan, from the same live data as the big floor plan. */
function useMarks(data: CompassNow, admin: boolean, onError: (m: string) => void, onFull: (key: string) => void) {
  const modules = useModules().data;
  const on = (id: string) => !!modules?.find((m) => m.id === id)?.enabled;
  const cams = useCameras(on("cameras")).data;
  const outlets = useOutlets(on("outlets")).data;
  const propane = usePropane(on("propane")).data;
  const sonos = useSonos(on("sonos")).data;
  const smart = useSmart(on("smart_devices"), admin).data;
  const awn = useAwnings(on("awnings")).data;
  const awnings = on("awnings") && awn?.show_on_plan ? awn : undefined;
  const awNow = useAwningClock(!!awnings?.awnings.some((a) => a.status === "moving"));
  const marks: Mark[] = data.devices.filter((d) => d.floorplan && onPlan(d)).map((d) => deviceMark(d, onError));
  if (on("smart_devices")) for (const d of smart?.devices ?? []) {
    if (!d.enabled || !d.show_floorplan || !d.floorplan) continue;
    const temp = d.climate && d.capabilities.includes("temperature") ? d.climate.temperature ?? d.climate.last_known_temperature : null;
    marks.push({
      id: `sd:${d.key}`, layer: SMART_LAYER[d.category] ?? "sensors", ...d.floorplan, name: d.name, lines: markerLines(d),
      face: temp !== null ? `${Math.round(temp)}°` : <SmartIcon name={d.leak?.active ? "leak" : d.icon} open={d.contact?.state === "open"} size={20} />,
      tone: `${markerState(d)} ${temp !== null ? "fpv-text" : ""}`,
      panel: (close) => <SmartPopover d={d} pos={d.floorplan!} onClose={close} onOpenFull={() => { close(); onFull(d.key); }} />,
    });
  }
  if (on("propane")) for (const t of propane?.tanks ?? []) {
    if (!t.floorplan) continue;
    const value = pctText(t.percent);
    marks.push({
      id: `lp:${t.key}`, layer: "propane", ...t.floorplan, name: t.name, lines: [value], face: value,
      tone: `fpv-text fpv-lp ${t.availability !== "ok" ? "fpv-off" : t.level_status === "warning" || t.level_status === "critical" ? `fpv-${t.level_status}` : ""}`,
      panel: (close) => <InfoPanel title={`${t.name} propane`} to="/propane" link="Open Propane" onClose={close} rows={[
        ["Level", `${value}${t.availability !== "ok" ? " (last known)" : ""}`], ["Left", t.remaining_lb != null ? `${lb(t.remaining_lb)} of ${t.capacity_lb} lb` : null], ["Status", LEVEL_LABEL[t.level_status]],
      ]} />,
    });
  }
  if (on("cameras")) for (const c of cams?.cameras ?? []) {
    if (c.floorplan) marks.push({
      id: `cam:${c.key}`, layer: "cameras", ...c.floorplan, name: c.name, lines: [c.available ? (c.battery_low ? "Low battery" : "Camera") : "Unavailable"],
      face: <Icon name="camera" size={19} />, tone: `fpv-cam ${c.battery_low ? "fpv-warning" : ""} ${c.available ? "" : "fpv-off"}`,
      panel: (close) => <CameraPopover c={c} pos={c.floorplan!} onClose={close} />,
    });
  }
  if (on("outlets")) for (const o of (outlets?.devices ?? []).flatMap((d) => d.outlets)) {
    if (o.floorplan) marks.push({
      id: `ol:${o.key}`, layer: "outlets", ...o.floorplan, name: o.name, lines: [stateLabel(o)], face: <OutletIcon name={o.icon} size={19} />,
      tone: `${o.state === "on" ? "fpv-on" : ""} ${o.available ? "" : "fpv-off"} ${outletPending(o) ? "fpv-busy" : ""}`,
      panel: (close) => <OutletPopover o={o} data={outlets!} pos={o.floorplan!} onClose={close} onError={onError} />,
    });
  }
  if (on("sonos")) for (const p of sonos?.players ?? []) {
    if (p.floorplan) marks.push({
      id: `sn:${p.entity_id}`, layer: "speakers", ...p.floorplan, name: p.name, lines: [speakerText(p)], face: <Icon name="speaker" size={19} />,
      tone: `${isPlaying(p) ? "fpv-on" : ""} ${p.available ? "" : "fpv-off"}`,
      panel: (close) => <SpeakerPopover p={p} pos={p.floorplan!} canControl={!!sonos!.can_control} onClose={close} onError={onError} />,
    });
  }
  for (const a of awnings?.awnings ?? []) {
    const out = a.status === "moving" ? 0.5 : fabricPart(a, awNow).part; // the marker waits in one place while the fabric moves
    marks.push({
      id: `aw:${a.key}`, layer: "awnings", x: a.place.x + a.place.width / 2, y: a.place.y + (a.place.side === "up" ? -1 : 1) * a.place.reach * out * 0.6, name: a.name,
      lines: [brief(a, awNow)], face: <Icon name={atRisk(a, awnings!.weather) ? "wind" : "awning"} size={19} />,
      tone: `${atRisk(a, awnings!.weather) ? "fpv-critical" : a.status === "unknown" ? "fpv-off" : a.exposure === "out" ? "fpv-warning" : "fpv-on"}`,
      panel: (close) => <AwningDetails a={a} w={awnings!.weather} tz={awnings!.timezone} onClose={close} />,
    });
  }
  return { marks, smart: smart?.devices ?? [], awnings, awNow };
}

const NAME_MAX = 22;
const short = (s: string, n = NAME_MAX) => (s.length > n ? `${s.slice(0, n - 1).trimEnd()}…` : s);
/** Room the text needs, estimated from its letters (12 px bold), so nothing has to be drawn to find out. */
export const labelSize = (name: string, lines: string[]): Size => ({ w: Math.ceil(Math.max(short(name).length * 6.6, ...lines.map((l) => short(l, 26).length * 7.2)) + 18), h: 8 + 15 * (1 + lines.length) });

function MarkButton({ m, at, onOpen, onError }: { m: Mark; at: Placed; onOpen: () => void; onError: (msg: string) => void }) {
  const label = `${m.name}: ${m.lines.join(", ")}`;
  const cls = `fpv-mark ${m.tone ?? ""} ${at.side ? `fpv-has-text fpv-${at.side}` : ""}`;
  const inside = (
    <>
      <span className="fpv-face">{m.face}</span>
      {at.side && <span className="fpv-label"><span>{short(m.name)}</span>{m.lines.map((l, i) => <strong key={i}>{short(l, 26)}</strong>)}</span>}
    </>
  );
  if (m.light) return <LightMark d={m.light} className={cls} onOpen={onOpen} onError={onError}>{inside}</LightMark>;
  return <button type="button" className={cls} aria-label={`${label}. Open details.`} onClick={onOpen}>{inside}</button>;
}

function LightMark({ d, className, onOpen, onError, children }: { d: DeviceNow; className: string; onOpen: () => void; onError: (m: string) => void; children: ReactNode }) {
  const press = useLightPress(d, onOpen, onError);
  const { on } = shownState(d);
  // A light that can't be switched now still opens, to say why.
  const usable = d.can_control || isDimmable(d);
  return (
    <button type="button" className={`${className} ${d.pending?.status === "sent" ? "fpv-busy" : ""}`} aria-pressed={on ?? undefined}
      aria-label={`${d.name}, ${rowStatus(d)}${isDimmable(d) ? ". Hold for brightness" : ""}`} {...press} onClick={usable ? press.onClick : onOpen}>
      {children}
    </button>
  );
}

function LayerPanel({ counts, hidden, onChange, onClose }: { counts: Map<LayerId, number>; hidden: Set<string>; onChange: (hidden: string[]) => void; onClose: () => void }) {
  const present = LAYERS.filter(([id]) => counts.get(id));
  const ids = present.map(([id]) => id as string);
  const others = [...hidden].filter((id) => !ids.includes(id)); // of a module that is turned off just now
  return (
    <div className="fpv-layers" id="fpv-layers" role="group" aria-label="What the floor plan shows">
      <div className="fpv-layers-head">
        <strong className="grow">Show on plan</strong>
        <button type="button" disabled={ids.every((id) => !hidden.has(id))} onClick={() => onChange(others)}>Show all</button>
        <button type="button" disabled={ids.every((id) => hidden.has(id))} onClick={() => onChange([...others, ...ids])}>Hide all</button>
        <button type="button" className="fpv-layers-x" aria-label="Close layers" onClick={onClose}><Icon name="close" size={18} /></button>
      </div>
      <div className="fpv-layer-list">
        {present.map(([id, name, icon]) => (
          <label key={id}>
            <Icon name={icon} size={20} /><span className="grow">{name} <span className="muted small">{counts.get(id)}</span></span>
            <input type="checkbox" role="switch" checked={!hidden.has(id)} onChange={(e) => onChange(e.target.checked ? [...hidden].filter((x) => x !== id) : [...hidden, id])} />
          </label>
        ))}
      </div>
      <p className="small muted">Tap a light to switch it, hold it for brightness. Tap anything else for details.</p>
    </div>
  );
}

/** The interactive floor plan over the whole screen of a phone, lying on its side so the RV fills the long edge. */
export function FloorplanViewer({ data, onClose }: { data: CompassNow; onClose: () => void }) {
  const me = useMe().data;
  const admin = !!me && atLeast(me.role, "admin");
  const plan = data.floorplan!;
  const root = useRef<HTMLDivElement>(null);
  const closer = useRef<HTMLButtonElement>(null);
  const surface = useRef<SurfaceHandle>(null);
  const [screen, setScreen] = useState<Size>(() => ({ w: window.innerWidth, h: window.innerHeight }));
  const [turn, setTurn] = useState(0);
  const [layersOpen, setLayersOpen] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const [full, setFull] = useState<string | null>(null);
  const [editing, setEditing] = useState<SmartDevice | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [drawn, setDrawn] = useState<{ plan: Size; scale: number }>({ plan: { w: 0, h: 0 }, scale: 1 });
  const prefs = useMobilePrefs();
  const save = useSaveMobilePrefs(setMsg);
  const { marks, smart, awnings, awNow } = useMarks(data, admin, setMsg, setFull);

  const upright = screen.h > screen.w;
  // The phone was turned: start again from the automatic direction, so the view is never turned twice.
  const [wasUpright, setWasUpright] = useState(upright);
  if (wasUpright !== upright) { setWasUpright(upright); setTurn(0); }
  const turns = turnsFor(screen.w, screen.h);
  const angle = turns[turn % turns.length];
  const side = angle === 90 || angle === 270;
  const stage: Size = side ? { w: screen.h, h: screen.w } : screen;

  useEffect(() => {
    const el = root.current!;
    const measure = () => setScreen((old) => (old.w === el.clientWidth && old.h === el.clientHeight ? old : { w: el.clientWidth, h: el.clientHeight }));
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    document.documentElement.classList.add("fpv-open");
    closer.current?.focus({ preventScroll: true });
    return () => { ro.disconnect(); document.documentElement.classList.remove("fpv-open"); };
  }, []);
  const inFront = !!(open || full || editing);
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") { if (open) setOpen(null); else if (!inFront) onClose(); } };
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [open, inFront, onClose]);
  useEffect(() => {
    if (!msg) return;
    const t = setTimeout(() => setMsg(null), 6000);
    return () => clearTimeout(t);
  }, [msg]);

  const hidden = useMemo(() => new Set(prefs.data?.hidden_layers ?? []), [prefs.data]);
  const counts = new Map<LayerId, number>();
  marks.forEach((m) => counts.set(m.layer, (counts.get(m.layer) ?? 0) + 1));
  // Wait for the person's choice of layers rather than flash the ones they switched off.
  const awShown = !prefs.isLoading && !hidden.has("awnings") ? awnings?.awnings ?? [] : [];
  // While an awning is out, the plane is taller than the picture, so its fabric has room. y counts on the whole plane.
  const room = apron(awShown), tall = 100 + room.top + room.bottom;
  const onPlane = (y: number) => ((y + room.top) / tall) * 100;
  const visible = prefs.isLoading ? [] : marks.filter((m) => !hidden.has(m.layer)).map((m) => (tall === 100 ? m : { ...m, y: onPlane(m.y) }));
  // Only positions, texts and zoom decide the layout, so live readings don't make the markers jump about.
  const layoutKey = visible.map((m) => `${m.id}@${m.x},${m.y},${labelSize(m.name, m.lines).w}`).join("|");
  const places = useMemo(
    () => placeMarkers(visible.map((m) => ({ id: m.id, x: m.x, y: m.y, label: labelSize(m.name, m.lines) })), drawn.plan, drawn.scale),
    [layoutKey, drawn], // eslint-disable-line react-hooks/exhaustive-deps
  );
  const openMark = open ? marks.find((m) => m.id === open) : undefined;
  const fullDevice = full ? smart.find((d) => d.key === full) : undefined;
  const closePanel = useMemo(() => () => setOpen(null), []);
  const move = { 0: "none", 90: `translate(${screen.w}px, 0) rotate(90deg)`, 180: `translate(${screen.w}px, ${screen.h}px) rotate(180deg)`, 270: `translate(0, ${screen.h}px) rotate(-90deg)` }[angle];

  return createPortal(
    <RotationContext.Provider value={angle}>
      <div ref={root} className="fpv" role="dialog" aria-modal="true" aria-label="Floor plan">
        <div className={`fpv-stage fpv-turn-${angle} ${stage.w > stage.h ? "fpv-long" : "fpv-tall"}`}
          style={{ width: stage.w, height: stage.h, transform: move, "--stage-h": `${stage.h}px`, "--stage-w": `${stage.w}px` } as React.CSSProperties}>
          <header className="fpv-bar">
            <strong className="grow">Floor Plan</strong>
            <button type="button" aria-expanded={layersOpen} aria-controls="fpv-layers" className={layersOpen ? "on" : ""} onClick={() => { setOpen(null); setLayersOpen(!layersOpen); }}>
              <Icon name="layers" size={20} /><span>Layers</span>{hidden.size > 0 && visible.length < marks.length && <i className="fpv-dot" aria-label="Some layers are hidden" />}
            </button>
            <button type="button" aria-label="Rotate the floor plan" onClick={() => setTurn(turn + 1)}><Icon name="rotate" size={20} /></button>
            <button type="button" aria-label="Reset zoom" disabled={drawn.scale <= 1.01} onClick={() => surface.current?.reset()}><Icon name="fit" size={20} /></button>
            <button ref={closer} type="button" className="fpv-close" aria-label="Close the floor plan" onClick={onClose}><Icon name="close" size={22} /></button>
          </header>
          <PlanSurface aspect={(plan.width / plan.height) * (100 / tall)} angle={angle} handle={surface} onPlan={(p, scale) => setDrawn({ plan: p, scale })}>
            <img src={`/api/compass/floorplan?v=${plan.version}`} alt="RV floor plan" draggable={false} style={tall === 100 ? undefined : { top: `${onPlane(0)}%`, bottom: "auto", height: `${10_000 / tall}%` }} />
            {awShown.map((a) => <PlanFabric key={a.key} a={a} risk={atRisk(a, awnings!.weather)} now={awNow} place={{ ...a.place, y: onPlane(a.place.y), reach: (a.place.reach / tall) * 100 }} />)}
            {drawn.plan.w > 0 && (
              <svg className="fpv-leads" aria-hidden="true">
                {visible.map((m) => {
                  const p = places.get(m.id);
                  if (!p || Math.hypot(p.dx, p.dy) < 16) return null;
                  const x = (m.x / 100) * drawn.plan.w, y = (m.y / 100) * drawn.plan.h;
                  return <g key={m.id}><line x1={x} y1={y} x2={x + p.dx} y2={y + p.dy} /><circle cx={x} cy={y} r="3" /></g>;
                })}
              </svg>
            )}
            {drawn.plan.w > 0 && visible.map((m) => {
              const p = places.get(m.id);
              return p && (
                <div key={m.id} className="fpv-item" style={{ left: `calc(${m.x}% + ${p.dx}px)`, top: `calc(${m.y}% + ${p.dy}px)` }}>
                  <MarkButton m={m} at={p} onOpen={() => { setLayersOpen(false); setOpen(m.id); }} onError={setMsg} />
                </div>
              );
            })}
          </PlanSurface>
          {layersOpen && <LayerPanel counts={counts} hidden={hidden} onChange={(h) => save.mutate({ hidden_layers: h })} onClose={() => setLayersOpen(false)} />}
          {openMark && <PanelHost left={openMark.x > 50} onClose={closePanel}>{openMark.panel(closePanel)}</PanelHost>}
          {msg && <p className="fpv-msg" role="alert">{msg}</p>}
          {fullDevice && <DeviceDetail d={fullDevice} onClose={() => setFull(null)} onEdit={admin ? () => { setFull(null); setEditing(fullDevice); } : undefined} />}
          {editing && <DeviceEditor device={editing} onClose={() => setEditing(null)} />}
        </div>
      </div>
    </RotationContext.Provider>,
    document.body,
  );
}

/** Keeps a marker's panel on the half of the screen away from the marker. A tap elsewhere closes it. */
function PanelHost({ left, onClose, children }: { left: boolean; onClose: () => void; children: ReactNode }) {
  const el = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const away = (e: PointerEvent) => { if (el.current && !el.current.contains(e.target as Node)) onClose(); };
    document.addEventListener("pointerdown", away);
    return () => document.removeEventListener("pointerdown", away);
  }, [onClose]);
  return <div ref={el} className={`fpv-panel ${left ? "fpv-panel-left" : "fpv-panel-right"}`}>{children}</div>;
}
