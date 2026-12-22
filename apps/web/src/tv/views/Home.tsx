import type { ReactNode } from "react";
import { useCompass } from "../../modules/compass/data";
import { useNetwork, usePower, useSensors, useWeather } from "../../modules/control_center/data";
import { usePropane } from "../../modules/propane/data";
import { useSmart } from "../../modules/smart_devices/data";
import { useSonos } from "../../modules/sonos/data";
import { useTBB } from "../../modules/tbb_power/data";
import { useOn, useTv, useUnits } from "../context";
import { Bars, Battery, Bottles, Bulb, Dish, Shield, Thermometer, Wave, WeatherArt, Wifi, type Hue } from "../icons";
import {
  bottles, climateSummary, guards, insideTemp, internetSummary, lightsSummary, mediaSummary, pct, powerInfo, powerSummary, protectionSummary,
  roomFor, tankList, tankNote, tankRows, weatherSummary, type Summary, type Tone,
} from "../model";
import type { View } from "../routes";
import { Bar, Tile } from "../ui";

const HUE: Record<Tone, Hue> = { normal: "amber", ok: "sage", warn: "amber", bad: "red", muted: "dim" };

/** Everything the Home tiles and the ambient screen read; the queries are shared with the other pages. */
export function useInside() {
  const on = useOn();
  const { prefs, profile } = useTv();
  const units = useUnits();
  const smart = useSmart(on("smart_devices")).data;
  const sensors = useSensors(on("rv_sensors")).data;
  const rooms = (smart?.devices ?? []).filter((d) => d.climate && d.room).map((d) => d.room);
  return insideTemp(smart, sensors?.climate, roomFor(prefs.room, profile, rooms), units);
}

export function usePowerInfo() {
  const on = useOn();
  const power = usePower(on("power")), tbb = useTBB(on("tbb_power")), compass = useCompass(on("compass"));
  const loading = [power, tbb, compass].some((q) => q.isLoading);
  return { info: powerInfo(power.data?.equipment, tbb.data, compass.data), loading, power: power.data, tbb: tbb.data, compass: compass.data };
}

export function useTanks() {
  const on = useOn();
  const compass = useCompass(on("compass")), sensors = useSensors(on("rv_sensors"));
  return { tanks: tankList(compass.data, sensors.data?.tanks), loading: compass.isLoading || sensors.isLoading };
}

export function useGuards() {
  const on = useOn();
  const smart = useSmart(on("smart_devices")), sensors = useSensors(on("rv_sensors"));
  return { list: guards(smart.data, sensors.data?.safety), loaded: !smart.isLoading && !sensors.isLoading };
}

function HomeTile({ view, title, s, art, first, children }: { view: View; title: string; s?: Summary; art?: ReactNode; first?: boolean; children?: ReactNode }) {
  const { open, goTab } = useTv();
  const tab = view === "climate" || view === "lights" || view === "media" ? view : null;
  return (
    <Tile fid={`tile:${view}`} first={first} className={`tv-home-tile tv-home-${view} tv-tone-${s?.tone ?? "normal"}`} onPress={() => (tab ? goTab(tab) : open(view))}
      label={`${title}${s ? `: ${s.main}, ${s.sub}` : ""}`}>
      <span className="tv-home-text">
        <span className="tv-title">{title}</span>
        {children ?? <><strong className={`tv-main ${(s?.main.length ?? 0) > 9 ? "tv-main-long" : ""}`}>{s?.main}</strong><span className={`tv-sub ${(s?.sub.length ?? 0) > 18 ? "long" : ""}`}>{s?.sub}</span></>}
      </span>
      {art && <span className="tv-home-art">{art}</span>}
    </Tile>
  );
}

function TanksTile() {
  const { tanks, loading } = useTanks();
  const rows = tankRows(tanks);
  const { open } = useTv();
  const note = tankNote(rows);
  return (
    <Tile fid="tile:tanks" className="tv-home-tile tv-home-tanks" onPress={() => open("tanks")}
      label={`Tanks: ${rows.map((r) => `${r.label} ${pct(r.value)}`).join(", ") || "none"}. ${note}`}>
      <span className="tv-title">Tanks{note && <small className={rows.some((r) => r.missing) ? "warn" : ""}>{note}</small>}</span>
      {rows.length === 0 ? <span className="tv-sub">{loading ? "Loading…" : "No tanks set up"}</span> : rows.map((r) => (
        <span key={r.type} className={`tv-tank-row tv-tank-${r.type}`}>
          <span>{r.label}</span><strong>{pct(r.value)}{r.missing > 0 && r.value !== null && <sup>*</sup>}</strong>
          <Bar value={r.value} tone={r.severity ?? ""} />
        </span>
      ))}
    </Tile>
  );
}

function PropaneTile() {
  const on = useOn()("propane");
  const { open } = useTv();
  const q = usePropane(on);
  const list = bottles(q.data);
  const hue = (b: (typeof list)[number]): Hue => (b.value === null ? "dim" : b.status === "critical" ? "red" : "amber");
  return (
    <Tile fid="tile:propane" className="tv-home-tile tv-home-propane" onPress={() => open("propane")}
      label={`Propane: ${list.map((b) => `${b.side} ${pct(b.value)}`).join(", ") || "unavailable"}`}>
      <span className="tv-home-text">
        <span className="tv-title">Propane</span>
        {list.length === 0 ? <span className="tv-sub">{q.isLoading ? "Loading…" : "No tanks set up"}</span> : (
          <span className="tv-pair">{list.slice(0, 2).map((b, i) => (
            <span key={b.key} className={`${b.value === null ? "muted" : b.status === "critical" ? "bad" : ""}`}>
              {i > 0 && <i>/</i>}<strong>{pct(b.value)}</strong><small>{b.side}{b.stale ? " · old" : b.value === null ? " · offline" : ""}</small>
            </span>
          ))}</span>
        )}
      </span>
      {list.length > 0 && <span className="tv-home-art"><Bottles hues={list.slice(0, 2).map(hue)} /></span>}
    </Tile>
  );
}

export function HomeView() {
  const on = useOn();
  const units = useUnits();
  const weather = useWeather(on("weather")).data;
  const w = on("weather") ? weatherSummary(weather, units) : { main: "—", sub: "Weather is turned off", tone: "muted" as const };
  const inside = useInside();
  const smartLoading = useSmart(on("smart_devices")).isLoading;
  const { info, loading } = usePowerInfo();
  const p = loading && info.soc === null && info.volts === null ? { main: "—", sub: "Loading…", tone: "muted" as const } : powerSummary(info);
  const g = useGuards();
  const prot = protectionSummary(g.list, g.loaded);
  const compass = useCompass(on("compass"));
  const lights = on("compass") ? lightsSummary(compass.data) : { main: "—", sub: "Lighting is turned off", tone: "muted" as const };
  const net = internetSummary(useNetwork(on("network")).data);
  const sonos = useSonos(on("sonos")).data;
  const media = on("sonos") ? mediaSummary(sonos) : { main: "—", sub: "Sonos is turned off", tone: "muted" as const };
  const netHue: Hue = net.tone === "bad" ? "red" : net.tone === "muted" ? "dim" : "gray";
  return (
    <div className="tv-home" data-group="home">
      <HomeTile view="weather" title="Weather" s={w} art={w.main !== "—" ? <WeatherArt condition={weather?.condition} night={weather?.is_day === false} /> : <WeatherArt condition={null} />} />
      <HomeTile view="climate" title="Climate" s={smartLoading && !inside.known ? { main: "—", sub: "Loading…", tone: "muted" } : climateSummary(inside)} art={<Thermometer hue={inside.known ? "cream" : "dim"} />} />
      <HomeTile view="power" title="Power" s={p} art={<Battery hue={p.tone === "normal" ? "sage" : HUE[p.tone]} />} />
      <TanksTile />
      <PropaneTile />
      <HomeTile view="protection" title="Protection" s={prot} art={<Shield mark={prot.tone === "ok" ? "check" : prot.tone === "muted" ? "unknown" : "alert"} hue={HUE[prot.tone]} />} />
      <HomeTile view="lights" title="Lights" s={lights} first art={<Bulb on={/^\d/.test(lights.main)} missing={lights.tone === "muted"} />} />
      <HomeTile view="internet" title="Internet" s={on("network") ? net : { main: "—", sub: "Network is turned off", tone: "muted" }}
        art={net.kind === "satellite" ? <Dish hue={netHue} /> : net.kind === "wifi" ? <Wifi hue={netHue} /> : <Bars bars={net.kind === "none" || net.kind === "unknown" ? 0 : net.bars} hue={netHue} />} />
      <HomeTile view="media" title="Media" s={media} art={<Wave hue={media.tone === "muted" ? "dim" : "copper"} />} />
    </div>
  );
}
