import { useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { errorMessage, post } from "../../core/api";
import { useMe } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { DataBadge, worstStatus } from "./DataBadge";
import { ago, clockIn, compass, countdown, dateShort, deg, distance, elevation, speed, temp, timeIn, wallClock, watts, type Units } from "./format";
import {
  useAlerts, useChecklistStatus, useLocationNow, useNetwork, usePower, useSensors, useStayStatus, useUnifi, useWeather,
} from "./data";
import type { DataStatus, EquipmentWithReading, Presence, WeatherNow } from "./types";
import { TripMapCard } from "../trips/TripMapCard";
import { MaintenanceCard } from "../maintenance/MaintenanceCard";
import { PropaneCard } from "../propane/PropaneCard";
import { InverterCard, SolarCard } from "../tbb_power/cards";
import { CompassHealthCard, FloorplanCard, HoldingTanksCard, LightingCard, MotionCard, UtilitiesCard } from "../compass/cards";
import { useModules } from "../../core/hooks";
import { StarlinkCard } from "./StarlinkCard";
import { ShoppingCard } from "../shopping/ShoppingCard";
import { CamerasCard } from "../cameras/CamerasCard";
import { OutletsCard } from "../outlets/OutletsCard";
import { NowPlayingCard } from "../sonos/NowPlayingCard";
import { SafetyCard, SmartClimateCard } from "../smart_devices/cards";
import { PresenceCard } from "../presence/PresenceCard";
import { AwningsCard } from "../awnings/AwningsCard";
import { WaterCard } from "../water/WaterCard";
import { LastSpoken } from "../announcements/SpokenLog";
import { WeatherIcon, WxGlyph } from "./WeatherIcon";
import { gb, useNetworkUsage } from "../network/data";

export interface CardProps {
  units: Units;
  kiosk?: boolean;
}

function Card({ title, status, observedAt, children, to, className = "" }: {
  title: string; status?: DataStatus; observedAt?: string | null; children: ReactNode; to?: string; className?: string;
}) {
  return (
    <section className={`tile cc-card ${className}`}>
      <header className="cc-card-head">
        <h3>{to ? <Link to={to}>{title.toUpperCase()}</Link> : title.toUpperCase()}</h3>
        {status ? <DataBadge status={status} observedAt={observedAt} /> : to ? <Link to={to} className="cc-more" aria-label={`Open ${title}`}>›</Link> : null}
      </header>
      {children}
    </section>
  );
}

function Empty({ children }: { children: ReactNode }) {
  return <p className="muted cc-empty">{children}</p>;
}

function SetupHint({ what }: { what: string }) {
  const me = useMe().data;
  return (
    <Empty>
      No {what} set up yet.{" "}
      {me && atLeast(me.role, "admin") ? <Link to="/control-center/equipment">Add equipment</Link> : "An admin can add it."}
    </Empty>
  );
}

const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);

/** ok / warning / critical from the equipment's own thresholds, for colouring. */
export function level(e: EquipmentWithReading): "ok" | "warning" | "critical" {
  const v = e.reading.value;
  const c = e.config;
  if (typeof v === "boolean") return c.alert_when !== undefined && v === c.alert_when ? (e.kind === "leak" ? "critical" : "warning") : "ok";
  const n = num(v);
  if (n === null || !["live", "demo"].includes(e.reading.status)) return "ok";
  if ((c.critical_above !== undefined && n >= c.critical_above) || (c.critical_below !== undefined && n <= c.critical_below)) return "critical";
  if ((c.warn_above !== undefined && n >= c.warn_above) || (c.warn_below !== undefined && n <= c.warn_below)) return "warning";
  return "ok";
}

// ---- Power ---------------------------------------------------------------------------
export function PowerCard(_: CardProps) {
  const q = usePower();
  const items = q.data?.equipment ?? [];
  const status = worstStatus(items.map((i) => i.reading.status));
  const batteries = items.filter((i) => i.kind === "battery");
  const flows = items.filter((i) => i.kind === "power");
  const others = items.filter((i) => i.kind === "voltage" || i.kind === "status");
  // Nothing configured on the Equipment page: hide the card rather than show "not set up".
  if (q.data && items.length === 0) return null;
  return (
    <Card title="Power" status={items.length ? status : undefined}>
      {q.isLoading ? <Empty>Loading…</Empty> : items.length === 0 ? <SetupHint what="power equipment" /> : (
        <>
          {batteries.map((b) => {
            const v = num(b.reading.value);
            return (
              <div key={b.id} className={`cc-battery lvl-${level(b)}`}>
                <div className="row"><span className="grow">{b.name}</span><span className="cc-big">{v === null ? "—" : `${Math.round(v)}%`}</span></div>
                <div className="bar"><i style={{ width: `${v ?? 0}%` }} /></div>
              </div>
            );
          })}
          <div className="cc-stats">
            {flows.map((f) => (
              <div key={f.id}><span className="muted small">{f.name}</span><strong>{watts(num(f.reading.value))}</strong></div>
            ))}
            {others.map((o) => (
              <div key={o.id}>
                <span className="muted small">{o.name}</span>
                <strong>{o.kind === "voltage" ? (num(o.reading.value) === null ? "—" : `${num(o.reading.value)!.toFixed(1)} V`) : String(o.reading.value ?? "—")}</strong>
              </div>
            ))}
          </div>
        </>
      )}
    </Card>
  );
}

// ---- Tanks ---------------------------------------------------------------------------
export function TanksCard(_: CardProps) {
  const q = useSensors();
  // With the Propane module on, propane comes from Home Assistant on its own card, not here.
  const propaneOn = useModules().data?.find((m) => m.id === "propane")?.enabled ?? false;
  const tanks = (q.data?.tanks ?? []).filter((t) => !(propaneOn && t.config.tank_type === "propane"));
  // Only equipment tanks belong here (Compass and Propane have their own cards): hide it when there are none.
  if (q.data && tanks.length === 0) return null;
  return (
    <Card title="Tanks" status={tanks.length ? worstStatus(tanks.map((t) => t.reading.status)) : undefined}>
      {q.isLoading ? <Empty>Loading…</Empty> : tanks.length === 0 ? <SetupHint what="tanks" /> : (
        <div className="cc-tanks">
          {tanks.map((t) => {
            const v = num(t.reading.value);
            const cap = t.config.capacity;
            return (
              <div key={t.id} className={`cc-tank lvl-${level(t)} tank-${t.config.tank_type ?? "other"}`}>
                <div className="cc-tank-gauge" aria-hidden="true"><i style={{ height: `${v ?? 0}%` }} /></div>
                <strong>{v === null ? "—" : `${Math.round(v)}%`}</strong>
                <span className="small">{t.name}</span>
                {cap && v !== null && <span className="muted small">{Math.round((cap * v) / 100)} / {cap} {t.config.capacity_unit ?? ""}</span>}
                {t.reading.status !== "live" && t.reading.status !== "demo" && <DataBadge status={t.reading.status} observedAt={t.reading.observed_at} />}
              </div>
            );
          })}
        </div>
      )}
    </Card>
  );
}

// ---- Climate and safety sensors ---------------------------------------------------------
export function ClimateCard({ units }: CardProps) {
  const q = useSensors();
  const climate = q.data?.climate ?? [];
  const safety = (q.data?.safety ?? []).filter((s) => s.kind !== "status");
  const all = [...climate, ...safety];
  if (q.data && all.length === 0) return null;
  return (
    <Card title="Climate & sensors" status={all.length ? worstStatus(all.map((t) => t.reading.status)) : undefined}>
      {q.isLoading ? <Empty>Loading…</Empty> : all.length === 0 ? <SetupHint what="sensors" /> : (
        <>
          <div className="cc-stats">
            {climate.map((c) => {
              const v = num(c.reading.value);
              return (
                <div key={c.id} className={`lvl-${level(c)}`}>
                  <span className="muted small">{c.name}</span>
                  <strong className="cc-mid">{c.kind === "temperature" ? temp(v, units, 0) : v === null ? "—" : `${Math.round(v)}%`}</strong>
                </div>
              );
            })}
          </div>
          {safety.length > 0 && (
            <ul className="cc-sensors">
              {safety.map((s) => {
                const v = s.reading.value;
                const text = typeof v !== "boolean" ? "—" : s.kind === "leak" ? (v ? "LEAK" : "Dry") : v ? "Open" : "Closed";
                return (
                  <li key={s.id} className={`lvl-${level(s)}`}>
                    <span className="grow">{s.name}</span><strong>{text}</strong>
                  </li>
                );
              })}
            </ul>
          )}
        </>
      )}
    </Card>
  );
}

// ---- Location ------------------------------------------------------------------------
const SOURCE_LABEL: Record<string, string> = { gpsd: "from the router GPS", starlink: "from Starlink GPS", phone: "set from a phone", manual: "entered by hand" };

const MAP_NAME: Record<string, string> = { "www.google.com": "Google Maps", "maps.apple.com": "Apple Maps", "www.openstreetmap.org": "OpenStreetMap" };

function mapName(url: string): string {
  try {
    return MAP_NAME[new URL(url).host] ?? "map";
  } catch {
    return "map";
  }
}

export function LocationCard({ units, kiosk }: CardProps) {
  const q = useLocationNow();
  const d = q.data;
  const me = useMe().data;
  const has = d && (d.status === "live" || d.status === "demo" || d.status === "stale");
  const a = d?.address;
  // Under the name: the road, and the town/county when the name is a campground or the town itself.
  const area = a ? [a.spot ? a.label : null, a.road, a.county].filter(Boolean).join(" · ") : "";
  const clock = clockIn(d?.timezone);
  return (
    <Card title="Location" status={d?.status} observedAt={d?.observed_at}>
      {!has ? <Empty>No location yet.</Empty> : (
        <>
          <div className="cc-mid">
            {d.place ? `${d.place_near ? "Near " : ""}${d.place}` : (d.moving ? "On the road" : "Parked")}
          </div>
          {area && <p className="small">{area}</p>}
          <div className="cc-stats">
            <div><span className="muted small">{d.moving ? "Moving" : "Status"}</span><strong>{d.moving ? speed(d.speed_kph, units) : "Parked"}</strong></div>
            {clock && <div><span className="muted small">Local time</span><strong>{clock}</strong></div>}
            {d.elevation_m !== undefined && d.elevation_m !== null && (
              <div><span className="muted small">Elevation</span><strong>{elevation(d.elevation_m, units)}</strong></div>
            )}
          </div>
          {(d.sunrise || d.sunset) && (
            <div className="cc-sunrow">
              <div><SunIcon up /><span className="muted small">Sunrise</span><strong>{wallClock(d.sunrise)}</strong></div>
              <div><SunIcon /><span className="muted small">Sunset</span><strong>{wallClock(d.sunset)}</strong></div>
            </div>
          )}
          {d.maps_url && !kiosk && (
            <a className="small cc-maplink" href={d.maps_url} target="_blank" rel="noopener noreferrer"
              title={d.source && SOURCE_LABEL[d.source] ? `Position ${SOURCE_LABEL[d.source]}` : undefined}>Open in {mapName(d.maps_url)} ↗</a>
          )}
        </>
      )}
      {!kiosk && me && atLeast(me.role, "adult") && <PhoneLocationButton />}
    </Card>
  );
}

function SunIcon({ up = false }: { up?: boolean }) {
  return (
    <svg className="cc-sunicon" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true">
      <path d="M4 18h16M7 18a5 5 0 0 1 10 0M12 6v3M5.6 10.6l1.6 1.6M18.4 10.6l-1.6 1.6" />
      <path d={up ? "M9.5 4.5 12 2l2.5 2.5" : "M9.5 3.5 12 6l2.5-2.5"} />
    </svg>
  );
}

/** Sends this device's position. Browsers only allow this on HTTPS pages. */
export function PhoneLocationButton() {
  const qc = useQueryClient();
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // Browsers only share a position with HTTPS pages; on plain http the button is left out (see docs).
  if (!window.isSecureContext || !("geolocation" in navigator)) return null;
  const send = () => {
    setBusy(true);
    setMsg(null);
    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        try {
          await post("/api/location/phone", { latitude: pos.coords.latitude, longitude: pos.coords.longitude, accuracy_m: Math.round(pos.coords.accuracy) });
          qc.invalidateQueries({ queryKey: ["cc", "location"] });
          setMsg("Location updated.");
        } catch (err) {
          setMsg(errorMessage(err));
        }
        setBusy(false);
      },
      (err) => { setMsg(err.code === err.PERMISSION_DENIED ? "Location permission was refused." : "Could not get a position."); setBusy(false); },
      { enableHighAccuracy: true, timeout: 20000 },
    );
  };
  return (
    <div className="row">
      <button disabled={busy} onClick={send}>{busy ? "Getting position…" : "Use this phone's location"}</button>
      {msg && <span className="small muted">{msg}</span>}
    </div>
  );
}

// ---- Weather -------------------------------------------------------------------------
export function WeatherCard({ units, kiosk }: CardProps) {
  const q = useWeather();
  const d = q.data;
  const ok = d && (d.status === "live" || d.status === "demo" || d.status === "stale");
  const dir = compass(d?.wind_direction);
  const alerts = d?.alerts ?? [];
  const night = d?.is_day === false;
  return (
    <Card title={d?.place ? `Weather · ${d.place}` : "Weather"} status={d?.status} observedAt={d?.observed_at} className="wx-card">
      {!ok ? <Empty>No weather data.</Empty> : (
        <>
          {(alerts.length > 0 || d.alerts_ok === false) && <WeatherBanner alerts={alerts} checked={d.alerts_ok !== false} />}
          <div className="wx-now">
            <WeatherIcon condition={d.condition} night={night} size={kiosk ? 76 : 64} />
            <div className="wx-temp">
              <span className="cc-big">{temp(d.temperature_c, units)}</span>
              {d.today && <span className="muted small nowrap">H {deg(d.today.high_c, units)} · L {deg(d.today.low_c, units)}</span>}
            </div>
            <div className="wx-cond">
              <strong>{d.condition}</strong>
              {d.feels_like_c != null && <span className="muted small">Feels like {temp(d.feels_like_c, units, 0)}</span>}
            </div>
          </div>
          <div className="wx-facts small">
            <span title={`Wind${dir ? ` from the ${dir}` : ""}, gusts ${speed(d.gust_kph, units)}`}><WxGlyph kind="wind" /> {dir ? `${dir} ` : ""}{speed(d.wind_kph, units)}{d.gust_kph != null && d.gust_kph > (d.wind_kph ?? 0) ? <span className="muted"> · gusts {speed(d.gust_kph, units)}</span> : null}</span>
            {d.humidity_pct !== undefined && <span title="Humidity"><WxGlyph kind="drop" /> {d.humidity_pct}%</span>}
            {d.today && d.today.precip_pct > 0 && <span title="Chance of rain today"><WxGlyph kind="umbrella" /> {d.today.precip_pct}%</span>}
          </div>
          {(d.forecast ?? []).length > 0 && (
            <div className="wx-days">
              {(d.forecast ?? []).map((f) => (
                <div key={f.date} className="wx-day" title={`${dateShort(f.date)}: ${f.condition ?? "—"}${f.precip_pct > 0 ? `, ${f.precip_pct}% rain` : ""}`}>
                  <span className="wx-dow">{dateShort(f.date).split(",")[0]}</span>
                  <WeatherIcon condition={f.condition} size={kiosk ? 40 : 34} />
                  <strong>{deg(f.high_c, units)}</strong>
                  <span className="muted">{deg(f.low_c, units)}</span>
                  <span className={`wx-rain ${f.precip_pct > 0 ? "" : "none"}`}>{f.precip_pct > 0 ? `${f.precip_pct}%` : "\u00a0"}</span>
                </div>
              ))}
            </div>
          )}
          {alerts.length === 0 && d.alerts_ok !== false && <p className="wx-ok small">✓ No weather alerts</p>}
        </>
      )}
    </Card>
  );
}

/** Weather warnings first, at the top of the card; "No weather alerts" when there are none. */
function WeatherBanner({ alerts, checked }: { alerts: NonNullable<WeatherNow["alerts"]>; checked: boolean }) {
  if (alerts.length === 0)
    return checked
      ? <div className="wx-banner wx-clear" role="status"><span aria-hidden="true">✓</span> No weather alerts</div>
      : <div className="wx-banner wx-unknown" role="status">Weather alerts could not be checked just now</div>;
  return (
    <div className="wx-alerts" role="alert">
      {alerts.map((a) => (
        <div key={a.id} className={`wx-banner sev-${a.severity}`} title={a.instruction ?? undefined}>
          <span aria-hidden="true">⚠</span>
          <div className="grow"><strong>{a.event}</strong>{a.expires && <span className="small"> · until {wallClock(a.expires)}</span>}
            {a.headline && <div className="small wx-headline">{a.headline}</div>}</div>
        </div>
      ))}
      {!checked && <p className="muted tiny">Showing the last known alerts; they could not be checked just now.</p>}
    </div>
  );
}

// ---- Network -------------------------------------------------------------------------
export function NetworkCard(_: CardProps) {
  const q = useNetwork();
  const d = q.data;
  const ok = d && (d.status === "live" || d.status === "demo" || d.status === "stale");
  const active = d?.wans?.find((w) => w.name === d.active_wan);
  // When the Starlink card is showing and Starlink carries the traffic, its speeds are on that card already.
  const starlinkCard = useModules().data?.find((m) => m.id === "starlink")?.enabled ?? false;
  const viaStarlink = starlinkCard && /starlink|satellite/i.test(d?.active_wan ?? "");
  const used = useNetworkUsage(7, !!ok).data;
  return (
    <Card title="Internet" status={d?.status} observedAt={d?.observed_at} to="/internet">
      {!ok ? <Empty>No network data.</Empty> : (
        <>
          <div className="row">
            <span className={`cc-big ${d.active_wan ? "" : "lvl-critical"}`}>{d.active_wan ?? "No internet"}</span>
            {d.failover_active && <span className="badge lvl-warning">Failover</span>}
            {d.load_balance && <span className="badge">Load balancing</span>}
          </div>
          {active?.carrier && (
            <p className="small muted cc-carrier">{active.carrier}{active.technology ? ` · ${active.technology}` : ""}</p>
          )}
          {active && (
            <div className="cc-stats">
              {active.latency_ms !== null && <div><span className="muted small">Latency</span><strong>{active.latency_ms} ms</strong></div>}
              {active.loss_pct !== null && <div><span className="muted small">Loss</span><strong>{active.loss_pct}%</strong></div>}
              {!viaStarlink && active.down_mbps !== null && (
                <div><span className="muted small">Down / up now</span><strong>{active.down_mbps} / {active.up_mbps ?? "—"} Mbps</strong></div>
              )}
              {active.signal_dbm !== null && <div><span className="muted small">Signal</span><strong>{active.signal_dbm} dBm</strong></div>}
            </div>
          )}
          <ul className="cc-sensors cc-wans">
            {(d.wans ?? []).map((w) => {
              const inUse = w.in_use ?? w.name === d.active_wan;
              return (
                <li key={w.name} className={inUse ? "active" : ""}>
                  <span className={`dot st-${w.state}`} aria-hidden="true" />
                  <span className="grow">{w.name}{w.carrier && w.carrier !== w.name && <span className="muted small"> · {w.carrier}</span>}</span>
                  <span className="small muted">{inUse ? "In use" : w.state === "up" ? "Standby" : WAN_STATE[w.state] ?? w.state}</span>
                </li>
              );
            })}
          </ul>
          {d.cellular && (
            <p className="small">
              Cellular: {d.cellular.carrier ?? "unknown carrier"}{d.cellular.technology ? ` ${d.cellular.technology}` : ""}
              {d.cellular.bars !== null && <> · <SignalBars bars={d.cellular.bars} /></>}
              {d.cellular.signal_dbm !== null && ` · ${d.cellular.signal_dbm} dBm`}
            </p>
          )}
          {used && used.connections.length > 0 && (
            <p className="small cc-usage">
              <Link to="/internet">Data used</Link>: today {gb(used.total.today_gb)} · this cycle {gb(used.total.cycle_gb)}
              {used.connections.filter((c) => c.limit_pct !== null && c.limit_pct >= 80).map((c) => (
                <span key={c.key} className={c.limit_pct! >= 100 ? "lvl-critical" : "lvl-warning"}> · {c.name} {c.limit_pct}% of plan</span>
              ))}
            </p>
          )}
        </>
      )}
    </Card>
  );
}

const WAN_STATE: Record<string, string> = { up: "up", down: "DOWN", no_internet: "no internet", unknown: "not found" };

function SignalBars({ bars }: { bars: number }) {
  return (
    <span className="signal-bars" aria-label={`${bars} of 5 bars`}>
      {[1, 2, 3, 4, 5].map((b) => <i key={b} className={b <= bars ? "on" : ""} style={{ height: `${b * 3 + 2}px` }} />)}
    </span>
  );
}

// ---- Wi-Fi ---------------------------------------------------------------------------
export function WifiCard(_: CardProps) {
  const q = useUnifi();
  const d = q.data;
  const ok = d && (d.status === "live" || d.status === "demo" || d.status === "stale");
  const aps = (d?.devices ?? []).filter((x) => x.is_ap);
  return (
    <Card title="Wi-Fi" status={d?.status} observedAt={d?.observed_at}>
      {!ok ? <Empty>No Wi-Fi data.</Empty> : (
        <>
          <div className="row">
            <span className="cc-big grow">{d.clients_total ?? 0}<span className="small muted"> devices</span></span>
            <span className={d.aps_online === d.aps_total ? "lvl-ok cc-mid" : "lvl-warning cc-mid"}>{d.aps_online}/{d.aps_total} APs</span>
          </div>
          <ul className="cc-sensors">
            {aps.map((ap) => (
              <li key={ap.id} className={ap.state === "online" ? "" : "lvl-critical"}>
                <span className="grow">{ap.name}</span>
                <strong>{ap.state === "online" ? `${ap.clients} clients` : ap.state}</strong>
              </li>
            ))}
          </ul>
          {(d.presence ?? []).length > 0 && <NearbyList people={d.presence ?? []} />}
          {d.status === "stale" && <p className="muted tiny">The controller is off-site and needs the internet connection.</p>}
        </>
      )}
    </Card>
  );
}

const KIND_ICON: Record<string, string> = {
  phone: "M8 3h8a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H8a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1zm3 15h2",
  tablet: "M5 3h14a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1zm6 15h2",
  laptop: "M5 5h14v10H5zM3 18h18",
  watch: "M8 7h8v10H8zM9 7l1-4h4l1 4M9 17l1 4h4l1-4",
  other: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z",
};

/** Family devices that are on the Wi-Fi (or were a few minutes ago) show as Nearby. */
function NearbyList({ people }: { people: Presence[] }) {
  const sorted = [...people].sort((a, b) => Number(b.nearby) - Number(a.nearby));
  return (
    <div className="nearby">
      <span className="muted small">Nearby</span>
      <ul>
        {sorted.map((p) => (
          <li key={p.name} className={p.nearby ? "on" : "off"}
            title={p.nearby ? (p.connected ? `On ${p.ap ?? "Wi-Fi"}` : "Just left the Wi-Fi (sleeping?)") : p.last_seen ? `Last seen ${ago(p.last_seen)}` : "Not seen yet"}>
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d={KIND_ICON[p.kind] ?? KIND_ICON.other} />
            </svg>
            <span className="grow">{p.name}</span>
            <span className="small nearby-state">{p.nearby ? "Nearby" : p.last_seen ? ago(p.last_seen) : "Away"}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

// ---- Reservations --------------------------------------------------------------------
export function StayCard({ units }: CardProps) {
  const q = useStayStatus();
  const cur = q.data?.current;
  const next = q.data?.next;
  const far = q.data?.next_distance;
  // On its own line under the next stay, so it never wraps mid-phrase.
  const away = far ? (
    <span className="muted small cc-away" title={`Straight-line distance from the RV's current GPS position${far.position_status === "stale" ? " (last known position)" : ""}. Driving distance is usually longer.`}>
      ≈{distance(far.km, units)} away
    </span>
  ) : null;
  return (
    <Card title="Stay" to="/stays">
      {q.isLoading ? <Empty>Loading…</Empty> : cur ? (
        <>
          <div className="cc-mid">{cur.name}{cur.site ? ` · Site ${cur.site}` : ""}</div>
          <div className="cc-stats">
            <div><span className="muted small">Nights left</span><strong className="cc-big">{cur.nights_remaining}</strong></div>
            {cur.seconds_to_check_in !== null ? (
              <div><span className="muted small">Check-in in</span><strong>{countdown(cur.seconds_to_check_in)}</strong>
                <span className="muted small">{timeIn(cur.check_in_at, cur.timezone)}</span></div>
            ) : (
              <div><span className="muted small">Check-out in</span><strong>{countdown(cur.seconds_to_check_out)}</strong>
                <span className="muted small">{timeIn(cur.check_out_at, cur.timezone)}</span></div>
            )}
          </div>
          {cur.hookups.length > 0 && <p className="muted small">{cur.hookups.join(" · ")}</p>}
          {next && <p className="small cc-next">Next: {next.name}, {dateShort(next.arrival_date)}{away}</p>}
        </>
      ) : next ? (
        <>
          <p className="muted small">Next stay</p>
          <div className="cc-mid">{next.name}</div>
          <p>{dateShort(next.arrival_date)} · {next.nights} night{next.nights === 1 ? "" : "s"} ·{" "}
            {next.days_until_arrival === 0 ? "today" : next.days_until_arrival === 1 ? "tomorrow" : `in ${next.days_until_arrival} days`}</p>
          {away && <p className="cc-next">{away}</p>}
        </>
      ) : <Empty>No upcoming stays. <Link to="/stays">Add one</Link></Empty>}
    </Card>
  );
}

// ---- Alerts --------------------------------------------------------------------------
export function AlertsCard(_: CardProps) {
  const q = useAlerts();
  const me = useMe().data;
  const qc = useQueryClient();
  // New (unseen) alerts first, then the ones already seen.
  const alerts = [...(q.data ?? [])].sort((a, b) => Number(!!a.acknowledged_at) - Number(!!b.acknowledged_at));
  const ack = async (id: string) => {
    await post(`/api/alerts/${id}/ack`).catch(() => undefined);
    qc.invalidateQueries({ queryKey: ["cc", "alerts"] });
  };
  const worst = alerts.find((a) => a.severity === "critical") ? "critical" : alerts.length ? "warning" : "ok";
  return (
    <Card title="Alerts" className={`cc-alerts-card lvl-${worst}`} to="/control-center/alerts">
      {q.isLoading ? <Empty>Loading…</Empty> : alerts.length === 0 ? <div className="cc-mid lvl-ok">All clear</div> : (
        <ul className="cc-alert-list">
          {alerts.slice(0, 5).map((a) => (
            <li key={a.id} className={`cc-alert sev-${a.severity} ${a.acknowledged_at ? "acked compact" : ""}`}>
              {/* Seen alerts shrink to one line, so new ones stand out. */}
              <div className="grow"><strong>{a.title}</strong>{a.detail && !a.acknowledged_at && <><br /><span className="small">{a.detail}</span></>}</div>
              {!a.acknowledged_at && me && atLeast(me.role, "member") && <button onClick={() => ack(a.id)}>Seen</button>}
            </li>
          ))}
          {alerts.length > 5 && <li className="muted small">+{alerts.length - 5} more</li>}
        </ul>
      )}
      <LastSpoken />
    </Card>
  );
}

// ---- Checklist -----------------------------------------------------------------------
export function ChecklistCard(_: CardProps) {
  const q = useChecklistStatus();
  const c = q.data?.active_cycle;
  return (
    <Card title="Checklist" to="/checklist">
      {q.isLoading ? <Empty>Loading…</Empty> : !c ? (
        <>
          <div className="cc-mid">Camped</div>
          <p className="muted small">No travel checklist running. <Link to="/checklist">Start one before you travel</Link></p>
        </>
      ) : (
        <>
          <div className="row"><span className="cc-mid grow">{c.name}</span><span className="cc-big">{Math.round((c.tasks_done / Math.max(1, c.tasks_total)) * 100)}%</span></div>
          <div className="bar"><i style={{ width: `${(c.tasks_done / Math.max(1, c.tasks_total)) * 100}%` }} /></div>
          <p className="muted small">Stage {Math.min(c.current_stage + 1, c.stage_count)} of {c.stage_count} · {c.tasks_done}/{c.tasks_total} tasks</p>
        </>
      )}
    </Card>
  );
}

/** Front-end card registry: card id (from module manifests) to component. */
export const CARDS: Record<string, (p: CardProps) => ReactNode> = {
  "alerts.card": AlertsCard,
  "power.card": PowerCard,
  "rv_sensors.tanks": TanksCard,
  "rv_sensors.climate": ClimateCard,
  "location.card": LocationCard,
  "weather.card": WeatherCard,
  "network.card": NetworkCard,
  "starlink.card": StarlinkCard,
  "unifi.card": WifiCard,
  "reservations.card": StayCard,
  "checklist.progress": ChecklistCard,
  "trips.map": TripMapCard,
  "maintenance.card": MaintenanceCard,
  "propane.card": PropaneCard,
  "tbb_power.solar": SolarCard,
  "tbb_power.inverter": InverterCard,
  "compass.lighting": LightingCard,
  "compass.tanks": HoldingTanksCard,
  "compass.health": CompassHealthCard,
  "compass.floorplan": FloorplanCard,
  "compass.utilities": UtilitiesCard,
  "compass.motion": MotionCard,
  "presence.card": PresenceCard,
  "awnings.card": AwningsCard,
  "water.card": WaterCard,
  "shopping.card": ShoppingCard,
  "cameras.summary": CamerasCard,
  "outlets.card": OutletsCard,
  "sonos.now_playing": NowPlayingCard,
  "smart_devices.climate": SmartClimateCard,
  "smart_devices.safety": SafetyCard,
};
