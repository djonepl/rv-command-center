import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, put } from "../../core/api";
import { useHAEntities } from "../homeassistant/data";

type Values = Record<string, string | number | boolean | null | number[]>;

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
];

const FILLING: { key: string; label: string; empty?: string }[] = [
  { key: "fresh_capacity_gal", label: "Tank capacity (gal)", empty: "From Equipment or the tank's settings" },
  { key: "fill_target_pct", label: "Fill up to (%)" },
  { key: "fill_idle_minutes", label: "End a fill after (minutes without water)" },
  { key: "fill_detect_gallons", label: "Suggest a fill from (gallons)" },
];

/** Each alert: its switch, and the limits that belong to it. */
const ALERTS: { key: string; label: string; fields: { key: string; label: string; time?: boolean }[] }[] = [
  { key: "alert_flow", label: "Water running without a break", fields: [{ key: "alert_flow_minutes", label: "Warn after (minutes)" }] },
  { key: "alert_long", label: "Still running: critical alert, also during quiet hours", fields: [{ key: "alert_long_minutes", label: "Critical after (minutes)" }] },
  { key: "alert_night", label: "Water running at night", fields: [{ key: "alert_night_minutes", label: "Warn after (minutes)" }, { key: "night_start", label: "Night from", time: true }, { key: "night_end", label: "Night until", time: true }] },
  { key: "alert_session", label: "Much water in one session", fields: [{ key: "alert_session_gallons", label: "Warn from (gallons)" }] },
  { key: "alert_day", label: "Much water in one day, without tank fills", fields: [{ key: "alert_day_gallons", label: "Warn from (gallons)" }] },
  { key: "alert_unusual", label: "More water than usual", fields: [{ key: "alert_unusual_pct", label: "Above the average day by (%)" }, { key: "alert_unusual_days", label: "The average needs (full days)" }, { key: "alert_unusual_min_gallons", label: "Never below (gallons)" }] },
  { key: "alert_battery", label: "Meter battery low (once the meter reports it)", fields: [{ key: "battery_low_pct", label: "Low from (%)" }] },
  { key: "alert_high", label: "Very high flow, as with a burst hose", fields: [{ key: "alert_high_gpm", label: "Warn from (GPM)" }] },
  { key: "alert_cycles", label: "Water keeps starting and stopping", fields: [{ key: "alert_cycles_count", label: "Warn from (short runs)" }, { key: "alert_cycles_minutes", label: "Within (minutes)" }] },
  { key: "alert_slow", label: "Possible slow leak: no hour without water, or the counter creeps up without flow", fields: [{ key: "alert_slow_hours", label: "Hours without a pause" }] },
  { key: "alert_lost", label: "Contact lost while water was running", fields: [{ key: "alert_lost_minutes", label: "Warn after (minutes)" }] },
  { key: "alert_counter", label: "The meter's counter restarted or jumped", fields: [] },
  { key: "alert_silent", label: "Out-of-date readings: no report for the hours set above", fields: [] },
  { key: "alert_offline", label: "Meter disconnected", fields: [{ key: "alert_offline_minutes", label: "Warn after (minutes)" }] },
  { key: "alert_fill", label: "Freshwater fill: target reached with water running, contact lost, or a very long fill", fields: [{ key: "fill_repeat_seconds", label: "Repeat while water runs, every (seconds)" }, { key: "fill_lost_minutes", label: "Contact counts as lost after (minutes)" }, { key: "fill_max_minutes", label: "Very long after (minutes)" }] },
];

/** When a fill speaks up before it is done. */
const MARKS = [{ key: "fill_info_marks", label: "Tell the progress at (% of the planned water)" }, { key: "fill_warn_marks", label: "Warn at (% of the planned water)" }];
const COUNTDOWN = [{ key: "fill_soon_minutes", label: "Warn before the end (minutes, 0 = not)" }, { key: "fill_urgent_minutes", label: "Urgent before the end (minutes, 0 = not)" }];
const numbers = (text: string) => text.split(/[,;\s]+/).map((x) => Number(x.replace("%", ""))).filter((x) => x > 0);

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
  const set = (key: string, v: Values[string]) => setDraft({ ...draft, [key]: v });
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
      <h3>PER PERSON</h3>
      <div className="pt-form-grid">
        <label className="field"><span>People in the RV</span><input type="number" min={1} max={20} value={String(draft.occupants ?? "")} placeholder="From Atlas's family list" onChange={(e) => set("occupants", e.target.value === "" ? null : Number(e.target.value))} /></label>
      </div>
      <h3>FRESHWATER FILLING</h3>
      <div className="pt-form-grid">
        {FILLING.map((n) => (
          <label key={n.key} className="field"><span>{n.label}</span>
            <input type="number" step="any" value={String(draft[n.key] ?? "")} placeholder={n.empty} onChange={(e) => set(n.key, e.target.value === "" ? null : Number(e.target.value))} /></label>
        ))}
      </div>
      <label className="check"><input type="checkbox" checked={draft.fill_detect === true} onChange={(e) => set("fill_detect", e.target.checked)} /> Suggest a fill when the freshwater level rises while water comes in</label>
      <h3>ALERTS</h3>
      {ALERTS.map((a) => (
        <div key={a.key} className="w-alert-set">
          <label className="check"><input type="checkbox" checked={draft[a.key] === true} onChange={(e) => set(a.key, e.target.checked)} /> {a.label}</label>
          {a.fields.map((x) => (
            <label key={x.key} className="field"><span>{x.label}</span>
              {x.time ? <input type="time" value={String(draft[x.key] ?? "")} disabled={draft[a.key] !== true} onChange={(e) => set(x.key, e.target.value)} />
                : <input type="number" step="any" value={String(draft[x.key] ?? "")} disabled={draft[a.key] !== true} onChange={(e) => set(x.key, e.target.value === "" ? null : Number(e.target.value))} />}</label>
          ))}
        </div>
      ))}
      <p className="muted small">Stale readings never raise an alert about running water. The meter can miss small flows, so this is no leak detector.</p>
      <h3>MESSAGES</h3>
      <label className="check"><input type="checkbox" checked={draft.announce_alerts === true} onChange={(e) => set("announce_alerts", e.target.checked)} /> Speak water warnings (critical ones are always spoken)</label>
      <label className="check"><input type="checkbox" checked={draft.announce_fill === true} onChange={(e) => set("announce_fill", e.target.checked)} /> Tell the progress of a freshwater fill (the warnings above always come)</label>
      <div className="pt-form-grid">
        {MARKS.map((m) => (
          <label key={m.key} className="field"><span>{m.label}</span><input defaultValue={(draft[m.key] as number[] | undefined)?.join(", ")} placeholder="None" onChange={(e) => set(m.key, numbers(e.target.value))} /></label>
        ))}
        {COUNTDOWN.map((m) => (
          <label key={m.key} className="field"><span>{m.label}</span><input type="number" min={0} step="any" value={String(draft[m.key] ?? "")} onChange={(e) => set(m.key, e.target.value === "" ? null : Number(e.target.value))} /></label>
        ))}
        <label className="field"><span>Atlas may address (name, empty: nobody)</span><input value={String(draft.address_name ?? "")} maxLength={40} onChange={(e) => set("address_name", e.target.value)} /></label>
      </div>
      <p className="muted small">Small or fast fills skip messages that would come too close together. Phones are set under Settings › Notifications, speakers and their quiet hours under Modules › Announcements.</p>
      {msg && <p className="small" role="status">{msg}</p>}
      <div className="row">
        <button className="primary" disabled={save.isPending}>Save water meter settings</button>
        <button type="button" onClick={() => { setDraft({ ...settings.data!.values }); setMsg(null); }}>Undo changes</button>
      </div>
    </form>
  );
}
