import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, put } from "../../core/api";
import { useHAEntities } from "../homeassistant/data";

type Values = Record<string, string | number | boolean | null>;

const ENTITIES: { key: string; label: string; hint: string }[] = [
  { key: "flow_entity", label: "Live flow", hint: "L/min or gal/min" },
  { key: "total_entity", label: "Cumulative counter", hint: "every gallon counted comes from this one" },
  { key: "session_entity", label: "Current or last session", hint: "shown while water runs" },
  { key: "day_entity", label: "Meter's daily counter", hint: "for comparison only" },
  { key: "battery_entity", label: "Battery", hint: "%" },
  { key: "spare_total_entity", label: "Water use data", hint: "diagnostics only" },
  { key: "spare_day_entity", label: "Day water usage", hint: "diagnostics only" },
];
const NUMBERS: { key: string; label: string }[] = [
  { key: "min_flow_gpm", label: "Count as running above (GPM)" },
  { key: "merge_seconds", label: "A pause shorter than this belongs to the same session (seconds)" },
  { key: "settle_seconds", label: "Wait for the counter after the water stops (seconds)" },
  { key: "flow_stale_seconds", label: "Running flow is out of date after (seconds without a report)" },
  { key: "outage_seconds", label: "Outage: contact lost for more than (seconds)" },
  { key: "quiet_hours", label: "Mark the meter as quiet after (hours without a report)" },
  { key: "max_gpm", label: "Highest possible flow (GPM), to reject counter glitches" },
  { key: "volume_decimals", label: "Decimals for sessions and days" },
  { key: "flow_decimals", label: "Decimals for flow" },
  { key: "battery_low_pct", label: "Low battery (%)" },
];

const FILLING: { key: string; label: string; empty?: string }[] = [
  { key: "fresh_capacity_gal", label: "Tank capacity (gal)", empty: "From the tank's settings or RV info" },
  { key: "fill_target_pct", label: "Fill up to (%)" },
  { key: "fill_idle_minutes", label: "End a fill after (minutes without water)" },
  { key: "fill_detect_gallons", label: "Suggest a fill from (gallons)" },
];

/** Water meter settings: the Home Assistant entity for each reading, and how sessions are told apart. */
export function WaterSettings() {
  const qc = useQueryClient();
  const settings = useQuery<{ values: Values }>({ queryKey: ["module-settings", "water"], queryFn: () => api("/api/modules/water/settings") });
  const sensors = useHAEntities({ q: "", domain: "sensor", device_class: "", unit: "", limit: 5000 });
  const [draft, setDraft] = useState<Values | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  useEffect(() => { if (settings.data && !draft) setDraft({ ...settings.data.values }); }, [settings.data, draft]);
  const save = useMutation({
    mutationFn: () => put<{ values: Values }>("/api/modules/water/settings", draft),
    onSuccess: (data) => {
      qc.setQueryData(["module-settings", "water"], data);
      setDraft({ ...data.values });
      setMsg("Saved.");
      qc.invalidateQueries({ queryKey: ["water"] });
      qc.invalidateQueries({ queryKey: ["water-history"] });
    },
    onError: (err) => setMsg(errorMessage(err)),
  });
  if (!draft) return <p className="muted">Loading settings…</p>;
  const byId = new Map((sensors.data?.items ?? []).map((e) => [e.entity_id, e]));
  const set = (key: string, v: string | number | boolean | null) => setDraft({ ...draft, [key]: v });
  return (
    <form className="settings" onSubmit={(e) => { e.preventDefault(); setMsg(null); save.mutate(); }}>
      <datalist id="water-ha-sensors">{(sensors.data?.items ?? []).map((e) => <option key={e.entity_id} value={e.entity_id}>{e.name}</option>)}</datalist>
      <p className="muted small">Readings come through the Home Assistant module. Units are taken from Home Assistant, so liters and gallons both work. Monitoring only.</p>
      <label className="field"><span>Name</span><input value={String(draft.name ?? "")} maxLength={60} onChange={(e) => set("name", e.target.value)} /></label>
      <h3>HOME ASSISTANT ENTITIES</h3>
      {ENTITIES.map(({ key, label, hint }) => {
        const value = String(draft[key] ?? "");
        const e = value ? byId.get(value) : undefined;
        return (
          <label key={key} className="field">
            <span>{label} · {hint}</span>
            <input list="water-ha-sensors" value={value} placeholder="sensor.… (leave empty if there is none)" onChange={(ev) => set(key, ev.target.value || null)} />
            {value && sensors.data && (
              <small className={e ? (e.available ? "good" : "notice") : "error"}>
                {e ? `${e.name ?? ""}: ${e.state}${e.unit ? ` ${e.unit}` : ""}` : "Not found in Home Assistant (discover entities, or check the id)."}
              </small>
            )}
          </label>
        );
      })}
      <p className="muted small">Choosing another cumulative counter keeps the history and starts counting from the new counter's current value.</p>
      <h3>SESSIONS AND STATUS</h3>
      <div className="pt-form-grid">
        {NUMBERS.map((n) => (
          <label key={n.key} className="field"><span>{n.label}</span>
            <input type="number" step="any" value={String(draft[n.key] ?? "")} onChange={(e) => set(n.key, e.target.value === "" ? null : Number(e.target.value))} /></label>
        ))}
        <label className="field"><span>Show volumes in</span>
          <select value={String(draft.volume_unit ?? "gal")} onChange={(e) => set("volume_unit", e.target.value)}><option value="gal">Gallons</option><option value="L">Liters</option></select></label>
        <label className="field"><span>Time zone for days (empty: the RV's own)</span><input value={String(draft.timezone ?? "")} placeholder="America/Chicago" onChange={(e) => set("timezone", e.target.value)} /></label>
      </div>
      <h3>FRESHWATER FILLING</h3>
      <div className="pt-form-grid">
        {FILLING.map((n) => (
          <label key={n.key} className="field"><span>{n.label}</span>
            <input type="number" step="any" value={String(draft[n.key] ?? "")} placeholder={n.empty} onChange={(e) => set(n.key, e.target.value === "" ? null : Number(e.target.value))} /></label>
        ))}
      </div>
      <label className="check"><input type="checkbox" checked={draft.fill_detect === true} onChange={(e) => set("fill_detect", e.target.checked)} /> Suggest a fill when the freshwater level rises while water comes in</label>
      {msg && <p className="small" role="status">{msg}</p>}
      <div className="row">
        <button className="primary" disabled={save.isPending}>Save water meter settings</button>
        <button type="button" onClick={() => { setDraft({ ...settings.data!.values }); setMsg(null); }}>Undo changes</button>
      </div>
    </form>
  );
}
