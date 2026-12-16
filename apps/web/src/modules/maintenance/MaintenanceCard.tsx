import { Link } from "react-router-dom";
import { Icon } from "../../core/Icon";
import type { CardProps } from "../control_center/cards";
import { dateShort } from "../control_center/format";
import { useMaintenance } from "./data";
import type { Reminder } from "./types";

/** "12 days late", "in 5 days", "300 mi left": the most useful one-liner for a reminder. */
function when(r: Reminder): string {
  if (r.days_left !== null) {
    const d = r.days_left;
    if (d < 0) return `${-d} day${d === -1 ? "" : "s"} late`;
    if (d === 0) return "today";
    return `in ${d} day${d === 1 ? "" : "s"}`;
  }
  if (r.distance_left !== null) {
    const u = r.distance_unit ?? "";
    return r.distance_left < 0 ? `${Math.abs(Math.round(r.distance_left)).toLocaleString()} ${u} over` : `${Math.round(r.distance_left).toLocaleString()} ${u} left`;
  }
  if (r.hours_left !== null) return r.hours_left < 0 ? `${Math.abs(Math.round(r.hours_left))} h over` : `${Math.round(r.hours_left)} h left`;
  return r.detail;
}

/**
 * Dashboard and wall display card: a service schedule rather than a list of warnings. What is
 * overdue or due soon comes first with a small status tag; otherwise the next item coming up.
 */
export function MaintenanceCard({ kiosk }: CardProps) {
  const q = useMaintenance();
  const d = q.data;
  const max = kiosk ? 4 : 5;
  return (
    <section className="tile cc-card maint-card">
      <header className="cc-card-head">
        <h3><Link to="/maintenance">MAINTENANCE</Link></h3>
        {d && (d.counts.overdue > 0 || d.counts.due_soon > 0) && (
          <span className="mt-counts small">
            {d.counts.overdue > 0 && <span className="mt-tag overdue">{d.counts.overdue} overdue</span>}
            {d.counts.due_soon > 0 && <span className="mt-tag due_soon">{d.counts.due_soon} due soon</span>}
          </span>
        )}
      </header>
      {!d ? <p className="muted cc-empty">{q.isError ? "Maintenance unavailable." : "Loading…"}</p>
        : d.vehicles.length === 0 && !d.general?.items.length ? <p className="muted cc-empty">Nothing scheduled yet. <Link to="/maintenance">Add a vehicle or reminder</Link></p>
        : (
          <>
            {d.attention.length === 0 && (
              <div className="mt-ok"><Icon name="wrench" size={20} /><span>Everything is up to date</span></div>
            )}
            <ul className="mt-list">
              {(d.attention.length ? d.attention : d.next).slice(0, d.attention.length ? max : 3).map((r) => (
                <li key={r.item_id} className={`mt-row ${r.status}`}>
                  <span className="mt-bar" aria-hidden="true" />
                  <div className="grow">
                    <div className="mt-item">{r.item}</div>
                    <div className="muted small">{[r.general ? null : r.vehicle, r.due_on || r.estimated_on ? dateShort((r.due_on ?? r.estimated_on)!) : null].filter(Boolean).join(" · ")}</div>
                  </div>
                  <span className={`mt-when ${r.status}`}>{when(r)}</span>
                </li>
              ))}
            </ul>
            {d.attention.length > max && <Link className="small" to="/maintenance">+{d.attention.length - max} more</Link>}
            {d.counts.unknown > 0 && <p className="muted small">{d.counts.unknown} item{d.counts.unknown === 1 ? " needs" : "s need"} a last-done date.</p>}
          </>
        )}
    </section>
  );
}
