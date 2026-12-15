import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, put } from "../../core/api";

interface Cam { key: string; entity_id: string; name: string; enabled: boolean; dashboard: boolean; order: number; low_battery_alert: boolean; floorplan: { x: number; y: number } | null }
interface Found { entity_id: string; name: string | null; domain: string; state: string | null; brand: string | null }

const keyFor = (eid: string) => eid.split(".", 1)[1]?.toLowerCase().replace(/[^a-z0-9_-]/g, "_").slice(0, 32) || "camera";

/** The camera list: names, entity mapping, what counts on the dashboard; add Blink cameras Home Assistant has. */
export function CameraListSettings() {
  const qc = useQueryClient();
  const settings = useQuery<{ values: { cameras: Cam[] } }>({ queryKey: ["module-settings", "cameras"], queryFn: () => api("/api/modules/cameras/settings") });
  const found = useQuery<{ entities: Found[] }>({ queryKey: ["cameras", "discovered"], queryFn: () => api("/api/cameras/discovered") });
  const [draft, setDraft] = useState<Cam[] | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const list = draft ?? settings.data?.values.cameras ?? [];
  const set = (next: Cam[]) => { setDraft(next); setMsg(null); };
  const edit = (i: number, patch: Partial<Cam>) => set(list.map((c, j) => (j === i ? { ...c, ...patch } : c)));
  const save = async () => {
    try {
      const r = await put<{ values: { cameras: Cam[] } }>("/api/modules/cameras/settings", { cameras: list });
      qc.setQueryData(["module-settings", "cameras"], r);
      qc.invalidateQueries({ queryKey: ["cameras"] });
      setDraft(null);
      setMsg("Saved.");
    } catch (err) {
      setMsg(errorMessage(err));
    }
  };
  const mapped = new Set(list.map((c) => c.entity_id));
  const cams = (found.data?.entities ?? []).filter((e) => e.domain === "camera" && !mapped.has(e.entity_id));
  const panels = (found.data?.entities ?? []).filter((e) => e.domain === "alarm_control_panel");
  return (
    <div className="settings">
      <h4>Cameras</h4>
      <p className="muted small">Each camera's Home Assistant entity. Turn one off to hide it; "Dashboard" decides whether it counts on the dashboard card.</p>
      {list.map((c, i) => (
        <div key={i} className="row cam-edit">
          <input aria-label="Name" value={c.name} maxLength={60} onChange={(e) => edit(i, { name: e.target.value })} />
          <input aria-label="Entity" className="mono grow" value={c.entity_id} onChange={(e) => edit(i, { entity_id: e.target.value })} />
          <input aria-label="Order" type="number" value={c.order} style={{ width: 80 }} onChange={(e) => edit(i, { order: Number(e.target.value) })} />
          <label className="check small"><input type="checkbox" checked={c.enabled} onChange={(e) => edit(i, { enabled: e.target.checked })} /> On</label>
          <label className="check small"><input type="checkbox" checked={c.dashboard} onChange={(e) => edit(i, { dashboard: e.target.checked })} /> Dashboard</label>
          <label className="check small"><input type="checkbox" checked={c.low_battery_alert} onChange={(e) => edit(i, { low_battery_alert: e.target.checked })} /> Battery alert</label>
          <button type="button" aria-label={`Remove ${c.name}`} onClick={() => set(list.filter((_, j) => j !== i))}>✕</button>
        </div>
      ))}
      <div className="row"><button type="button" className="primary" disabled={draft === null} onClick={save}>Save cameras</button>{msg && <span className="small">{msg}</span>}</div>
      <details>
        <summary>Cameras in Home Assistant not listed above ({cams.length})</summary>
        {cams.length === 0 ? <p className="muted small">None.</p> : (
          <ul className="cc-sensors">
            {cams.map((e) => (
              <li key={e.entity_id} className="row">
                <span className="grow">{e.name ?? e.entity_id}<br /><span className="muted small mono">{e.entity_id}{e.brand ? ` · ${e.brand}` : ""}</span></span>
                <button type="button" onClick={() => set([...list, { key: keyFor(e.entity_id), entity_id: e.entity_id, name: (e.name ?? keyFor(e.entity_id)).slice(0, 60), enabled: true, dashboard: true, order: 100, low_battery_alert: true, floorplan: null }])}>Add</button>
              </li>
            ))}
          </ul>
        )}
      </details>
      {panels.length > 0 && <p className="muted small">Alarm panels in Home Assistant: {panels.map((p) => p.entity_id).join(", ")}. Enter the Sync Module's above.</p>}
    </div>
  );
}
