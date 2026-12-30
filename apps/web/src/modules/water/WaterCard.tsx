import type { CSSProperties } from "react";
import { Link, NavLink } from "react-router-dom";
import { useModules } from "../../core/hooks";
import type { CardProps } from "../control_center/cards";
import { ago } from "../control_center/format";
import { useNow } from "../tbb_power/cards";
import { BASIS, flowText, fillLeft, fmt, lasted, STATUS, useWater } from "./data";
import { FillPanel } from "./FillPanel";
import type { WaterNow } from "./types";

/** A pipe with water moving through it, faster with more flow. Still when nothing runs, dashed when unknown. */
export function FlowPipe({ w }: { w: WaterNow }) {
  const known = w.flow_gpm !== null;
  const seconds = Math.min(3, Math.max(0.5, 2.4 / Math.max(0.3, w.flow_gpm ?? 0)));
  return (
    <div className={`w-pipe ${w.running ? "on" : known ? "off" : "unknown"}`} role="img" aria-label={flowText(w)} style={{ "--w-speed": `${seconds}s` } as CSSProperties}>
      <i />
    </div>
  );
}

export function MeterBadge({ w }: { w: WaterNow }) {
  const s = STATUS[w.status];
  return <span className={`badge w-badge w-${s.tone}`}>{s.label}</span>;
}

/** Flow now and the session it belongs to. */
export function LiveFlow({ w, now }: { w: WaterNow; now: number }) {
  const c = w.current, f = fmt(w.display);
  return (
    <>
      <div className="w-live">
        <span className="w-gpm"><strong>{f.flow(w.flow_gpm, false)}</strong> <span className="muted">{f.flowUnit}</span></span>
        <span className="w-live-text">
          <span>{flowText(w)}</span>
          {c && <span className="muted small">{BASIS[c.basis].mark}{f.vol(c.gallons)} in {c.start_known ? "" : "over "}{lasted((now - Date.parse(c.started_at)) / 1000)}</span>}
        </span>
      </div>
      <FlowPipe w={w} />
    </>
  );
}

export function WaterCard({ kiosk }: CardProps) {
  const q = useWater();
  const w = q.data;
  const now = useNow(w?.current ? 1000 : 15_000);
  const last = w?.last_session, f = fmt(w?.display);
  const est = (w?.totals?.today.estimated ?? 0) >= 0.005;
  return (
    <section className={`tile cc-card w-card ${kiosk ? "w-kiosk" : ""}`}>
      <header className="cc-card-head">
        <h3><Link to="/water">WATER USAGE</Link></h3>
        {w && (w.status === "online" ? <Link to="/water" className="cc-more" aria-label="Open Water usage">›</Link> : <MeterBadge w={w} />)}
      </header>
      {!w ? <p className="muted cc-empty">{q.isError ? "Water meter unavailable." : "Loading…"}</p> : (
        <>
          <LiveFlow w={w} now={now} />
          <div className="cc-stats">
            <div><span className="muted small">Today</span><strong>{est && "≈ "}{f.vol(w.totals?.today.gallons)}</strong></div>
            <div><span className="muted small">Yesterday</span><strong>{f.vol(w.totals?.yesterday.gallons)}</strong></div>
          </div>
          <p className="muted small w-foot">
            {w.fill ? `Filling the freshwater tank: ${f.vol(w.fill.gallons)} added, ${w.fill.target_reached ? (w.fill.phase === "over" ? "target reached, water still running" : "target reached") : `${fillLeft(w.fill, f)} to go`}` : last ? `Last: ${BASIS[last.basis].mark}${f.vol(last.gallons)} in ${lasted(last.duration_seconds)}, ${ago(last.ended_at, now)}` : w.tracking_since ? "No sessions yet." : "Waiting for the first reading."}
            {w.battery_low && <span className="notice"> · Meter battery {Math.round(w.battery_pct!)}%</span>}
          </p>
        </>
      )}
    </section>
  );
}

/** Links the two halves of water: what is in the tanks, and what came into the RV. */
export function WaterTabs() {
  const on = (id: string) => modules?.find((m) => m.id === id)?.enabled ?? false;
  const modules = useModules().data;
  if (!on("water") || !on("compass")) return null;
  return (
    <nav className="seg w-tabs" aria-label="Water">
      {[["/tanks", "Holding tanks"], ["/water", "Water usage"]].map(([to, label]) => <NavLink key={to} to={to} className={({ isActive }) => (isActive ? "on" : "")}>{label}</NavLink>)}
    </nav>
  );
}

/** One line of water usage for the Holding tanks page. */
export function WaterStrip() {
  const on = useModules().data?.find((m) => m.id === "water")?.enabled ?? false;
  const w = useWater(on).data;
  const now = useNow(w?.current ? 1000 : 15_000);
  if (!on || !w) return null;
  const f = fmt(w.display);
  return (
    <>
    <Link to="/water" className="tile w-strip">
      <div className="w-strip-live"><LiveFlow w={w} now={now} /></div>
      <div className="cc-stats">
        <div><span className="muted small">Water in today</span><strong>{f.vol(w.totals?.today.gallons)}</strong></div>
        <div><span className="muted small">This stay</span><strong>{f.vol(w.stay?.gallons)}</strong></div>
        <div><span className="muted small">Meter</span><strong className="w-status">{STATUS[w.status].label}</strong></div>
      </div>
    </Link>
    <FillPanel w={w} />
    </>
  );
}
