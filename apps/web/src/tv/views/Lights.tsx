import { useRef, useState } from "react";
import { hsCss, kelvinRgb, lightCss } from "../../modules/compass/ColorControl";
import { presetsFor, SCHEDULE_SHORT } from "../../modules/compass/LightControl";
import { isDimmable, shownState, useCommand, useCompass, useGroupCommand, useScene, type CommandVars } from "../../modules/compass/data";
import type { CompassNow, DeviceNow, LightPreset, Scene } from "../../modules/compass/types";
import { useAct, useOn, useTv } from "../context";
import { Bulb, Moon, Movie, Power, SceneArt, Small, Sunrise } from "../icons";
import { lightList, lightText, roomFor, roomText, rooms, sceneIcon, type Room } from "../model";
import { QUICK_SLOTS } from "../prefs";
import { DialogFrame, Empty, Heading, PagedGrid, Press, Slider, Tile, Toggle } from "../ui";

/** A smaller size for names that would not fit: by their longest word (names wrap) and their length. */
const long = (s: string) => {
  const word = Math.max(...s.split(/\s+/).map((w) => w.length));
  return s.length > 22 || word > 10 ? "tv-name-xs" : s.length > 14 || word > 7 ? "tv-name-s" : "";
};

/** One room: OK switches the whole room, Right then OK opens its lights one by one. */
function RoomTile({ r, first }: { r: Room; first: boolean }) {
  const { open, toast, prefs } = useTv();
  const act = useAct();
  const group = useGroupCommand((m) => { if (m) toast(m, "bad"); });
  const lit = r.on > 0;
  const busy = group.isPending || r.lights.some((d) => d.pending?.status === "sent");
  const target = lit ? "off" : "on";
  const fid = `room:${r.name}`;
  const drill = r.lights.length > 1 || isDimmable(r.lights[0]); // nothing more to see for one on/off light
  const failed = r.lights.find((d) => d.pending?.status === "failed");
  return (
    <div className={`tv-room ${drill ? "drill" : ""}`}>
      <Tile fid={fid} first={first} off={!r.canControl} className={`tv-switch-tile ${lit ? "lit" : ""}`} pressed={lit}
        label={`${r.label}, ${roomText(r)}. ${r.canControl ? `OK turns ${target}.` : r.blocked ?? ""}${drill ? " Right for single lights." : ""}`}
        onPress={() => (r.canControl || !r.lights.some((d) => d.can_control)
          ? act(r.canControl, r.blocked, () => { if (!group.isPending) group.mutate({ action: target, room: r.name }); })
          : open("lights", r.name))}>
        <span className="tv-switch-art"><Bulb on={lit} missing={r.state === "unavailable"} /></span>
        <span className="tv-switch-text"><strong className={long(r.label)}>{r.label}</strong>
          <span className={r.missing || failed ? "warn" : ""}>{group.isPending ? (group.variables?.action === "on" ? "Turning on…" : "Turning off…") : failed ? "Command failed" : roomText(r)}</span></span>
        {!prefs.viewOnly && <span className="tv-switch-end"><Toggle on={lit} busy={busy} /></span>}
      </Tile>
      {drill && <Press fid={`${fid}:more`} sub={fid} className="tv-more" label={`${r.label}: single lights`} onPress={() => open("lights", r.name)}><Small name="right" /></Press>}
    </div>
  );
}

const SCENE_ART = { movie: Movie, moon: Moon, sunrise: Sunrise, power: Power, scene: SceneArt };

export type Quick = { id: string; name: string; scene: Scene | null };
/** The buttons under the rooms: what this TV has chosen, else All off and the first configured scenes. */
export function quickActions(scenes: Scene[], chosen: string[] | null): Quick[] {
  const byKey = new Map(scenes.map((s) => [`scene:${s.key}`, s]));
  const ids = chosen ?? ["all-off", ...scenes.map((s) => `scene:${s.key}`)].slice(0, QUICK_SLOTS);
  return [...new Set(ids)].flatMap((id): Quick[] => {
    if (id === "all-off") return [{ id, name: "All Off", scene: null }];
    const scene = byKey.get(id);
    return scene ? [{ id, name: scene.name, scene }] : [];
  });
}

function QuickRow({ data }: { data: CompassNow }) {
  const { prefs, toast } = useTv();
  const act = useAct();
  const done = (name: string) => (m: string | null) => toast(m ?? name, m ? "bad" : "info");
  const label = useRef("");
  const scene = useScene((m) => done(`${label.current} is on`)(m));
  const group = useGroupCommand((m) => done("All lights off")(m));
  const list = quickActions(data.scenes, prefs.quick);
  const can = lightList(data).some((d) => d.can_control);
  const busy = scene.isPending || group.isPending;
  if (prefs.viewOnly || list.length === 0) return null;
  return (
    <div className="tv-quick" data-group="quick" style={{ gridTemplateColumns: `repeat(${Math.max(2, list.length)}, minmax(0, 1fr))` }}>
      {list.map((q) => {
        const Art = SCENE_ART[q.scene ? sceneIcon(q.scene.name, q.scene.icon) : "power"];
        const running = q.scene ? scene.isPending && scene.variables === q.scene.key : group.isPending;
        return (
          <Tile key={q.id} fid={`quick:${q.id}`} off={!can} className={`tv-quick-tile ${running ? "busy" : ""}`} label={q.scene ? `Scene ${q.name}` : "All lights off"}
            onPress={() => act(can, "None of the lights can be switched right now.", () => {
              if (busy) return;
              label.current = q.name;
              if (q.scene) scene.mutate(q.scene.key); else group.mutate({ action: "off" });
            })}>
            <Art /><strong className={q.name.length > 13 ? "tv-name-s" : ""}>{q.name}</strong>
          </Tile>
        );
      })}
    </div>
  );
}

export function LightsView() {
  const on = useOn()("compass");
  const q = useCompass(on);
  const { param, prefs, profile } = useTv();
  if (!on) return <Empty>Lighting is turned off in RVCC.</Empty>;
  if (!q.data) return <Empty>{q.isError ? "Lights can't be read right now." : "Loading…"}</Empty>;
  const all = rooms(q.data);
  if (param !== null) return <RoomView room={all.find((r) => r.name === param)} name={param} />;
  // The room this TV is in comes first.
  const own = roomFor(prefs.room, profile, all.map((r) => r.name));
  const sorted = own ? [...all].sort((a, b) => Number(b.name === own) - Number(a.name === own)) : all;
  if (!sorted.length) return <Empty>No lights are set up yet. An admin can add them in RVCC under Settings › Lighting.</Empty>;
  return (
    <div className="tv-lights">
      <PagedGrid id="rooms" items={sorted} cols={3} rows={2} keyOf={(r) => r.name} render={(r, i) => <RoomTile r={r} first={i === 0} />} />
      <QuickRow data={q.data} />
    </div>
  );
}

function RoomView({ room, name }: { room: Room | undefined; name: string }) {
  if (!room) return <Empty>There are no lights in “{name}” any more.</Empty>;
  return (
    <div className="tv-page">
      <Heading title={room.label} note={roomText(room)} />
      <PagedGrid id={`room-${room.name}`} items={room.lights} cols={3} rows={2} keyOf={(d) => d.key} render={(d, i) => <LightTile d={d} first={i === 0} />} />
    </div>
  );
}

/** One light. OK switches a simple light and opens brightness and color for the others. */
export function LightTile({ d, first = false }: { d: DeviceNow; first?: boolean }) {
  const press = useLightPress();
  const { on } = shownState(d);
  const { prefs } = useTv();
  return (
    <Tile fid={`light:${d.key}`} first={first} off={!d.can_control && !d.available} className={`tv-switch-tile ${on ? "lit" : ""}`} pressed={!!on} label={`${d.name}, ${lightText(d)}`} onPress={() => press(d)}>
      <span className="tv-switch-art"><Bulb on={!!on} missing={!d.available} color={lightCss(d)} /></span>
      <span className="tv-switch-text"><strong className={long(d.name)}>{d.name}</strong><span className={!d.available || (d.pending && d.pending.status !== "sent") ? "warn" : ""}>{lightText(d)}</span></span>
      {!prefs.viewOnly && <span className="tv-switch-end">{isDimmable(d) ? <Small name="right" /> : <Toggle on={!!on} busy={d.pending?.status === "sent"} />}</span>}
    </Tile>
  );
}

export function useLightPress() {
  const { openDialog, toast } = useTv();
  const act = useAct();
  const cmd = useCommand((m) => toast(m, "bad"));
  return (d: DeviceNow) => {
    if (isDimmable(d) && d.available) return openDialog({ type: "light", key: d.key });
    act(d.can_control, d.control_blocked?.message ?? (d.available ? null : `${d.name} is unavailable.`), () => {
      if (d.pending?.status === "sent") return;
      cmd.mutate({ key: d.key, action: shownState(d).on ? "off" : "on" });
    });
  };
}

const rgb = (k: number) => `rgb(${kelvinRgb(k).join(",")})`;
const HUES = "linear-gradient(90deg,#f00,#ff0 16.7%,#0f0 33.3%,#0ff 50%,#00f 66.7%,#f0f 83.3%,#f00)";

export function LightDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const { toast, blocked, prefs } = useTv();
  const act = useAct();
  const data = useCompass().data;
  const cmd = useCommand((m) => toast(m, "bad"));
  const [picked, setPicked] = useState<string | null>(null);
  const d = data?.devices.find((x) => x.key === id);
  if (!d) return <DialogFrame title="Light" onClose={onClose}><Empty>{data ? "This light is no longer set up." : "Loading…"}</Empty></DialogFrame>;
  const { on, brightness } = shownState(d);
  const c = d.color;
  const off = !d.can_control || !!blocked;
  const why = d.control_blocked?.message;
  const send = (v: Omit<CommandVars, "key">) => act(d.can_control, why, () => cmd.mutate({ key: d.key, ...v }));
  const explain = () => act(d.can_control, why, () => undefined);
  const lo = c?.min_kelvin ?? 2000, hi = c?.max_kelvin ?? 6500;
  const fits = (p: LightPreset) => !!c && (p.kelvin != null ? c.supports_color_temp && p.kelvin >= lo && p.kelvin <= hi : c.supports_color && !!p.hs);
  const presets = (data?.light_presets ?? []).filter(fits).sort((a, b) => Number(b.favorite) - Number(a.favorite));
  const white = c?.mode === "color_temp";
  const step = 100;
  const limit = d.max_brightness_pct ?? 100;
  return (
    <DialogFrame title={d.name} note={[d.room, lightText(d), d.schedule && SCHEDULE_SHORT[d.schedule.mode]].filter(Boolean).join(" · ")} onClose={onClose} className="tv-light-dialog">
      <div className="tv-light-top" data-group="light-top">
        <span className="tv-light-art"><Bulb on={!!on} missing={!d.available} color={lightCss(d)} /></span>
        {!prefs.viewOnly && <Tile fid="light-power" first off={off} className="tv-choice-tile" pressed={!!on} onPress={() => send({ action: on ? "off" : "on" })}>
          <strong>{on ? "On" : "Off"}</strong><Toggle on={!!on} busy={d.pending?.status === "sent"} />
        </Tile>}
        {d.kind !== "color_light" && !prefs.viewOnly && (limit < 100 ? presetsFor(limit).slice(-4) : [25, 50, 75, 100]).map((p) => (
          <Tile key={p} fid={`light-p${p}`} off={off} className="tv-chip" pressed={!!on && brightness === p} onPress={() => send({ action: "on", brightness_pct: p })}><strong>{p}%</strong></Tile>
        ))}
      </div>
      {prefs.viewOnly && <Press fid="light-close" first className="tv-text-button" onPress={onClose}>Close</Press>}
      {isDimmable(d) && !prefs.viewOnly && <Slider fid="light-brightness" label="Brightness" min={0} max={limit} step={limit < 100 ? 5 : 10} value={on ? (brightness === null ? null : Math.min(limit, brightness)) : d.last_brightness_pct ?? null} off={off} onOff={explain}
        text={(v) => `${Math.max(1, Math.round(v))}%`} onCommit={(v) => send({ action: "on", brightness_pct: Math.max(1, Math.round(v)) })} />}
      {c?.supports_color_temp && !prefs.viewOnly && <Slider fid="light-white" label="White" min={lo} max={hi} step={step} value={on && white ? c.color_temp_kelvin : null} off={off} onOff={explain}
        track={`linear-gradient(90deg, ${rgb(lo)}, ${rgb((lo + hi) / 2)}, ${rgb(hi)})`} text={(v) => `${Math.round(v)} K`} onCommit={(v) => send({ action: "on", color_temp_kelvin: Math.round(v) })} />}
      {c?.supports_color && !prefs.viewOnly && <Slider fid="light-color" label="Color" min={0} max={360} step={15} wrap value={on && !white && c.hs_color ? c.hs_color[0] : null} off={off} onOff={explain}
        track={HUES} text={(v) => `${Math.round(v)}°`} onCommit={(v) => send({ action: "on", hs_color: [Math.round(v) % 360, 100] })} />}
      {presets.length > 0 && !prefs.viewOnly && (
        <PagedGrid id={`presets-${d.key}`} items={presets} cols={6} rows={2} keyOf={(p) => p.key} className="tv-presets" render={(p) => (
          <Tile fid={`preset:${p.key}`} off={off} className="tv-chip" pressed={picked === p.key} onPress={() => {
            setPicked(p.key);
            send({ action: "on", ...(p.kelvin != null ? { color_temp_kelvin: p.kelvin } : { hs_color: p.hs! }), ...(p.brightness_pct ? { brightness_pct: p.brightness_pct } : {}) });
          }}><i className="tv-swatch" style={{ background: p.kelvin != null ? rgb(p.kelvin) : hsCss(p.hs!) }} /><span>{p.name}</span></Tile>
        )} />
      )}
      {(!d.can_control || blocked) && <p className="tv-why">{blocked ?? why ?? "This light can't be controlled right now."}</p>}
    </DialogFrame>
  );
}
