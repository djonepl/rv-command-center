import { useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { lightCss } from "../../modules/compass/ColorControl";
import { isDimmable, isLight, isTank, onPlan, shownState, useCommand, useCompass } from "../../modules/compass/data";
import type { DeviceNow } from "../../modules/compass/types";
import { useCameras } from "../../modules/cameras/data";
import { isPending, stateLabel, useOutlets } from "../../modules/outlets/data";
import { usePropane } from "../../modules/propane/data";
import { useSmart } from "../../modules/smart_devices/data";
import { markerValue } from "../../modules/smart_devices/FloorplanLayer";
import { hasMedia, isPlaying, stateText, useSonos } from "../../modules/sonos/data";
import { useAct, useOn, useTv } from "../context";
import { Bottles, Bulb, Camera, Door, Drop, Outlet, Small, Speaker, Thermometer } from "../icons";
import { bottles, lightText, pct, tankList, type Tone } from "../model";
import { fillPlan, separate } from "../spread";
import { Empty, Heading, PagedGrid, Press, Tile } from "../ui";
import { useOutletPress } from "./Details";
import { useLightPress } from "./Lights";

export interface Marker {
  id: string; name: string; x: number; y: number; state: string; tone: Tone; lit: boolean; off: boolean;
  /** What OK does, or why it can't. */
  hint: string;
  icon: ReactNode; art: ReactNode; chip: string | null; press: () => void;
}

/** Every placed device from the dashboard's floorplan, with the same positions (percent of the picture). */
function useMarkers(): { markers: Marker[]; loading: boolean } {
  const on = useOn();
  const { open, openDialog, goTab, prefs, toast } = useTv();
  const act = useAct();
  const compass = useCompass(on("compass")), smart = useSmart(on("smart_devices")), propane = usePropane(on("propane"));
  const sonos = useSonos(on("sonos")), cameras = useCameras(on("cameras")), outlets = useOutlets(on("outlets"));
  const light = useLightPress(), outlet = useOutletPress();
  const water = useCommand((m) => toast(m, "bad"));
  const hint = (can: boolean, verb: string, why?: string | null) => (prefs.viewOnly ? "View only" : can ? verb : why || "Can't be switched right now");
  const out: Marker[] = [];

  const tanks = new Map(tankList(compass.data, undefined).map((t) => [t.key, t]));
  for (const d of compass.data?.devices ?? []) {
    if (!d.floorplan || !d.enabled || !d.visible || !onPlan(d)) continue;
    const base = { id: d.key, name: d.name, ...d.floorplan };
    if (isLight(d)) {
      const lit = !!shownState(d).on, dim = isDimmable(d) && d.available;
      out.push({ ...base, state: lightText(d), tone: d.available ? (lit ? "ok" : "normal") : "muted", lit, off: !d.available, chip: null,
        hint: dim ? "OK for brightness" + (d.color?.supports_color ? " and color" : "") : hint(d.can_control, "OK to toggle", d.control_blocked?.message),
        icon: <Small name="lights" />, art: <Bulb on={lit} missing={!d.available} color={lightCss(d)} />, press: () => light(d) });
    } else if (isTank(d)) {
      const t = tanks.get(d.key);
      if (!t) continue;
      out.push({ ...base, state: t.value === null ? "No reading" : pct(t.value), tone: t.value === null ? "muted" : t.severity === "critical" ? "bad" : t.severity ? "warn" : "normal", lit: false, off: t.value === null,
        chip: pct(t.value), hint: "OK for all tanks", icon: null, art: <Drop hue={t.value === null ? "dim" : t.severity ? "amber" : "cream"} />, press: () => open("tanks") });
    } else if (d.kind === "water_pump" || d.kind === "tank_heater") {
      const lit = !!shownState(d).on;
      out.push({ ...base, state: waterText(d), tone: d.available ? "normal" : "muted", lit, off: !d.available, chip: null, hint: hint(d.can_control, "OK to toggle", d.control_blocked?.message),
        icon: d.kind === "water_pump" ? <Drop hue={lit ? "gold" : "cream"} /> : <Small name="climate" />, art: d.kind === "water_pump" ? <Drop hue={lit ? "amber" : "cream"} /> : <Thermometer hue={lit ? "amber" : "cream"} />,
        press: () => act(d.can_control, d.control_blocked?.message, () => { if (d.pending?.status !== "sent") water.mutate({ key: d.key, action: lit ? "off" : "on" }); }) });
    }
  }
  for (const b of bottles(propane.data)) {
    if (!b.tank.floorplan) continue;
    out.push({ id: `lp-${b.key}`, name: b.side === b.tank.name ? b.side : `${b.side} propane`, ...b.tank.floorplan, state: b.value === null ? "Unavailable" : `${pct(b.value)}${b.stale ? " · old" : ""}`, lit: false, off: b.value === null, chip: pct(b.value),
      tone: b.value === null ? "muted" : b.status === "critical" ? "bad" : b.status === "warning" ? "warn" : "normal", hint: "OK for propane", icon: null, art: <Bottles hues={[b.value === null ? "dim" : "amber"]} />, press: () => open("propane") });
  }
  for (const d of smart.data?.devices ?? []) {
    if (!d.floorplan || d.enabled === false || !d.show_floorplan) continue;
    const wet = !!d.leak?.active, isOpen = d.contact?.state === "open", gone = d.availability !== "online" && !wet;
    const tone: Tone = wet ? "bad" : gone ? "muted" : isOpen ? "warn" : "normal";
    out.push({ id: `sd-${d.key}`, name: d.name, ...d.floorplan, state: wet ? "Water detected" : gone && !d.climate ? "Unavailable" : markerValue(d) + (gone ? " · offline" : ""), tone, lit: false, off: gone, hint: "OK for details",
      chip: d.climate && (d.climate.temperature ?? d.climate.last_known_temperature) !== null ? `${Math.round((d.climate.temperature ?? d.climate.last_known_temperature)!)}°` : null,
      icon: d.leak ? <Drop hue={wet ? "red" : gone ? "dim" : "cream"} /> : d.contact ? <Door open={isOpen} hue={isOpen ? "amber" : gone ? "dim" : "cream"} /> : <Small name="climate" />,
      art: d.leak ? <Drop hue={wet ? "red" : gone ? "dim" : "sage"} /> : d.contact ? <Door open={isOpen} hue={isOpen ? "amber" : gone ? "dim" : "sage"} /> : <Thermometer hue={gone ? "dim" : "cream"} />,
      press: () => openDialog({ type: "sensor", key: d.key }) });
  }
  for (const p of sonos.data?.players ?? []) {
    if (!p.floorplan) continue;
    const playing = isPlaying(p);
    out.push({ id: `sn-${p.entity_id}`, name: `${p.name} speaker`, ...p.floorplan, state: p.available ? (playing ? "Playing" : hasMedia(p) ? "Paused" : stateText(p)) : "Unavailable", tone: p.available ? "normal" : "muted", lit: playing, off: !p.available, chip: null,
      hint: "OK for media", icon: <Small name="music" />, art: <Speaker hue={p.available ? "copper" : "dim"} />, press: () => goTab("media", p.entity_id) });
  }
  for (const c of cameras.data?.cameras ?? []) {
    if (!c.floorplan) continue;
    out.push({ id: `cam-${c.key}`, name: c.name, ...c.floorplan, state: c.available ? "Online" : "Unavailable", tone: c.available ? "normal" : "muted", lit: false, off: !c.available, chip: null,
      hint: "OK for the picture", icon: <Camera hue={c.available ? "cream" : "dim"} />, art: <Camera hue={c.available ? "cream" : "dim"} />, press: () => openDialog({ type: "camera", key: c.key }) });
  }
  for (const o of (outlets.data?.devices ?? []).flatMap((d) => d.outlets)) {
    if (!o.floorplan) continue;
    out.push({ id: `out-${o.key}`, name: o.name, ...o.floorplan, state: stateLabel(o), tone: o.available ? "normal" : "muted", lit: o.state === "on", off: !o.available, chip: null, hint: hint(o.can_control || isPending(o), "OK to toggle", o.control_blocked),
      icon: <Small name="utilities" />, art: <Outlet hue={o.state === "on" ? "amber" : o.available ? "cream" : "dim"} />, press: () => outlet.press(o) });
  }
  return { markers: out, loading: [compass, smart, propane].some((q) => q.isLoading) };
}

function waterText(d: DeviceNow) {
  if (!d.available) return "Unavailable";
  if (d.pending?.status === "sent") return d.pending.action === "on" ? "Turning on…" : "Turning off…";
  const { on } = shownState(d);
  return on === null ? "Unknown" : on ? "On" : "Off";
}

export function FloorplanView() {
  const on = useOn();
  const { param } = useTv();
  const compass = useCompass(on("compass")), smart = useSmart(on("smart_devices"));
  const plan = compass.data?.floorplan ?? smart.data?.floorplan ?? null;
  const { markers, loading } = useMarkers();
  if (loading) return <Empty>Loading…</Empty>;
  if (param === "list" || !plan) return <MarkerList markers={markers} plan={!!plan} />;
  return <Plan plan={plan} markers={markers} />;
}

/** The same devices as a plain list: for crowded plans, and when no picture has been uploaded. */
function MarkerList({ markers, plan }: { markers: Marker[]; plan: boolean }) {
  const list = useMemo(() => [...markers].sort((a, b) => a.name.localeCompare(b.name)), [markers]);
  return (
    <div className="tv-page">
      <Heading title="Devices on the floorplan" note={plan ? null : "No floorplan picture yet. Upload one on the dashboard's floorplan."} />
      {list.length === 0 ? <Empty>No devices are placed on the floorplan yet.</Empty> : (
        <PagedGrid id="plan-list" items={list} cols={3} rows={4} keyOf={(m) => m.id} render={(m, i) => (
          <Tile fid={`l:${m.id}`} first={i === 0} off={m.off} className={`tv-row-tile ${m.lit ? "lit" : ""}`} onPress={m.press}>
            <span className="tv-row-art">{m.art}</span><span className="tv-row-text"><strong className={m.name.length > 30 ? "tv-name-xs" : m.name.length > 16 ? "tv-name-s" : ""}>{m.name}</strong><span className={`tv-tone-${m.tone}`}>{m.state}</span></span>
          </Tile>
        )} />
      )}
    </div>
  );
}

/** Share of the page's width the picture takes: 94% of the screen. */
const PLAN_WIDTH = 0.96;

/** The picture may be stretched to fill the screen; markers are drawn over it at the same percentages, so they stay in place and round. */
function Plan({ plan, markers }: { plan: { width: number; height: number; version: number }; markers: Marker[] }) {
  const { open } = useTv();
  const stage = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState({ w: 0, h: 0, unit: 1 });
  const [focus, setFocus] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  useLayoutEffect(() => {
    const el = stage.current!;
    const measure = () => {
      const unit = parseFloat(getComputedStyle(el).fontSize) || 1; // the stage's font size is one design unit × 10
      const fit = fillPlan(plan.width / plan.height, el.clientWidth * PLAN_WIDTH, el.clientHeight);
      setSize((s) => (s.w === fit.w && s.h === fit.h && s.unit === unit / 10 ? s : { ...fit, unit: unit / 10 }));
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [plan.width, plan.height]);
  // Crowded markers are moved apart just enough to be told apart; a thin line leads to the real place.
  const spots = separate(markers.map((m) => ({ x: (m.x / 100) * size.w, y: (m.y / 100) * size.h, w: (m.chip ? 74 : 46) * size.unit, h: 46 * size.unit })), size.w, size.h, 5 * size.unit);
  const first = markers.find((m) => m.lit) ?? markers[0];
  const shown = markers.find((m) => m.id === focus) ?? first;
  return (
    <div className="tv-plan">
      <div className="tv-plan-stage" ref={stage}>
        <div className="tv-plan-box" data-group="plan" data-free="" style={{ width: size.w, height: size.h }}>
          {failed ? <Empty>The floorplan picture can't be loaded.</Empty> : <img src={`/api/compass/floorplan?v=${plan.version}`} alt="" draggable={false} onError={() => setFailed(true)} />}
          <svg className="tv-leads" width={size.w} height={size.h} aria-hidden="true">
            {markers.map((m, i) => {
              const x = (m.x / 100) * size.w, y = (m.y / 100) * size.h, s = spots[i];
              return Math.hypot(s.x - x, s.y - y) > 8 * size.unit ? <g key={m.id}><line x1={x} y1={y} x2={s.x} y2={s.y} /><circle cx={x} cy={y} r={3.5 * size.unit} /></g> : null;
            })}
          </svg>
          {size.w > 0 && markers.map((m, i) => (
            <Press key={m.id} fid={`m:${m.id}`} first={m.id === first?.id} off={m.off} onPress={m.press} onFocus={() => setFocus(m.id)} label={`${m.name}: ${m.state}. ${m.hint}`}
              className={`tv-marker ${m.lit ? "lit" : ""} ${m.chip ? "chip" : ""} tv-tone-${m.tone} ${shown?.id === m.id ? "shown" : ""}`} style={{ left: spots[i].x, top: spots[i].y }}>
              {m.chip ?? m.icon}
            </Press>
          ))}
        </div>
      </div>
      <div className="tv-plan-bar" data-group="plan-bar">
        <div className="tv-tile tv-plan-info" aria-live="polite">
          <svg className="tv-stitch" aria-hidden="true"><rect /></svg>
          {shown ? (
            <>
              <span className="tv-plan-art">{shown.art}</span>
              <strong className={shown.name.length > 18 ? "tv-name-s" : ""}>{shown.name}</strong>
              <b className={`tv-tone-${shown.tone === "normal" || shown.tone === "ok" ? "normal" : shown.tone} ${shown.state.length > 9 ? "small" : ""}`}>{shown.state}</b>
              <em className={shown.hint.length > 18 ? "small" : ""}>{shown.hint}</em>
            </>
          ) : <em>No devices are placed on the floorplan yet. Place them on the dashboard.</em>}
        </div>
        <Press fid="plan:list" className="tv-tile tv-plan-list" stitch onPress={() => open("floorplan", "list")} label="Show the devices as a list"><Small name="list" /><span>List</span></Press>
      </div>
    </div>
  );
}
