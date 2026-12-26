import { Link } from "react-router-dom";
import { since } from "../tbb_power/data";
import { TankGauge } from "./TankGauge";
import { TANK_TYPE_LABEL, levelLabel, pctText } from "./data";
import type { DeviceNow } from "./types";

/** One tank: graphic, big percentage, how full in words, warnings and (only when configured) estimated gallons. */
export function TankColumn({ d, size = 1, now, to }: { d: DeviceNow; size?: number; now: number; to?: string }) {
  const warn = levelLabel(d);
  const body = (
    <>
      <div className="tk-name" title={d.entity_id}>{d.name}</div>
      <TankGauge percent={d.value} type={d.tank_type} severity={d.severity} size={size}
        label={`${d.name}: ${d.available ? d.fill_label ?? pctText(d.value) : "no reading"}`} />
      <strong className="tk-pct">{d.available ? pctText(d.value) : "—"}</strong>
      {/* The badge already says it when both read the same ("Empty"). */}
      {(!d.available || d.fill_label !== warn) && <span className="small">{d.available ? d.fill_label : d.found ? "Unavailable" : "Not found"}</span>}
      {warn && <span className={`badge tk-warn sev-${d.severity}`}>{d.severity === "critical" ? "⚠ " : ""}{warn}</span>}
      {d.valve_open && <span className="badge tk-open" title="The valve is marked as left open">Left open</span>}
      {d.estimated_gal != null && <span className="small muted" title="Estimated from a stepped sensor and the capacity you entered">≈ {d.estimated_gal} of {d.capacity_gal} gal (est.)</span>}
      <span className={`small tk-avail ${d.available ? "good" : "notice"}`} title={d.reported_at ? `Last report ${new Date(d.reported_at).toLocaleString()}` : undefined}>
        ● {d.available ? "Live" : "No data"}{!d.available && d.reported_at ? ` · ${since(d.reported_at, now)}` : ""}
      </span>
    </>
  );
  return to ? <Link to={to} className={`tk-col tk-col-${d.tank_type}`} aria-label={`${d.name} details`}>{body}</Link>
    : <div className={`tk-col tk-col-${d.tank_type}`}>{body}</div>;
}

export function TankRow({ tanks, size, now, link = false }: { tanks: DeviceNow[]; size?: number; now: number; link?: boolean }) {
  return (
    <div className="tk-row">
      {tanks.map((t) => <TankColumn key={t.key} d={t} size={size} now={now} to={link ? `/tanks#${t.key}` : undefined} />)}
    </div>
  );
}

export const tankTypeLabel = (d: DeviceNow) => TANK_TYPE_LABEL[d.tank_type ?? ""] ?? "";
