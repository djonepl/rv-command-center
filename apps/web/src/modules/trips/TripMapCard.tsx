import { Link } from "react-router-dom";
import type { CardProps } from "../control_center/cards";
import { distance } from "../control_center/format";
import { useTripOverview } from "./data";
import { RouteWeatherLines } from "./RouteWeather";
import { TripMap } from "./TripMap";
import "./travel.css";

/** Dashboard and wall display card: the trip map with a one-line summary. */
export function TripMapCard({ units, kiosk }: CardProps) {
  const q = useTripOverview();
  const d = q.data;
  const last = d?.stops.length ? d.stops[d.stops.length - 1] : null;
  return (
    <section className="tile cc-card trip-card">
      <header className="cc-card-head"><h3><Link to="/trips">TRIP MAP</Link></h3></header>
      {!d ? <p className="muted cc-empty">{q.isError ? "Trip map unavailable." : "Loading…"}</p> : (
        <>
          <TripMap data={d} compact fitKey={kiosk ? "kiosk" : "card"} />
          <RouteWeatherLines />
          <p className="small">
            {d.totals.stops === 0 ? "No places logged yet." : `${d.totals.places} place${d.totals.places === 1 ? "" : "s"} · ${d.totals.nights} nights · ${distance(d.totals.distance_km, units)}`}
          </p>
          {last && !last.current && d.current && <p className="muted small">Last stop: {last.name}</p>}
          {d.planned[0] && <p className="muted small">Next: {d.planned.find((p) => p.phase === "upcoming")?.name ?? d.planned[0].name}</p>}
        </>
      )}
    </section>
  );
}
