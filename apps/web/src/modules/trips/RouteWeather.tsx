import { useState } from "react";
import { Link } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { errorMessage, post } from "../../core/api";
import { Icon } from "../../core/Icon";
import { ago, dateShort, deg, distance, speed, type Units } from "../control_center/format";
import { WeatherIcon } from "../control_center/WeatherIcon";
import { useRouteWeather } from "./data";
import type { RouteHazard, RoutePoint, RouteReport, RouteWeather } from "./types";

const FLAG: Record<string, string> = { wind: "Gusts", storm: "Storm", ice: "Ice", snow: "Snow", rain: "Heavy rain", fog: "Fog", alert: "Alert" };
const SIDE = { side: "from the side", front: "head-on", behind: "from behind" };
const height = (inches: number) => `${Math.floor(inches / 12)}'${Math.round(inches % 12)}"`;

/** The time where the RV will be then; the zone is named when it differs from the one at the start. */
export function passing(p: Pick<RoutePoint, "at" | "timezone">, startZone: string): string {
  const zone = p.timezone !== startZone;
  return new Date(p.at).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", timeZone: p.timezone, ...(zone ? { timeZoneName: "short" } : {}) });
}

/** Is it dark there then? Roughly: only used to pick the sun or the moon. */
const dark = (p: RoutePoint) => {
  const h = Number(new Date(p.at).toLocaleTimeString("en-GB", { hour: "2-digit", hour12: false, timeZone: p.timezone }).slice(0, 2));
  return h < 7 || h >= 20;
};

function Hazards({ items, short }: { items: RouteHazard[]; short?: boolean }) {
  const shown = short ? items.filter((h) => h.level > 0).slice(0, 2) : items;
  const more = items.filter((h) => h.level > 0).length - shown.length;
  return (
    <div className="trv-hazards">
      {shown.map((h, i) => (
        <div key={i} className={`wx-banner ${h.level === 2 ? "sev-critical" : h.level === 1 ? "sev-warning" : "sev-info"}`}>
          <span aria-hidden="true">⚠</span>
          <div className="grow">{h.text}
            {!short && h.instruction && <details className="small"><summary>What the weather service advises</summary><p className="instructions">{h.instruction}</p></details>}
          </div>
        </div>
      ))}
      {short && more > 0 && <p className="small"><Link to="/trips">{more} more on the Trips page</Link></p>}
    </div>
  );
}

function Point({ p, start, units }: { p: RoutePoint; start: string; units: Units }) {
  const w = p.weather;
  return (
    <li className={p.flags.length ? "flagged" : ""}>
      <span className="trv-pt-time">{passing(p, start)}</span>
      <span className="trv-pt-icon"><WeatherIcon condition={w?.condition} night={dark(p)} size={34} title={w?.condition ?? "No forecast"} /></span>
      <span className="trv-pt-name"><strong>{p.name}</strong>
        <span className="muted small">{distance(p.km, units)}{w ? ` · ${w.condition ?? ""}${w.rain_pct ? `, ${w.rain_pct}% rain` : ""}` : " · no forecast"}</span></span>
      <span className="trv-pt-temp">{deg(w?.temperature_c, units)}</span>
      <span className="trv-pt-wind small">{w ? <>Gusts {speed(w.gust_kph, units)}{p.wind_side && <span className="muted"> {SIDE[p.wind_side]}</span>}</> : ""}</span>
      <span className="trv-pt-flags">{p.flags.map((f) => <span key={f} className="trv-flag">{FLAG[f] ?? f}</span>)}</span>
    </li>
  );
}

const pad = (n: number) => String(n).padStart(2, "0");

function LeaveForm({ r, busy, onLeave, onReset }: { r: RouteReport; busy: boolean; onLeave: (iso: string) => void; onReset: () => void }) {
  const t = new Date(r.leave);
  const [value, setValue] = useState(`${pad(t.getHours())}:${pad(t.getMinutes())}`);
  const [y, m, d] = r.on.split("-").map(Number);
  const [hh, mm] = value.split(":").map(Number);
  return (
    <form className="trv-leave" onSubmit={(e) => { e.preventDefault(); onLeave(new Date(y, m - 1, d, hh, mm).toISOString()); }}>
      <label>Leaving at <input type="time" required value={value} onChange={(e) => setValue(e.target.value)} /></label>
      <button disabled={busy || !value}>Use this time</button>
      {r.basis === "chosen" && <button type="button" disabled={busy} onClick={onReset}>Back to automatic</button>}
    </form>
  );
}

const BASIS: Record<RouteReport["basis"], string> = {
  chosen: "", check_out: "The leaving time is the check-out time.", assumed: "The leaving time is a guess, change it if you know better.",
  now: "Counted as if you leave now.", on_road: "Counted from where the RV is now.",
};
const MISSING: Record<string, string> = {
  no_coordinates: "This stay has no place on the map yet. Find its address under Stays, then the route weather works.",
  no_position: "There is no GPS position for the RV, so the route can't be worked out.",
  no_weather: "Set the Weather module to Open-Meteo to get the weather along the route.",
};

/** Trips page: the weather along the drive to the next stay. */
export function RouteWeatherPanel({ units, canEdit }: { units: Units; canEdit: boolean }) {
  const q = useRouteWeather();
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [all, setAll] = useState(false);
  const v = q.data;
  if (!v || !v.trip || v.state === "off" || v.state === "later") return null;
  const r = v.report;

  const check = async (body: object = {}) => {
    setBusy(true);
    setError(null);
    try {
      qc.setQueryData<RouteWeather>(["trips", "route-weather"], await post("/api/trips/route-weather/check", body));
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const title = v.trip.travel_day ? `Today's drive to ${v.trip.name}` : `Drive to ${v.trip.name}`;
  if (!r)
    return (
      <div className="tile trv-route">
        <h2>{title}</h2>
        {MISSING[v.state] ? <p className="muted">{MISSING[v.state]}</p>
          : v.state === "pending" ? <p className="muted">{v.error ? `No route weather yet: ${v.error}` : "Working out the route and its weather…"}</p>
          : <p className="muted">On {dateShort(v.trip.on)}. RVCC checks the weather along the route by itself on the day. You can look at it now too.</p>}
        {canEdit && !MISSING[v.state] && <button disabled={busy} onClick={() => check()}>{busy ? "Checking…" : "Check the route weather now"}</button>}
        {error && <p className="error">{error}</p>}
      </div>
    );

  const start = r.points[0].timezone;
  const short = !all && r.points.length > 8;
  // Shortened: the start, the end and every place where something stands out, then evenly spaced ones.
  const step = Math.ceil(r.points.length / 6);
  const points = short ? r.points.filter((p, i) => i === r.points.length - 1 || i % step === 0 || p.flags.length > 0) : r.points;
  return (
    <div className={`tile trv-route lvl-${r.level}`}>
      <div className="row">
        <h2 className="grow">{title}</h2>
        {canEdit && <button disabled={busy} onClick={() => check()}>{busy ? "Checking…" : "Check again"}</button>}
      </div>
      <p>{!v.trip.travel_day && `${dateShort(r.on)}: `}{r.summary}</p>
      {r.old && <p className="trv-old">This report is from {ago(r.built_at)}. The forecast may have changed.</p>}
      {(error || v.error) && <p className="error">{error ?? `Could not be updated: ${v.error}`}</p>}
      <Hazards items={r.hazards} />
      {r.gaps.map((g) => <p key={g} className="wx-banner wx-unknown">{g}</p>)}
      {r.level === 0 && <p>{r.gaps.length ? "Nothing stands out in the part of the forecast there is." : "Nothing stands out in the forecast along the way."}</p>}
      <ol className="trv-points">{points.map((p) => <Point key={p.km} p={p} start={start} units={units} />)}</ol>
      {r.points.length > 8 && (short ? points.length < r.points.length : true) && (
        <button onClick={() => setAll(!all)}>{all ? "Show fewer places" : `Show all ${r.points.length} places`}</button>
      )}
      {canEdit && !r.on_road && <LeaveForm key={r.leave} r={r} busy={busy} onLeave={(leave_at) => check({ leave_at })} onReset={() => check({ reset: true })} />}
      <p className="muted small">
        {BASIS[r.basis]} Times are local to each place. Updated {ago(r.built_at)}.{!r.alerts_checked && " Official weather alerts are turned off in the Weather module."}
      </p>
      <p className={r.for_rv ? "muted small" : "wx-banner sev-warning"}>
        {r.for_rv
          ? `The route avoids low bridges and weight limits that OpenStreetMap knows about${r.height_in ? `, for ${height(r.height_in)}` : ""}. That map has gaps: follow the signs and your RV navigation.`
          : "No route for a vehicle this size was found, so this is a car route. Don't follow it with the RV, only use it for the weather."}
      </p>
    </div>
  );
}

/** Dashboard and wall display: a few lines on the trip map card, only on the travel day. */
export function RouteWeatherLines() {
  const v = useRouteWeather().data;
  const r = v?.report;
  if (!v?.trip?.travel_day || !r) return null;
  return (
    <div className="trv-route-lines">
      <p className="small"><Icon name="route" size={16} /> {r.summary}</p>
      <Hazards items={r.hazards} short />
      {r.level === 0 && <p className="muted small">{r.gaps.length ? "Parts of the forecast are missing." : "Nothing stands out in the forecast along the way."}</p>}
      {r.old && <p className="trv-old small">From {ago(r.built_at)}.</p>}
    </div>
  );
}
