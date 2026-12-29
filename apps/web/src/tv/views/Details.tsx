/** The detail pages behind the Home tiles and Utilities. All readings come from the dashboard's own queries. */
import type { CSSProperties, ReactNode } from "react";
import { useAlerts, useNetwork, useSensors, useStarlink, useWeather } from "../../modules/control_center/data";
import { ago, compass as windFrom, dateShort, deg, speed, temp, wallClock, watts } from "../../modules/control_center/format";
import type { EquipmentWithReading, Wan } from "../../modules/control_center/types";
import { levelLabel, runtime, shownState, useCommand, useCompass } from "../../modules/compass/data";
import type { DeviceNow } from "../../modules/compass/types";
import { gbText, bytes, PROVIDERS, useOverview } from "../../modules/network/tracking";
import { failureText, isPending, stateLabel, useOutletCommand, useOutlets } from "../../modules/outlets/data";
import type { OutletNow } from "../../modules/outlets/types";
import { lb, SPARE_LABEL, usePropane } from "../../modules/propane/data";
import { useSmart } from "../../modules/smart_devices/data";
import { DEVICE_LABEL, fmtMeasure } from "../../modules/tbb_power/data";
import { BASIS, estimatedNote, fillLeft, flowText, fmt, lasted, STATUS, useWater, useWaterHistory, when } from "../../modules/water/data";
import { useAct, useOn, useTick, useTv, useUnits } from "../context";
import { Bars, Battery, Bottles, Dish, Door, Drop, Outlet, Shield, Small, Thermometer, WeatherArt, Wifi, type Hue } from "../icons";
import {
  bottles, climateSummary, GUARD_TEXT, internetSummary, pct, plural, powerSummary, protectionSummary, roomFor, tankNote, tankRows, TANK_LABEL, wanKind,
  type Guard, type Tone,
} from "../model";
import type { View } from "../routes";
import { Bar, Empty, Fact, Heading, PagedGrid, Panel, Reading, Tile, Toggle } from "../ui";
import { useGuards, useInside, usePowerInfo, useTanks } from "./Home";

const ofModule = (name: string) => `${name} is turned off in RVCC.`;
const waiting = (error: boolean) => (error ? "This can't be read right now." : "Loading…");

// ---- weather -----------------------------------------------------------------------------------
export function WeatherView() {
  const on = useOn()("weather");
  const units = useUnits();
  const q = useWeather(on);
  const w = q.data;
  if (!on) return <Empty>{ofModule("Weather")}</Empty>;
  if (!w) return <Empty>{waiting(q.isError)}</Empty>;
  if (w.temperature_c === undefined) return <Empty>Weather is unavailable. It needs the RV's position and an internet connection.</Empty>;
  const days = (w.forecast ?? []).slice(0, 5);
  const alerts = w.alerts ?? [];
  return (
    <div className="tv-page">
      <Heading title="Weather" note={[w.place, w.status === "stale" ? `last update ${ago(w.observed_at)}` : null].filter(Boolean).join(" · ")} />
      <div className="tv-weather-top" data-group="weather-now">
        <Reading fid="weather:now" first className="tv-weather-now">
          <WeatherArt condition={w.condition} night={w.is_day === false} />
          <span><strong className="tv-main">{temp(w.temperature_c, units)}</strong><span className="tv-sub">{w.condition}</span></span>
          <div className="tv-facts">
            <Fact label="Feels like" value={temp(w.feels_like_c, units)} />
            <Fact label="Today" value={w.today ? `${deg(w.today.high_c, units)} / ${deg(w.today.low_c, units)}` : "—"} />
            <Fact label="Humidity" value={pct(w.humidity_pct)} />
            <Fact label="Rain" value={w.today ? pct(w.today.precip_pct) : "—"} />
            <Fact label="Wind" value={`${speed(w.wind_kph, units)} ${windFrom(w.wind_direction)}`} />
            <Fact label="Gusts" value={speed(w.gust_kph, units)} />
            <Fact label="Sunrise" value={wallClock(w.sunrise)} />
            <Fact label="Sunset" value={wallClock(w.sunset)} />
          </div>
        </Reading>
      </div>
      {(alerts.length > 0 || w.alerts_ok === false) && (
        <PagedGrid id="weather-alerts" className="tv-weather-alerts" items={alerts.length ? alerts : [{ id: "none", event: "Weather warnings can't be checked right now", severity: "", headline: "" }]} cols={1} rows={1} keyOf={(a) => a.id}
          render={(a) => <Reading fid={`wa:${a.id}`} className="tv-line-tile"><Small name="warn" /><strong>{a.event}</strong><span>{a.headline}</span></Reading>} />
      )}
      {days.length > 0 && (
        <div className="tv-days" data-group="days" style={{ gridTemplateColumns: `repeat(${days.length}, minmax(0, 1fr))` }}>
          {days.map((d) => (
            <Reading key={d.date} fid={`day:${d.date}`} className="tv-day">
              <span className="tv-title">{dateShort(d.date).split(",")[0]}</span>
              <WeatherArt condition={d.condition} />
              <strong>{deg(d.high_c, units)} <small>{deg(d.low_c, units)}</small></strong>
              <span className="tv-note">{d.condition ?? "—"}{d.precip_pct ? ` · ${d.precip_pct}%` : ""}</span>
            </Reading>
          ))}
        </div>
      )}
    </div>
  );
}

// ---- climate -----------------------------------------------------------------------------------
type ClimateItem = { key: string; name: string; room: string; temp: string; hum: string | null; note: string; tone: Tone; device: string | null };
const COMFORT: Record<string, string> = { comfortable: "Comfortable", cold: "Cool", warm: "Warm", dry: "Dry air", humid: "Humid" };

export function ClimateView() {
  const on = useOn();
  const units = useUnits();
  const { openDialog, prefs, profile } = useTv();
  const smart = useSmart(on("smart_devices")), sensors = useSensors(on("rv_sensors"));
  const inside = useInside();
  const items: ClimateItem[] = [];
  for (const d of smart.data?.devices ?? []) {
    const c = d.climate;
    if (!c || d.enabled === false) continue;
    const old = c.temperature === null;
    const t = c.temperature ?? c.last_known_temperature, h = c.humidity ?? c.last_known_humidity;
    items.push({
      key: d.key, name: d.name, room: d.room, temp: t === null ? "—" : `${t.toFixed(1)}${c.unit}`, hum: h === null ? null : `${Math.round(h)}% humidity`, device: d.key,
      note: old ? (t === null ? "Unavailable" : `Offline · last known ${ago(c.last_known_temperature_at)}`) : c.comfort ? COMFORT[c.comfort] : "", tone: old ? "warn" : "normal",
    });
  }
  for (const e of sensors.data?.climate ?? []) {
    if (e.kind !== "temperature") continue;
    const ok = e.reading.status !== "offline" && e.reading.status !== "unconfigured" && typeof e.reading.value === "number";
    items.push({ key: `eq:${e.id}`, name: e.name, room: String(e.config.place ?? ""), temp: ok ? temp(e.reading.value as number, units, 1) : "—", hum: null, device: null,
      note: !ok ? "Unavailable" : e.reading.status === "stale" ? `Last reading ${ago(e.reading.observed_at)}` : "", tone: ok && e.reading.status !== "stale" ? "normal" : "warn" });
  }
  const own = roomFor(prefs.room, profile, items.map((i) => i.room).filter(Boolean));
  if (own) items.sort((a, b) => Number(b.room === own) - Number(a.room === own));
  const s = climateSummary(inside);
  return (
    <div className="tv-page">
      <Heading title="Climate" note={inside.known ? `${s.main} ${s.sub}` : null} />
      {items.length === 0 ? <Empty>{smart.isLoading || sensors.isLoading ? "Loading…" : "No temperature sensors are set up."}</Empty> : (
        <PagedGrid id="climate" items={items} cols={3} rows={2} keyOf={(i) => i.key} render={(i, n) => {
          const body = (
            <>
              <span className="tv-home-text"><span className="tv-title">{i.room || i.name}</span><strong className="tv-main">{i.temp}</strong>
                <span className="tv-sub">{i.hum ?? (i.room && i.room !== i.name ? i.name : "")}</span><span className={`tv-note ${i.tone === "warn" ? "warn" : ""}`}>{i.note}</span></span>
              <span className="tv-home-art"><Thermometer hue={i.tone === "warn" ? "dim" : "cream"} /></span>
            </>
          );
          return i.device
            ? <Tile fid={`climate:${i.key}`} first={n === 0} className="tv-home-tile" onPress={() => openDialog({ type: "sensor", key: i.device! })}>{body}</Tile>
            : <Reading fid={`climate:${i.key}`} first={n === 0} className="tv-home-tile">{body}</Reading>;
        }} />
      )}
    </div>
  );
}

// ---- power -------------------------------------------------------------------------------------
const FLOW = { solar: "Solar", load: "In use", shore: "Shore", generator: "Generator", inverter: "Inverter", charger: "Charger", dc_load: "12 V loads", other: "Other" };
const reading = (e: EquipmentWithReading) =>
  e.reading.status === "offline" || e.reading.status === "unconfigured" || typeof e.reading.value !== "number" ? "—"
    : `${e.kind === "power" ? watts(e.reading.value) : e.kind === "battery" ? pct(e.reading.value) : `${e.reading.value} ${e.reading.unit ?? ""}`}${e.reading.status === "stale" ? " (old)" : ""}`;

export function PowerView() {
  const { info, loading, power, tbb, compass } = usePowerInfo();
  const s = powerSummary(info);
  const on = useOn();
  if (loading && info.soc === null && info.volts === null) return <Empty>Loading…</Empty>;
  const inverter = (tbb?.devices ?? []).find((d) => d.kind === "inverter");
  const electrical = (compass?.devices ?? []).filter((d) => d.submodule === "electrical" && d.enabled && d.installed !== "not_installed");
  type Block = { key: string; title: string; note: string; tone: Tone; facts: [string, string][] };
  const blocks: Block[] = (tbb?.devices ?? []).map((d) => ({
    key: d.key, title: d.name, note: DEVICE_LABEL[d.status], tone: d.status === "online" ? "ok" : "warn",
    // Old numbers are not shown as if they were current.
    facts: d.measures.filter((m) => m.role === "live" && m.entity_id).slice(0, 8).map((m) => [m.label, m.status === "ok" && d.status !== "offline" && d.status !== "disconnected" ? fmtMeasure(m) : "—"]),
  }));
  const eq = (power?.equipment ?? []).filter((e) => e.enabled);
  if (eq.length) blocks.push({ key: "equipment", title: "Equipment", note: "", tone: "normal", facts: eq.slice(0, 8).map((e) => [e.kind === "power" ? `${e.name} · ${FLOW[e.config.role ?? "other"]}` : e.name, reading(e)]) });
  if (electrical.length) blocks.push({ key: "compass", title: "Compass Connect", note: "", tone: "normal", facts: electrical.slice(0, 8).map((d) => [d.name, d.available && d.value != null ? `${d.value} ${d.unit ?? ""}` : "—"]) });
  const cells: { fid: string; title: string; main: string; sub: string; tone: Tone }[] = [
    { fid: "battery", title: "Battery", main: s.main, sub: info.soc !== null ? (info.volts !== null ? `${info.volts.toFixed(1)} V` : "State of charge") : info.volts !== null ? `Measured by ${info.voltsFrom}` : "Unavailable", tone: s.tone },
    { fid: "shore", title: "Shore", main: info.shore === "on" ? "Connected" : info.shore === "off" ? "None" : "Unknown", sub: info.shore === "unknown" ? "No reading of the incoming power" : "Incoming AC", tone: info.shore === "on" ? "ok" : info.shore === "off" ? "normal" : "muted" },
    { fid: "inverter", title: "Inverter", main: !on("tbb_power") || !inverter ? "—" : inverter.status === "online" ? "Online" : DEVICE_LABEL[inverter.status], sub: !inverter ? "Not set up" : info.loadW !== null ? `${watts(info.loadW)} in use` : inverter.last_update ? `Update ${ago(inverter.last_update)}` : "", tone: !inverter ? "muted" : inverter.status === "online" ? "ok" : "warn" },
    { fid: "solar", title: "Solar", main: watts(info.solarW), sub: info.solarW === null ? "Unavailable" : "Charging power", tone: info.solarW === null ? "muted" : info.solarW > 5 ? "ok" : "normal" },
  ];
  return (
    <div className="tv-page">
      <Heading title="Power" />
      <div className="tv-power-top" data-group="power-now">
        {cells.map((c, i) => (
          <Reading key={c.fid} fid={`power:${c.fid}`} first={i === 0} className={`tv-stat tv-tone-${c.tone}`}><span className="tv-title">{c.title}</span><strong className={c.main.length > 8 ? "small" : ""}>{c.main}</strong><span className="tv-note">{c.sub}</span></Reading>
        ))}
      </div>
      {blocks.length > 0 ? (
        <PagedGrid id="power-devices" items={blocks} cols={Math.min(2, blocks.length)} rows={1} keyOf={(b) => b.key} render={(b) => (
          <Reading fid={`power:${b.key}`} className="tv-block"><Heading title={b.title} note={<span className={`tv-tone-${b.tone}`}>{b.note}</span>} /><div className="tv-facts">{b.facts.map(([l, v]) => <Fact key={l} label={l} value={v} />)}</div></Reading>
        )} />
      ) : <Empty>No power equipment is set up.</Empty>}
    </div>
  );
}

// ---- tanks -------------------------------------------------------------------------------------
export function TanksView() {
  const { tanks, loading } = useTanks();
  const compass = useCompass(useOn()("compass")).data;
  const rows = tankRows(tanks);
  const missing = rows.some((r) => r.missing);
  if (!tanks.length) return <Empty>{loading ? "Loading…" : "No tanks are set up."}</Empty>;
  return (
    <div className="tv-page">
      <Heading title="Tanks" note={missing ? tankNote(rows) : plural(tanks.length, "tank")} />
      <PagedGrid id="tanks" items={tanks} cols={3} rows={2} keyOf={(t) => t.key} render={(t, i) => {
        const d = compass?.devices.find((x) => x.key === t.key);
        const level = d && t.value !== null ? levelLabel(d) : null;
        return (
          <Reading fid={`tank:${t.key}`} first={i === 0} className={`tv-tank tv-tank-${t.type} ${t.severity ?? ""}`}>
            <span className="tv-title">{t.name}<small>{TANK_LABEL[t.type]}</small></span>
            <strong className="tv-main">{pct(t.value)}</strong>
            <Bar value={t.value} tone={t.severity ?? ""} />
            <span className={`tv-note ${t.value === null || t.severity ? "warn" : ""}`}>{t.value === null ? "No reading" : [level, t.note === level ? null : t.note, d?.valve_open ? "left open" : null, t.stale ? "old reading" : null].filter(Boolean).join(" · ")}</span>
          </Reading>
        );
      }} />
    </div>
  );
}

// ---- water usage -------------------------------------------------------------------------------
export function WaterView() {
  const on = useOn()("water");
  const q = useWater(on), h = useWaterHistory("day", 14, on).data;
  const now = useTick(q.data?.current ? 1_000 : 30_000);
  const w = q.data;
  if (!on) return <Empty>{ofModule("The water meter")}</Empty>;
  if (!w) return <Empty>{waiting(q.isError)}</Empty>;
  const t = w.totals, c = w.current, last = w.last_session, s = STATUS[w.status], f = fmt(w.display);
  const top: { fid: string; title: string; main: string; note: string; tone: Tone }[] = [
    { fid: "now", title: "Now", main: w.flow_gpm === null ? "—" : f.flow(w.flow_gpm), note: flowText(w), tone: w.flow_gpm === null ? "muted" : w.running ? "ok" : "normal" },
    w.fill ? { fid: "session", title: "Freshwater fill", main: f.vol(w.fill.gallons), note: w.fill.target_reached ? "Target reached. Close the water." : `${w.fill.tank_pct === null ? "" : `Sensor ${pct(w.fill.tank_pct)} · `}${fillLeft(w.fill, f)} to go`, tone: w.fill.target_reached || w.fill.may_be_full ? "warn" : "normal" }
      : c ? { fid: "session", title: "This session", main: `${BASIS[c.basis].mark}${f.vol(c.gallons)}`, note: `Running for ${lasted((now - Date.parse(c.started_at)) / 1000)}`, tone: "normal" }
      : { fid: "session", title: "Last session", main: f.vol(last?.gallons), note: last ? `${lasted(last.duration_seconds)}, ${ago(last.ended_at)}` : "None yet", tone: last ? "normal" : "muted" },
    { fid: "today", title: "Today", main: f.vol(t?.today.gallons), note: estimatedNote(f, t?.today.estimated) ?? `Yesterday ${f.vol(t?.yesterday.gallons)}`, tone: "normal" },
    { fid: "stay", title: "This stay", main: f.vol(w.stay?.gallons), note: w.stay?.name ?? "No current stay", tone: w.stay ? "normal" : "muted" },
  ];
  const points = h?.points ?? [];
  const max = Math.max(1, ...points.map((p) => (p.gallons ?? 0) + p.late_gallons + p.estimated_gallons));
  return (
    <div className="tv-page">
      <Heading title="Water usage" note={<span className={s.tone === "ok" ? "" : "tv-tone-warn"}>{s.label}{w.last_update ? ` · update ${ago(w.last_update)}` : ""}{w.battery_pct !== null ? ` · battery ${pct(w.battery_pct)}` : ""}</span>} />
      <div className="tv-power-top" data-group="water-now">
        {top.map((x, i) => (
          <Reading key={x.fid} fid={`water:${x.fid}`} first={i === 0} className={`tv-stat tv-tone-${x.tone} ${x.fid === "now" && w.running ? "tv-water-on" : ""}`}>
            <span className="tv-title">{x.title}</span><strong className={x.main.length > 8 ? "small" : ""}>{x.main}</strong><span className="tv-note">{x.note}</span>
          </Reading>
        ))}
      </div>
      <div className="tv-water-low" data-group="water-more">
        <Reading fid="water:days" className="tv-water-days">
          <span className="tv-title">Last 14 days<small>{f.volName.toLowerCase()}</small></span>
          <span className="tv-water-bars" role="img" aria-label={points.map((p) => `${dateShort(p.at)} ${f.vol(p.gallons)}`).join(", ")}>
            {points.map((p) => {
              const v = p.gallons === null && !p.estimated_gallons ? null : (p.gallons ?? 0) + p.late_gallons + p.estimated_gallons;
              return <span key={p.at}><small>{v === null ? "—" : Math.round(v * f.k)}</small><i className={v === null ? "none" : ""} style={{ "--h": v === null ? 0 : v / max } as CSSProperties} /><em>{dateShort(p.at).split(" ").pop()}</em></span>;
            })}
          </span>
        </Reading>
        <Reading fid="water:totals" className="tv-water-totals">
          <div className="tv-facts one">
            <Fact label="7-day average" value={f.vol(t?.avg_7d.gallons)} />
            <Fact label="30-day average" value={f.vol(t?.avg_30d.gallons)} />
            <Fact label="This month" value={f.total(t?.month)} />
            <Fact label="This year" value={f.total(t?.year)} />
            <Fact label={w.tracking_since ? `Since ${when(w.tracking_since, w.timezone).split(",")[0]}` : "All time"} value={f.total(t?.lifetime)} />
          </div>
        </Reading>
      </div>
    </div>
  );
}

// ---- propane -----------------------------------------------------------------------------------
const LP_NOTE = { normal: "Normal", warning: "Low", critical: "Critical", offline: "Offline" };
export function PropaneView() {
  const on = useOn()("propane");
  const units = useUnits();
  const q = usePropane(on);
  if (!on) return <Empty>{ofModule("Propane")}</Empty>;
  if (!q.data) return <Empty>{waiting(q.isError)}</Empty>;
  const list = bottles(q.data);
  if (!list.length) return <Empty>No propane tanks are set up.</Empty>;
  const c = q.data.combined, est = q.data.estimate;
  return (
    <div className="tv-page">
      <Heading title="Propane" note={c.remaining_lb !== null ? `${lb(c.remaining_lb)} left of ${lb(c.capacity_lb, 0)}${c.complete ? "" : " · incomplete"}` : "Incomplete reading"} />
      <PagedGrid id="propane" items={list} cols={2} rows={1} keyOf={(b) => b.key} render={(b, i) => (
        <Reading fid={`lp:${b.key}`} first={i === 0} className="tv-bottle">
          <Bottles hues={[b.value === null ? "dim" : b.status === "critical" ? "red" : "amber"]} />
          <div>
            <span className="tv-title">{b.side}{b.side !== b.tank.name && <small>{b.tank.name}</small>}</span>
            <strong className="tv-main">{pct(b.value)}</strong>
            <Bar value={b.value} tone={b.status === "critical" ? "critical" : b.status === "warning" ? "warning" : "amber"} />
            <div className="tv-facts one">
              <Fact label="Left" value={b.value === null ? "—" : lb(b.tank.remaining_lb)} />
              <Fact label="Level" value={b.value === null ? "Unavailable" : LP_NOTE[b.tank.level_status]} tone={b.value === null ? "muted" : b.tank.level_status === "normal" ? "ok" : "warn"} />
              <Fact label="Temperature" value={b.value === null ? "—" : temp(b.tank.temp_c, units)} />
              <Fact label="Sensor battery" value={b.value === null ? "—" : pct(b.tank.battery_pct)} />
              <Fact label="Last report" value={ago(b.tank.reported_at)} tone={b.stale || b.value === null ? "warn" : "normal"} />
            </div>
          </div>
        </Reading>
      )} />
      <Panel className="tv-line-tile"><strong>Forecast</strong><span>{q.data.spares.map((s) => `${s.name}: ${SPARE_LABEL(s.state).toLowerCase()} · `)}{est.forecast_ok && est.days_remaining !== null ? `About ${Math.round(est.days_remaining)} days left at ${lb(est.avg_lb_per_day)} a day` : est.reason ?? "Not enough history yet"}</span></Panel>
    </div>
  );
}

// ---- protection --------------------------------------------------------------------------------
const GUARD_TONE: Record<Guard["state"], Tone> = { wet: "bad", unavailable: "muted", open: "warn", closed: "ok", dry: "ok" };
export const TONE_HUE: Record<Tone, Hue> = { normal: "cream", ok: "sage", warn: "amber", bad: "red", muted: "dim" };

export function ProtectionView() {
  const { openDialog } = useTv();
  const g = useGuards();
  const s = protectionSummary(g.list, g.loaded);
  if (!g.list.length) return <Empty>{g.loaded ? "No leak or door sensors are set up." : "Loading…"}</Empty>;
  return (
    <div className="tv-page">
      <Heading title="Protection" note={<span className={`tv-tone-${s.tone}`}>{s.main} · {s.sub}</span>} />
      <PagedGrid id="protection" items={g.list} cols={3} rows={3} keyOf={(x) => x.id} render={(x, i) => {
        const tone = GUARD_TONE[x.state];
        const body = (
          <>
            <span className="tv-row-art">{x.kind === "leak" ? <Drop hue={TONE_HUE[tone]} /> : <Door open={x.state === "open"} hue={TONE_HUE[tone]} />}</span>
            <span className="tv-row-text"><strong className={x.name.length > 18 ? "tv-name-s" : ""}>{x.name}</strong><span className={`tv-tone-${tone}`}>{GUARD_TEXT[x.state]}{x.since && (x.state === "open" || x.state === "wet") ? ` · ${ago(x.since)}` : ""}</span></span>
          </>
        );
        return x.device ? <Tile fid={`guard:${x.id}`} first={i === 0} className={`tv-row-tile ${x.state === "wet" ? "alarm" : ""}`} onPress={() => openDialog({ type: "sensor", key: x.id })}>{body}</Tile>
          : <Reading fid={`guard:${x.id}`} first={i === 0} className={`tv-row-tile ${x.state === "wet" ? "alarm" : ""}`}>{body}</Reading>;
      }} />
    </div>
  );
}

// ---- internet ----------------------------------------------------------------------------------
const WAN_STATE = { up: "Online", down: "Not connected", no_internet: "No internet", unknown: "Unknown" };
const WAN_TONE: Record<Wan["state"], Tone> = { up: "ok", down: "muted", no_internet: "bad", unknown: "muted" };

const rate = (v: number | null) => (v === null ? "—" : v >= 10 ? String(Math.round(v)) : v.toFixed(1));

function WanArt({ w, bars, tone }: { w: Pick<Wan, "name" | "interface" | "carrier" | "technology">; bars: number | null; tone: Tone }) {
  const kind = wanKind(w), hue: Hue = tone === "ok" || tone === "normal" ? "gray" : TONE_HUE[tone];
  return kind === "satellite" ? <Dish hue={hue} /> : kind === "cellular" ? <Bars bars={bars} hue={hue} /> : <Wifi hue={hue} />;
}

export function InternetView() {
  const on = useOn();
  const q = useNetwork(on("network"));
  const star = useStarlink(on("starlink")).data;
  if (!on("network")) return <Empty>{ofModule("Network")}</Empty>;
  if (!q.data) return <Empty>{waiting(q.isError)}</Empty>;
  const n = q.data, s = internetSummary(n), wans = [...(n.wans ?? [])].sort((a, b) => a.priority - b.priority);
  return (
    <div className="tv-page">
      <Heading title="Internet" note={<span className={`tv-tone-${s.tone}`}>{s.main} · {s.sub}</span>} />
      {wans.length ? <PagedGrid id="wans" items={wans} cols={Math.min(3, Math.max(2, wans.length))} rows={1} keyOf={(w) => w.interface ?? w.name} render={(w, i) => {
        const used = w.name === n.active_wan;
        const starlink = wanKind(w) === "satellite" && (star?.status === "live" || star?.status === "demo") ? star : null;
        return (
          <Reading fid={`wan:${w.interface ?? w.name}`} first={i === 0} className={`tv-wan ${used ? "used" : ""}`}>
            <header><span className="tv-row-art"><WanArt w={w} bars={used ? n.cellular?.bars ?? null : 0} tone={WAN_TONE[w.state]} /></span>
              <span className="tv-row-text"><strong className={w.name.length > 14 ? "tv-name-s" : ""}>{w.name}</strong><span className={`tv-tone-${WAN_TONE[w.state]}`}>{WAN_STATE[w.state]}{used ? " · In use" : ""}</span></span></header>
            <div className="tv-facts one">
              {w.carrier && <Fact label="Carrier" value={[w.carrier, w.technology].filter(Boolean).join(" ")} />}
              <Fact label="Speed now" value={w.down_mbps === null && w.up_mbps === null ? "—" : `↓ ${rate(w.down_mbps)}  ↑ ${rate(w.up_mbps)} Mbps`} />
              <Fact label="Latency" value={w.latency_ms === null ? "—" : `${Math.round(w.latency_ms)} ms`} />
              {w.loss_pct !== null && <Fact label="Loss" value={`${Math.round(w.loss_pct)}%`} tone={w.loss_pct > 5 ? "warn" : "normal"} />}
              {w.signal_dbm !== null && <Fact label="Signal" value={`${Math.round(w.signal_dbm)} dBm`} />}
              {starlink?.obstructed_pct != null && <Fact label="Obstructed" value={`${starlink.obstructed_pct.toFixed(1)}%`} tone={starlink.currently_obstructed ? "warn" : "normal"} />}
            </div>
          </Reading>
        );
      }} /> : <Empty>The router's connections can't be read right now.</Empty>}
      <Usage />
    </div>
  );
}

/** Data use from RVCC's own accounting (Network › Usage). */
function Usage() {
  const q = useOverview();
  const o = q.data;
  if (!o?.has_data) return <Panel className="tv-line-tile"><strong>Data use</strong><span>{q.isLoading ? "Loading…" : "No usage has been recorded yet"}</span></Panel>;
  const seen = PROVIDERS.map((p) => ({ p, d: o.providers[p] })).filter((x) => x.d?.seen);
  return (
    <div className="tv-usage" data-group="usage">
      <Reading fid="use:today" className="tv-stat"><span className="tv-title">Today</span><strong>{bytes(o.today_total)}</strong><span className="tv-note">{o.health.stale ? "Accounting is behind" : seen.map((x) => `${x.d.name} ${bytes(x.d.today_total)}`).join(" · ")}</span></Reading>
      {seen.map(({ p, d }) => (
        <Reading key={p} fid={`use:${p}`} className="tv-stat"><span className="tv-title">{d.name}<small>this cycle</small></span>
          <strong>{gbText(d.cycle.used_gb)}</strong>
          {d.cycle.pct !== null && !d.cycle.unlimited ? <Bar value={d.cycle.pct} tone={d.cycle.pct >= 90 ? "critical" : ""} /> : null}
          <span className="tv-note">{d.cycle.unlimited ? "Unlimited" : d.cycle.allowance_gb !== null ? `of ${gbText(d.cycle.allowance_gb)}` : "No plan set"} · {plural(Math.ceil(d.cycle.days_remaining), "day")} left</span></Reading>
      ))}
    </div>
  );
}

// ---- utilities ---------------------------------------------------------------------------------
type Utility = { id: string; view: View; title: string; text: string; tone: Tone; art: ReactNode } | { id: string; device: DeviceNow } | { id: string; outlet: OutletNow };

export function UtilitiesView() {
  const on = useOn();
  const { open } = useTv();
  const { info } = usePowerInfo();
  const power = powerSummary(info), t = useTanks(), rows = tankRows(t.tanks), g = useGuards();
  const prot = protectionSummary(g.list, g.loaded);
  const lp = bottles(usePropane(on("propane")).data);
  const net = internetSummary(useNetwork(on("network")).data);
  const compass = useCompass(on("compass")).data;
  const outlets = useOutlets(on("outlets")).data;
  const meter = useWater(on("water")).data;
  const links: Utility[] = [
    { id: "power", view: "power", title: "Power", text: `${power.main} · ${power.sub}`, tone: power.tone, art: <Battery hue={TONE_HUE[power.tone]} /> },
    { id: "tanks", view: "tanks", title: "Tanks", text: rows.map((r) => `${r.label} ${pct(r.value)}`).join(" · ") || "None set up", tone: rows.some((r) => r.severity || r.missing) ? "warn" : "normal", art: <Drop /> },
    ...(on("water") ? [{ id: "water", view: "water" as const, title: "Water usage", tone: (meter && STATUS[meter.status].tone !== "ok" ? "warn" : "normal") as Tone, art: <Drop hue={meter?.running ? "sage" : "cream"} />,
      text: !meter ? "Loading…" : STATUS[meter.status].tone !== "ok" ? STATUS[meter.status].label : `${meter.running ? `${fmt(meter.display).flow(meter.flow_gpm)} · ` : ""}${fmt(meter.display).vol(meter.totals?.today.gallons)} today` }] : []),
    { id: "propane", view: "propane", title: "Propane", text: lp.map((b) => `${b.side} ${pct(b.value)}`).join(" · ") || "Unavailable", tone: "normal", art: <Bottles hues={["amber"]} /> },
    { id: "protection", view: "protection", title: "Protection", text: `${prot.main} · ${prot.sub}`, tone: prot.tone, art: <Shield mark={prot.tone === "ok" ? "check" : prot.tone === "muted" ? "unknown" : "alert"} hue={TONE_HUE[prot.tone]} /> },
    { id: "internet", view: "internet", title: "Internet", text: `${net.main} · ${net.sub}`, tone: net.tone, art: net.kind === "satellite" ? <Dish /> : net.kind === "cellular" ? <Bars bars={net.bars} /> : <Wifi /> },
  ];
  const water = (compass?.devices ?? []).filter((d) => (d.kind === "water_pump" || d.kind === "tank_heater") && d.enabled && d.installed !== "not_installed");
  const items: Utility[] = [
    ...links, ...water.map((d) => ({ id: d.key, device: d })),
    ...(outlets?.devices ?? []).flatMap((d) => d.outlets).map((o) => ({ id: `outlet:${o.key}`, outlet: o })),
  ];
  return (
    <div className="tv-page">
      <PagedGrid id="utilities" items={items} cols={3} rows={3} keyOf={(u) => u.id} render={(u, i) => (
        "device" in u ? <WaterTile d={u.device} /> : "outlet" in u ? <OutletTile o={u.outlet} /> : (
          <Tile fid={`util:${u.id}`} first={i === 0} className="tv-row-tile" onPress={() => open(u.view)}>
            <span className="tv-row-art">{u.art}</span><span className="tv-row-text"><strong>{u.title}</strong><span className={`tv-tone-${u.tone}`}>{u.text}</span></span><Small name="right" />
          </Tile>
        )
      )} />
    </div>
  );
}

function WaterTile({ d }: { d: DeviceNow }) {
  const { toast, prefs } = useTv();
  const act = useAct();
  const cmd = useCommand((m) => toast(m, "bad"));
  const { on } = shownState(d);
  const busy = d.pending?.status === "sent";
  const text = !d.available ? "Unavailable" : busy ? (d.pending!.action === "on" ? "Turning on…" : "Turning off…") : d.pending ? "Command not confirmed"
    : on === null ? "Unknown" : `${on ? "On" : "Off"}${d.on_seconds_24h ? ` · ${runtime(d.on_seconds_24h)} today` : ""}`;
  return (
    <Tile fid={`util:${d.key}`} off={!d.can_control} pressed={!!on} className={`tv-row-tile ${on ? "lit" : ""}`} onPress={() =>
      act(d.can_control, d.control_blocked?.message, () => { if (!busy) cmd.mutate({ key: d.key, action: on ? "off" : "on" }); })}>
      <span className="tv-row-art">{d.kind === "water_pump" ? <Drop hue={on ? "amber" : "cream"} /> : <Thermometer hue={on ? "amber" : "cream"} />}</span>
      <span className="tv-row-text"><strong className={d.name.length > 14 ? "tv-name-s" : ""}>{d.name}</strong><span>{text}</span></span>{!prefs.viewOnly && <Toggle on={!!on} busy={busy} />}
    </Tile>
  );
}

export function useOutletPress() {
  const { toast, openDialog } = useTv();
  const act = useAct();
  const cmd = useOutletCommand((m) => toast(m, "bad"));
  return {
    /** Critical outlets ask first, like on the dashboard. */
    press: (o: OutletNow, confirmed = false) => act(o.can_control, o.control_blocked ?? (isPending(o) ? "Waiting for the outlet." : null), () => {
      const action = o.state === "on" ? "off" : "on";
      if (o.critical && action === "off" && !confirmed) return openDialog({ type: "outlet", key: o.key });
      cmd.mutate({ key: o.key, action, ...(confirmed ? { confirm_critical: true } : {}) });
    }),
  };
}

function OutletTile({ o }: { o: OutletNow }) {
  const { press } = useOutletPress();
  const { prefs } = useTv();
  return (
    <Tile fid={`util:outlet:${o.key}`} off={!o.can_control && !isPending(o)} pressed={o.state === "on"} className={`tv-row-tile ${o.state === "on" ? "lit" : ""}`} onPress={() => press(o)}>
      <span className="tv-row-art"><Outlet hue={o.state === "on" ? "amber" : o.available ? "cream" : "dim"} /></span>
      <span className="tv-row-text"><strong className={o.name.length > 14 ? "tv-name-s" : ""}>{o.name}</strong><span className={failureText(o) ? "warn" : ""}>{failureText(o) ?? stateLabel(o)}</span></span>
      {!prefs.viewOnly && <Toggle on={isPending(o) ? o.pending!.action === "on" : o.state === "on"} busy={isPending(o)} />}
    </Tile>
  );
}

// ---- alerts ------------------------------------------------------------------------------------
export function AlertsView() {
  const on = useOn()("alerts");
  const q = useAlerts(on);
  const { acknowledge } = useTv();
  useTick(30_000);
  if (!on) return <Empty>{ofModule("Alerts")}</Empty>;
  if (!q.data) return <Empty>{waiting(q.isError)}</Empty>;
  const rank = { critical: 0, warning: 1, info: 2 };
  const list = [...q.data].filter((a) => !a.cleared_at).sort((a, b) => rank[a.severity] - rank[b.severity] || b.raised_at.localeCompare(a.raised_at));
  return (
    <div className="tv-page">
      <Heading title="Alerts" note={list.length ? `${list.length} active` : null} />
      {list.length === 0 ? <Empty>No active alerts.</Empty> : (
        <PagedGrid id="alerts" items={list} cols={1} rows={4} keyOf={(a) => a.id} render={(a, i) => (
          <Tile fid={`alert:${a.id}`} first={i === 0} className={`tv-alert-row sev-${a.severity}`} onPress={() => acknowledge(a)}>
            <Small name="warn" /><span className="tv-row-text"><strong>{a.title}</strong><span>{a.detail}</span></span>
            <span className="tv-alert-end"><b>{a.severity === "critical" ? "Critical" : a.severity === "warning" ? "Warning" : "Info"}</b><span>{ago(a.raised_at)}</span><em>{a.acknowledged_at ? "Acknowledged" : "OK to acknowledge"}</em></span>
          </Tile>
        )} />
      )}
    </div>
  );
}
