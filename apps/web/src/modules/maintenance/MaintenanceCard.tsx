import { Link } from "react-router-dom";
import type { CardProps } from "../control_center/cards";
import { dateShort } from "../control_center/format";
import { useMaintenance } from "./data";

/** Dashboard and wall display card: what is overdue or due soon, else the next item coming up. */
export function MaintenanceCard({ kiosk }: CardProps) {
  const q = useMaintenance();
  const d = q.data;
  const max = kiosk ? 4 : 5;
  const worst = d?.counts.overdue ? "critical" : d?.counts.due_soon ? "warning" : "ok";
  return (
    <section className={`tile cc-card maint-card ${worst !== "ok" ? `cc-alerts-card lvl-${worst}` : ""}`}>
      <header className="cc-card-head"><h3><Link to="/maintenance">MAINTENANCE</Link></h3></header>
      {!d ? <p className="muted cc-empty">{q.isError ? "Maintenance unavailable." : "Loading…"}</p>
        : d.vehicles.length === 0 ? <p className="muted cc-empty">No vehicles yet. <Link to="/maintenance">Add one</Link></p>
        : d.attention.length === 0 ? (
          <>
            <div className="cc-mid lvl-ok">All up to date</div>
            {d.next[0] && <p className="muted small">Next: {d.next[0].item} ({d.next[0].vehicle}){d.next[0].estimated_on ? `, around ${dateShort(d.next[0].estimated_on)}` : ""}</p>}
            {d.counts.unknown > 0 && <p className="muted small">{d.counts.unknown} item{d.counts.unknown === 1 ? " needs" : "s need"} a last-done date.</p>}
          </>
        ) : (
          <ul className="cc-alert-list">
            {d.attention.slice(0, max).map((r) => (
              <li key={r.item_id} className={`cc-alert ${r.status === "overdue" ? "sev-critical" : "sev-warning"}`}>
                <div className="grow"><strong>{r.item}</strong> · {r.vehicle}<br /><span className="small">{r.detail}</span></div>
              </li>
            ))}
            {d.attention.length > max && <li className="muted small">+{d.attention.length - max} more</li>}
          </ul>
        )}
    </section>
  );
}
