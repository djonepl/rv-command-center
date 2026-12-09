import { useAlerts } from "./data";
import { ago } from "./format";

export function AlertsPage() {
  const q = useAlerts(true, true);
  const alerts = q.data ?? [];
  return (
    <section className="tile list">
      {q.isLoading && <p className="muted">Loading…</p>}
      {!q.isLoading && alerts.length === 0 && <p className="muted">No alerts yet.</p>}
      {alerts.map((a) => (
        <div key={a.id} className={`list-item cc-alert sev-${a.severity} ${a.cleared_at ? "cleared" : ""}`}>
          <div className="row">
            <strong className="grow">{a.title}</strong>
            <span className="badge">{a.cleared_at ? "Cleared" : a.acknowledged_at ? "Seen" : a.severity}</span>
          </div>
          {a.detail && <p className="small">{a.detail}</p>}
          <p className="muted small">
            Raised {ago(a.raised_at)}{a.cleared_at ? ` · cleared ${ago(a.cleared_at)}` : ""}
            {a.acknowledged_at ? ` · seen ${ago(a.acknowledged_at)}` : ""}
          </p>
        </div>
      ))}
    </section>
  );
}
