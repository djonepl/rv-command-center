import { Link } from "react-router-dom";
import type { CardProps } from "../control_center/cards";
import { ago } from "../control_center/format";
import { TankGraphic } from "./TankGraphic";
import { day, lb, pct, SPARE_LABEL, SPARE_LEVEL, SPARE_PERCENT, systemLabel, usePropane } from "./data";
import type { SpareNow, TankNow } from "./types";

/**
 * Only what needs attention: a low sensor battery, a weak reading or a sensor that stopped reporting.
 * Everything else (temperature, quality, battery when fine) lives on the Propane page.
 */
function tankIssues(t: TankNow): { text: string; lvl: string }[] {
  const out: { text: string; lvl: string }[] = [];
  if (t.availability !== "ok") {
    const what = t.availability === "stale" ? "No update" : t.availability === "not_found" ? "Sensor not found" : "Offline";
    out.push({ text: `${what}${t.reported_at ? ` · ${ago(t.reported_at)}` : ""}`, lvl: t.availability === "stale" ? "warning" : "offline" });
  }
  if (t.battery_status && t.battery_status !== "normal") out.push({ text: `Battery ${pct(t.battery_pct)}`, lvl: t.battery_status });
  if (t.quality_status === "warning") out.push({ text: `Weak reading (${pct(t.quality_pct)})`, lvl: "warning" });
  return out;
}

function TankRow({ t, kiosk }: { t: TankNow; kiosk?: boolean }) {
  const lvl = t.level_status === "normal" ? "ok" : t.level_status;
  const bar = t.is_current ? t.level_status : "offline";
  const issues = tankIssues(t);
  return (
    <Link to={`/propane?tank=${t.key}`} className={`pt-row lvl-${lvl}`} aria-label={`${t.name}: ${pct(t.percent)}. Open details`}>
      <TankGraphic percent={t.percent} status={bar} stale={!t.is_current} size={kiosk ? 0.42 : 0.36} />
      <span className="pt-row-name" title={t.name}>{t.location}</span>
      <span className="pt-row-main">
        <span className={`bar pt-bar pt-${bar}`}><i style={{ width: `${t.percent ?? 0}%` }} /></span>
        <span className="pt-row-sub small">
          <span title="Estimated from the fill percentage and rated capacity">{t.remaining_lb == null ? "—" : `${t.remaining_lb.toFixed(1)} / ${t.capacity_lb} lb`}</span>
          {issues.map((i) => <span key={i.text} className={`pt-issue lvl-${i.lvl}`}>{i.text}</span>)}
        </span>
      </span>
      <strong className="pt-row-pct">{pct(t.percent)}</strong>
    </Link>
  );
}

/** A spare has no sensor: its state in words, no percentage. */
function SpareRow({ t }: { t: SpareNow }) {
  return (
    <Link to="/propane" className="pt-row pt-row-spare" aria-label={`${t.name}: ${SPARE_LABEL(t.state)}. Open details`}>
      <TankGraphic percent={t.state && SPARE_PERCENT[t.state]} status={SPARE_LEVEL(t.state)} size={0.24} label={SPARE_LABEL(t.state)} />
      <span className="pt-row-name" title={t.name}>{t.location}</span>
      <span className="pt-row-sub small">{t.capacity_lb} lb{t.last_refill && ` · filled ${day(t.last_refill)}`}</span>
      <strong className={`pt-spare-state ${t.state === "empty" ? "lvl-warning" : ""}`}>{SPARE_LABEL(t.state)}</strong>
    </Link>
  );
}

/** Dashboard and wall display card: one compact row per tank, then the combined total in one line. */
export function PropaneCard({ kiosk }: CardProps) {
  const q = usePropane();
  const d = q.data;
  const c = d?.combined;
  const alerting = c && (c.status === "warning" || c.status === "critical");
  return (
    <section className={`tile cc-card pt-card ${alerting ? `cc-alerts-card lvl-${c!.status}` : ""}`}>
      <header className="cc-card-head">
        <h3><Link to="/propane">PROPANE</Link></h3>
        {c && <span className={`badge pt-badge pt-${c.status}`}>{systemLabel(c.status, c.complete, c.stale)}</span>}
      </header>
      {!d ? <p className="muted cc-empty">{q.isError ? "Propane unavailable." : "Loading…"}</p>
        : d.tanks.length === 0 ? <p className="muted cc-empty">No tanks set up. An admin can add them under Modules › Propane.</p> : (
          <>
            <div className="pt-rows">{d.tanks.map((t) => <TankRow key={t.key} t={t} kiosk={kiosk} />)}</div>
            <Link to="/propane" className="pt-sum">
              <span className={`pt-sum-pct lvl-${c!.status === "normal" ? "ok" : c!.status}`}>{c!.percent == null ? "—" : `${Math.round(c!.percent)}%`}</span>
              <span className="pt-sum-text small">
                {c!.complete ? lb(c!.remaining_lb) : c!.remaining_lb == null ? "No reading" : `At least ${lb(c!.remaining_lb)}`} of {c!.capacity_lb} lb total
                {d.estimate.days_remaining != null && <span className="muted"> · about {Math.round(d.estimate.days_remaining)} days left</span>}
                {!c!.complete && <span className="notice"> · no reading from {c!.missing.join(", ")}</span>}
              </span>
            </Link>
            {d.spares.map((t) => <SpareRow key={t.key} t={t} />)}
          </>
        )}
    </section>
  );
}
