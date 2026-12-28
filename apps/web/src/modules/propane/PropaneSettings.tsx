import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, put } from "../../core/api";
import { useHAEntities } from "../homeassistant/data";

interface Tank {
  key: string; location: string; name: string; capacity_lb: number; enabled: boolean;
  percent_entity: string | null; height_entity: string | null; temperature_entity: string | null;
  battery_entity: string | null; quality_entity: string | null;
}
type Spare = Pick<Tank, "key" | "location" | "name" | "capacity_lb" | "enabled">;
type Values = Record<string, unknown> & { tanks: Tank[]; spares: Spare[] };

const ENTITY_FIELDS: { key: keyof Tank; label: string; hint: string }[] = [
  { key: "percent_entity", label: "Fill percentage", hint: "Home Assistant template sensor (preferred source)" },
  { key: "height_entity", label: "Liquid height", hint: "Mopeka tank level" },
  { key: "temperature_entity", label: "Temperature", hint: "" },
  { key: "battery_entity", label: "Battery", hint: "" },
  { key: "quality_entity", label: "Reading quality", hint: "" },
];

const NUMBERS: { key: string; label: string; step?: string }[] = [
  { key: "low_pct", label: "Low propane (%)" },
  { key: "critical_pct", label: "Critical propane (%)" },
  { key: "rearm_pct", label: "After a critical alert, alert again only once refilled to (%)" },
  { key: "battery_low_pct", label: "Low sensor battery (%)" },
  { key: "battery_critical_pct", label: "Critical sensor battery (%)" },
  { key: "quality_poor_pct", label: "Poor reading quality below (%)" },
  { key: "stale_minutes", label: "Stale after (minutes without a report)" },
];
const HISTORY: { key: string; label: string; step?: string }[] = [
  { key: "sample_minutes", label: "Store a reading every (minutes)" },
  { key: "keep_days", label: "Keep history (days)" },
  { key: "refill_min_pct", label: "Count as a refill when the level rises by (%)" },
  { key: "forecast_min_days", label: "Forecast only after (days of readings)" },
  { key: "full_height_in", label: "Full tank liquid height (in), for the fallback", step: "any" },
];

const blankTank = (n: number): Tank => ({
  key: `tank${n}`, location: `T${n}`, name: `Tank ${n}`, capacity_lb: 30, enabled: true,
  percent_entity: null, height_entity: null, temperature_entity: null, battery_entity: null, quality_entity: null,
});

/** A new spare under an id no other spare uses: its state and refills are kept under it. */
const blankSpare = (have: Spare[]): Spare => {
  let n = have.length + 1;
  while (have.some((t) => t.key === `spare${n}`)) n += 1;
  return { key: `spare${n}`, location: "Spare", name: `Spare tank ${n}`, capacity_lb: 20, enabled: true };
};

/** Propane module settings: tanks with their Home Assistant entities, thresholds and history options. */
export function PropaneSettings() {
  const qc = useQueryClient();
  const settings = useQuery<{ values: Values }>({ queryKey: ["module-settings", "propane"], queryFn: () => api("/api/modules/propane/settings") });
  const sensors = useHAEntities({ q: "", domain: "sensor", device_class: "", unit: "", limit: 5000 });
  const [draft, setDraft] = useState<Values | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  useEffect(() => {
    if (settings.data && !draft) setDraft(structuredClone(settings.data.values));
  }, [settings.data, draft]);
  const save = useMutation({
    mutationFn: () => put<{ values: Values }>("/api/modules/propane/settings", draft),
    onSuccess: (data) => {
      qc.setQueryData(["module-settings", "propane"], data);
      setDraft(structuredClone(data.values));
      setMsg("Saved.");
      qc.invalidateQueries({ queryKey: ["propane"] });
    },
    onError: (err) => setMsg(errorMessage(err)),
  });
  if (!draft) return <p className="muted">Loading settings…</p>;

  const byId = new Map((sensors.data?.items ?? []).map((e) => [e.entity_id, e]));
  const setTank = (i: number, patch: Partial<Tank>) => setDraft({ ...draft, tanks: draft.tanks.map((t, j) => (j === i ? { ...t, ...patch } : t)) });
  const setSpare = (i: number, patch: Partial<Spare>) => setDraft({ ...draft, spares: draft.spares.map((t, j) => (j === i ? { ...t, ...patch } : t)) });
  const num = (key: string, label: string, step?: string) => (
    <label key={key} className="field">
      <span>{label}</span>
      <input type="number" step={step ?? "1"} value={String(draft[key] ?? "")} onChange={(e) => setDraft({ ...draft, [key]: e.target.value === "" ? null : Number(e.target.value) })} />
    </label>
  );

  return (
    <form className="settings" onSubmit={(e) => { e.preventDefault(); setMsg(null); save.mutate(); }}>
      <datalist id="ha-sensors">
        {(sensors.data?.items ?? []).map((e) => <option key={e.entity_id} value={e.entity_id}>{e.name}</option>)}
      </datalist>
      <label className="check">
        <input type="checkbox" checked={Boolean(draft.alerts)} onChange={(e) => setDraft({ ...draft, alerts: e.target.checked })} />
        <span>Raise alerts</span>
      </label>
      <label className="field">
        <span>When a sensor stops reporting</span>
        <select value={String(draft.sensor_alert_level ?? "info")} onChange={(e) => setDraft({ ...draft, sensor_alert_level: e.target.value })}>
          <option value="info">Info: show it in Alerts, don't announce it</option>
          <option value="warning">Warning: an alert (announced on speakers that take warnings)</option>
          <option value="off">Nothing: only the tank card shows it as stale</option>
        </select>
        <small className="muted">Mopeka sensors report rarely while the level holds steady, so "Stale after" should be generous (default 120 minutes).</small>
      </label>

      <h3>TANKS ({draft.tanks.length})</h3>
      {draft.tanks.map((t, i) => (
        <fieldset key={i} className="pt-tank-edit">
          <legend>{t.name || `Tank ${i + 1}`}</legend>
          <div className="pt-form-grid">
            <label className="field"><span>Location label</span><input value={t.location} maxLength={12} onChange={(e) => setTank(i, { location: e.target.value })} /></label>
            <label className="field"><span>Display name</span><input value={t.name} maxLength={60} onChange={(e) => setTank(i, { name: e.target.value })} /></label>
            <label className="field"><span>Capacity (lb)</span><input type="number" step="any" value={t.capacity_lb} onChange={(e) => setTank(i, { capacity_lb: Number(e.target.value) })} /></label>
            <label className="field"><span>Short id (history is kept under it)</span><input value={t.key} maxLength={24} pattern="[a-z0-9_\-]+" onChange={(e) => setTank(i, { key: e.target.value })} /></label>
          </div>
          {ENTITY_FIELDS.map((f) => {
            const value = (t[f.key] as string | null) ?? "";
            const e = value ? byId.get(value) : undefined;
            return (
              <label key={f.key} className="field">
                <span>{f.label} entity{f.hint && <span className="muted"> · {f.hint}</span>}</span>
                <input list="ha-sensors" value={value} placeholder="sensor.…" onChange={(ev) => setTank(i, { [f.key]: ev.target.value || null } as Partial<Tank>)} />
                {value && sensors.data && (
                  <small className={e ? (e.available ? "good" : "notice") : "error"}>
                    {e ? `${e.name ?? ""}: ${e.state}${e.unit ? ` ${e.unit}` : ""}` : "Not found in Home Assistant (discover entities, or check the id)."}
                  </small>
                )}
              </label>
            );
          })}
          <div className="row">
            <label className="check grow"><input type="checkbox" checked={t.enabled} onChange={(e) => setTank(i, { enabled: e.target.checked })} /> <span>Show this tank</span></label>
            <button type="button" className="danger" onClick={() => setDraft({ ...draft, tanks: draft.tanks.filter((_, j) => j !== i) })}>Remove tank</button>
          </div>
        </fieldset>
      ))}
      {draft.tanks.length < 8 && <button type="button" onClick={() => setDraft({ ...draft, tanks: [...draft.tanks, blankTank(draft.tanks.length + 1)] })}>Add tank</button>}
      <p className="muted small">The fill percentage entity is used when it has a value. Otherwise, with the fallback on, the percentage is calculated from liquid height.</p>
      <label className="check">
        <input type="checkbox" checked={Boolean(draft.height_fallback)} onChange={(e) => setDraft({ ...draft, height_fallback: e.target.checked })} />
        <span>Calculate % from liquid height when there is no percentage</span>
      </label>

      <h3>SPARE TANKS WITHOUT A SENSOR ({draft.spares.length})</h3>
      <p className="muted small">Set whether a spare is full and log its refills on the Propane page. Spares are not in the total, the forecast or the alerts.</p>
      {draft.spares.map((t, i) => (
        <fieldset key={i} className="pt-tank-edit">
          <legend>{t.name || `Spare ${i + 1}`}</legend>
          <div className="pt-form-grid">
            <label className="field"><span>Label</span><input value={t.location} maxLength={12} onChange={(e) => setSpare(i, { location: e.target.value })} /></label>
            <label className="field"><span>Display name</span><input value={t.name} maxLength={60} onChange={(e) => setSpare(i, { name: e.target.value })} /></label>
            <label className="field"><span>Capacity (lb)</span><input type="number" step="any" value={t.capacity_lb} onChange={(e) => setSpare(i, { capacity_lb: Number(e.target.value) })} /></label>
          </div>
          <div className="row">
            <label className="check grow"><input type="checkbox" checked={t.enabled} onChange={(e) => setSpare(i, { enabled: e.target.checked })} /> <span>Show this tank</span></label>
            <button type="button" className="danger" onClick={() => setDraft({ ...draft, spares: draft.spares.filter((_, j) => j !== i) })}>Remove tank</button>
          </div>
        </fieldset>
      ))}
      {draft.spares.length < 8 && <button type="button" onClick={() => setDraft({ ...draft, spares: [...draft.spares, blankSpare(draft.spares)] })}>Add spare tank</button>}

      <h3>ALERT THRESHOLDS</h3>
      <div className="pt-form-grid">{NUMBERS.map((n) => num(n.key, n.label, n.step))}</div>
      <h3>HISTORY</h3>
      <div className="pt-form-grid">{HISTORY.map((n) => num(n.key, n.label, n.step))}</div>
      {msg && <p className="small">{msg}</p>}
      <div className="row">
        <button className="primary" disabled={save.isPending}>Save propane settings</button>
        <button type="button" onClick={() => { setDraft(structuredClone(settings.data!.values)); setMsg(null); }}>Undo changes</button>
      </div>
    </form>
  );
}
