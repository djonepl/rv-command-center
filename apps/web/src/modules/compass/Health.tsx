import { since } from "../tbb_power/data";
import { useNow } from "../tbb_power/cards";
import { HEALTH_CLASS } from "./data";
import type { CompassNow } from "./types";

const LIVE_LABEL: Record<string, string> = {
  connected: "Live (WebSocket)", connecting: "Connecting live updates…", disconnected: "Polling (live updates down)", off: "Polling",
};

function show(v: unknown): string {
  if (v === null || v === undefined) return "—";
  if (typeof v === "boolean") return v ? "Yes" : "No";
  return String(v);
}

export function HealthBadge({ data }: { data: CompassNow }) {
  return <span className={`badge ${HEALTH_CLASS[data.health.status]}`} title={data.health.detail ?? undefined}>{data.health.label}</span>;
}

/** Compass connection status, from the integration's own health entities, with diagnostics folded away. */
export function HealthPanel({ data, open = false }: { data: CompassNow; open?: boolean }) {
  const now = useNow(5000);
  const h = data.health;
  const live = data.connection.live;
  const attrs = h.data_healthy_attributes;
  return (
    <div className="cp-health">
      <div className="row">
        <HealthBadge data={data} />
        <span className="small muted grow">{LIVE_LABEL[live.state] ?? live.state}{live.last_event_at ? ` · last change ${since(live.last_event_at, now)}` : ""}</span>
        {h.in_motion_lockout === true && <span className="badge ds-stale">In-motion lockout</span>}
      </div>
      {h.detail && <p className="small notice">{h.detail}</p>}
      {data.require_healthy_gateway && h.status !== "healthy" && h.status !== "not_configured" && (
        <p className="small muted">Controls are paused until the gateway is healthy again.</p>
      )}
      <details className="tbb-diag" open={open}>
        <summary className="small">Gateway diagnostics</summary>
        <div className="cc-stats">
          {Object.entries(h.values).map(([role, v]) => (
            <div key={role} title={v.entity_id ?? "not set"}>
              <span className="muted small">{v.label}</span>
              <strong className={v.available ? "" : "muted"}>{v.entity_id ? (v.available ? show(v.value) : v.found ? "Unavailable" : "Not found") : "Not set"}</strong>
            </div>
          ))}
          {Object.entries(attrs).map(([k, v]) => (
            <div key={k}><span className="muted small">{k.replace(/_/g, " ")}</span><strong>{show(v)}{k === "last_event_age_seconds" && v != null ? " s" : ""}</strong></div>
          ))}
          <div><span className="muted small">Home Assistant</span><strong>{data.connection.state}</strong></div>
        </div>
        {live.last_error && live.state !== "connected" && <p className="small muted">Live updates: {live.last_error}</p>}
        <p className="small muted">Status comes from the OneControl integration's health entities. An unchanged reading is not treated as stale.</p>
      </details>
    </div>
  );
}
