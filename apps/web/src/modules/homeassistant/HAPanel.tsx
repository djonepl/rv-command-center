import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { errorMessage, post } from "../../core/api";
import { ago } from "../control_center/format";
import { STATE_LABEL, useHAEntities, useHAStatus } from "./data";

/** Shown under the Home Assistant module's settings: connection health and the entity browser. */
export function HAPanel() {
  const status = useHAStatus();
  const qc = useQueryClient();
  const [filter, setFilter] = useState({ q: "", domain: "", device_class: "", unit: "" });
  const entities = useHAEntities(filter);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const s = status.data;

  const discover = async () => {
    setBusy(true);
    setMsg(null);
    try {
      const r = await post<{ entity_count: number }>("/api/homeassistant/discover");
      setMsg(`Found ${r.entity_count} entities.`);
      qc.invalidateQueries({ queryKey: ["homeassistant"] });
      qc.invalidateQueries({ queryKey: ["propane"] });
    } catch (err) {
      setMsg(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };
  const copy = (id: string) => {
    navigator.clipboard?.writeText(id);
    setMsg(`Copied ${id}`);
  };
  const d = entities.data;

  return (
    <div className="ha-panel">
      <h3>CONNECTION</h3>
      {s && (
        <div className="cc-stats">
          <div><span className="muted small">Status</span><strong className={s.state === "connected" ? "good" : s.state === "error" ? "error" : "notice"}>{STATE_LABEL[s.state]}</strong></div>
          <div><span className="muted small">Last successful read</span><strong>{s.last_success_at ? ago(s.last_success_at) : "never"}</strong></div>
          <div><span className="muted small">Entities</span><strong>{s.entity_count}</strong></div>
          <div><span className="muted small">Home Assistant</span><strong>{s.location_name ?? "—"} {s.ha_version ?? ""}</strong></div>
        </div>
      )}
      {s?.last_error && <p className="small error">Last error{s.last_error_at ? ` (${ago(s.last_error_at)})` : ""}: {s.last_error}{s.consecutive_failures > 1 ? ` · ${s.consecutive_failures} failures in a row, retrying` : ""}</p>}
      <p className="muted small">The token is stored on the RV server only. It is never sent to browsers or written to logs. Everything is read every {s?.poll_seconds ?? 30} s{s?.watched_entities ? `, and the ${s.watched_entities} entities live screens watch every ${s.fast_poll_seconds} s` : ""}; screens get the cached values.</p>

      <h3>ENTITIES</h3>
      <div className="row ha-filters">
        <input className="grow" placeholder="Search name or entity id" value={filter.q} onChange={(e) => setFilter({ ...filter, q: e.target.value })} aria-label="Search entities" />
        <select value={filter.domain} onChange={(e) => setFilter({ ...filter, domain: e.target.value })} aria-label="Domain">
          <option value="">All domains</option>{d?.domains.map((x) => <option key={x}>{x}</option>)}
        </select>
        <select value={filter.device_class} onChange={(e) => setFilter({ ...filter, device_class: e.target.value })} aria-label="Device class">
          <option value="">All device classes</option>{d?.device_classes.map((x) => <option key={x}>{x}</option>)}
        </select>
        <select value={filter.unit} onChange={(e) => setFilter({ ...filter, unit: e.target.value })} aria-label="Unit">
          <option value="">All units</option>{d?.units.map((x) => <option key={x}>{x}</option>)}
        </select>
        <button type="button" onClick={discover} disabled={busy}>{busy ? "Discovering…" : "Discover entities"}</button>
      </div>
      {msg && <p className="small">{msg}</p>}
      {d && (
        <>
          <p className="muted small">{d.total === 0 ? "No entities yet. Enter the address and token, save, then Discover entities." : `${d.total} entities${d.total > d.items.length ? `, showing ${d.items.length}` : ""}. Tap an entity id to copy it.`}</p>
          <div className="ha-table-wrap">
            <table className="pt-table small">
              <thead><tr><th>Entity</th><th>State</th><th>Class</th><th>Updated</th></tr></thead>
              <tbody>
                {d.items.map((e) => (
                  <tr key={e.entity_id} className={e.available ? "" : "muted"}>
                    <td><button type="button" className="linkish" onClick={() => copy(e.entity_id)}><code>{e.entity_id}</code></button><br /><span className="muted">{e.name}</span></td>
                    <td>{e.state}{e.unit ? ` ${e.unit}` : ""}</td>
                    <td>{e.device_class ?? ""}</td>
                    <td>{ago(e.last_reported ?? e.last_updated)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}
