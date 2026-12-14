import { Link } from "react-router-dom";
import type { CardProps } from "../control_center/cards";
import { ago, temp } from "../control_center/format";
import { TankGraphic } from "./TankGraphic";
import { lb, pct, systemLabel, usePropane } from "./data";
import type { TankNow } from "./types";

const AVAIL: Record<TankNow["availability"], string> = { ok: "Online", stale: "Stale", unavailable: "Unavailable", not_found: "Not found" };

function TankColumn({ t, units, kiosk }: { t: TankNow } & CardProps) {
  return (
    <Link to={`/propane?tank=${t.key}`} className={`pt-tank lvl-${t.level_status === "normal" ? "ok" : t.level_status}`} aria-label={`${t.name} details`}>
      <div className="pt-loc">{t.location}</div>
      <TankGraphic percent={t.percent} status={t.is_current ? t.level_status : "offline"} stale={!t.is_current} size={kiosk ? 1.05 : 0.9} />
      <strong className="pt-pct">{pct(t.percent)}</strong>
      <span className="small nowrap" title="Estimated from the fill percentage and rated capacity">{t.remaining_lb == null ? "—" : `≈ ${t.remaining_lb.toFixed(1)} / ${t.capacity_lb} lb`}</span>
      <ul className="pt-meta small">
        <li className={t.battery_status && t.battery_status !== "normal" ? `lvl-${t.battery_status}` : ""} title="Sensor battery">Battery {pct(t.battery_pct)}</li>
        <li title="Tank temperature">Temp {temp(t.temp_c, units)}</li>
        <li className={t.quality_status === "warning" ? "lvl-warning" : ""} title="Ultrasonic reading quality (not signal strength)">Quality {pct(t.quality_pct)}</li>
        <li className={`pt-avail av-${t.availability}`} title={t.reported_at ? `Last report ${new Date(t.reported_at).toLocaleString()}` : undefined}>
          ● {AVAIL[t.availability]}{t.reported_at ? <span className="nowrap"> · {ago(t.reported_at)}</span> : ""}
        </li>
      </ul>
    </Link>
  );
}

/** Dashboard and wall display card: two tanks side by side, then the combined total. */
export function PropaneCard({ units, kiosk }: CardProps) {
  const q = usePropane();
  const d = q.data;
  const c = d?.combined;
  const lvl = c ? (c.status === "normal" ? "ok" : c.status) : "ok";
  return (
    <section className={`tile cc-card pt-card ${c && (c.status === "warning" || c.status === "critical") ? `cc-alerts-card lvl-${c.status}` : ""}`}>
      <header className="cc-card-head">
        <h3><Link to="/propane">PROPANE</Link></h3>
        {c && <span className={`badge pt-badge pt-${c.status}`}>{systemLabel(c.status, c.complete, c.stale)}</span>}
      </header>
      {!d ? <p className="muted cc-empty">{q.isError ? "Propane unavailable." : "Loading…"}</p>
        : d.tanks.length === 0 ? <p className="muted cc-empty">No tanks set up. An admin can add them under Modules › Propane.</p> : (
          <>
            <div className="pt-tanks">{d.tanks.map((t) => <TankColumn key={t.key} t={t} units={units} kiosk={kiosk} />)}</div>
            <Link to="/propane" className={`pt-total lvl-${lvl}`}>
              <div className="row">
                <span className="cc-big">{c!.percent == null ? "—" : `${Math.round(c!.percent)}%`}</span>
                <span className="grow small">
                  {c!.complete ? lb(c!.remaining_lb) : c!.remaining_lb == null ? "No reading" : `At least ${lb(c!.remaining_lb)}`} of {c!.capacity_lb} lb
                  <span className="muted"> (estimate)</span>
                  {!c!.complete && <><br /><span className="notice">Incomplete: no reading from {c!.missing.join(", ")}</span></>}
                </span>
              </div>
              <div className={`bar pt-bar pt-${c!.status}`}><i style={{ width: `${c!.percent ?? 0}%` }} /></div>
              {d.estimate.days_remaining != null && (
                <p className="muted small">About {Math.round(d.estimate.days_remaining)} days left at {d.estimate.avg_lb_per_day!.toFixed(1)} lb/day</p>
              )}
            </Link>
          </>
        )}
    </section>
  );
}
