import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, put } from "../../core/api";
import { useHAEntities } from "../homeassistant/data";
import type { Key, Place } from "./types";

type One = { name: string; entity_id: string | null; swap_directions: boolean; width_text: string; place: Place };
type Values = Record<string, string | number | boolean | null> & { front: never; rear: never };
type Draft = Record<string, unknown> & Record<Key, One>;
type Num = [key: string, label: string];

const WIND: Num[] = [["wind_advisory_mph", "Advisory from sustained wind (mph)"], ["gust_advisory_mph", "Advisory from gusts (mph)"], ["high_wind_mph", "High wind from (mph)"], ["severe_wind_mph", "Severe wind from (mph), critical"],
  ["rise_mph", "Weather turns quickly: gusts rise by (mph) within 90 minutes"], ["heavy_rain_in", "Heavy rain from (inches per hour)"], ["lookahead_hours", "Look ahead (hours)"], ["weather_max_age_minutes", "Weather is out of date after (minutes)"]];
const REMIND: Num[] = [["repeat_minutes", "Advisories and forecasts: again after (minutes)"], ["repeat_urgent_minutes", "High wind: again after (minutes)"], ["repeat_critical_minutes", "Severe wind: again after (minutes)"],
  ["seen_minutes", "After somebody marked it as seen, wait (minutes)"], ["calm_minutes", "Say it is over after calm weather for (minutes)"]];
const TRACK: Num[] = [["grace_seconds", "Ignore interruptions shorter than (seconds)"], ["max_moves", "Ask for a look after (estimated movements)"], ["contact_alert_minutes", "Alert when the motor status is missing for (minutes)"], ["keep_days", "Keep the history for (days)"]];
const PLACE: [keyof Place, string][] = [["x", "From (% across)"], ["y", "At the wall (% down)"], ["width", "Width (%)"], ["reach", "Reach (% of the plan's height)"]];

/** Sensors, warning limits, reminders and the place on the floor plan. There is nothing here that turns controls on. */
export function AwningsSettings() {
  const qc = useQueryClient();
  const settings = useQuery<{ values: Values }>({ queryKey: ["module-settings", "awnings"], queryFn: () => api("/api/modules/awnings/settings") });
  const sensors = useHAEntities({ q: "awning", domain: "", device_class: "", unit: "", limit: 200 });
  const [draft, setDraft] = useState<Draft | null>(null), [msg, setMsg] = useState<string | null>(null);
  const fresh = (v: Values) => structuredClone(v) as unknown as Draft;
  useEffect(() => { if (settings.data && !draft) setDraft(fresh(settings.data.values)); }, [settings.data, draft]);
  const save = useMutation({
    mutationFn: () => put<{ values: Values }>("/api/modules/awnings/settings", draft),
    onSuccess: (d) => { qc.setQueryData(["module-settings", "awnings"], d); setDraft(fresh(d.values)); setMsg("Saved."); qc.invalidateQueries({ queryKey: ["awnings"] }); },
    onError: (e) => setMsg(errorMessage(e)),
  });
  if (!draft) return <p className="muted">Loading settings…</p>;
  const set = (k: string, v: unknown) => setDraft({ ...draft, [k]: v });
  const one = (k: Key, x: Partial<One>) => set(k, { ...draft[k], ...x });
  const val = (v: unknown) => (v == null ? "" : String(v)), num = (s: string) => (s === "" ? null : Number(s));
  const numbers = (list: Num[]) => <div className="pt-form-grid">{list.map(([k, label]) => (
    <label key={k} className="field"><span>{label}</span><input type="number" step="any" value={val(draft[k])} onChange={(e) => set(k, num(e.target.value))} /></label>))}</div>;
  const check = (k: string, label: string) => <label className="check"><input type="checkbox" checked={draft[k] === true} onChange={(e) => set(k, e.target.checked)} /> {label}</label>;
  const found = new Map((sensors.data?.items ?? []).map((e) => [e.entity_id, e]));
  return (
    <form className="settings" onSubmit={(e) => { e.preventDefault(); setMsg(null); save.mutate(); }}>
      <p className="muted small">Monitoring only. RVCC cannot move the awnings, and it refuses commands for slide-outs, leveling, landing gear and stabilizers.</p>
      <datalist id="aw-entities">{[...found.values()].map((e) => <option key={e.entity_id} value={e.entity_id}>{e.name}</option>)}</datalist>
      {(["front", "rear"] as Key[]).map((k) => {
        const c = draft[k], e = c.entity_id ? found.get(c.entity_id) : undefined;
        return (
          <fieldset key={k} className="aw-set">
            <legend>{k === "front" ? "FRONT AWNING" : "REAR AWNING"}</legend>
            <div className="pt-form-grid">
              <label className="field"><span>Name</span><input value={c.name} maxLength={40} onChange={(ev) => one(k, { name: ev.target.value })} /></label>
              <label className="field"><span>Size, for the screen</span><input value={c.width_text} maxLength={20} onChange={(ev) => one(k, { width_text: ev.target.value })} /></label>
              <label className="field"><span>Motor status in Home Assistant</span><input list="aw-entities" value={c.entity_id ?? ""} placeholder="sensor.…" onChange={(ev) => one(k, { entity_id: ev.target.value || null })} />
                {c.entity_id && sensors.data && <small className={e ? (e.available ? "good" : "notice") : "error"}>{e ? `${e.name ?? ""}: ${e.state}` : "Not found in Home Assistant."}</small>}</label>
            </div>
            <label className="check"><input type="checkbox" checked={c.swap_directions} onChange={(ev) => one(k, { swap_directions: ev.target.checked })} /> Opening and closing are reported the wrong way round</label>
            <details><summary>Place on the floor plan</summary>
              <div className="pt-form-grid">
                {PLACE.map(([p, label]) => <label key={p} className="field"><span>{label}</span><input type="number" step="any" value={val(c.place[p])} onChange={(ev) => one(k, { place: { ...c.place, [p]: num(ev.target.value) as never } })} /></label>)}
                <label className="field"><span>Extends towards</span><select value={c.place.side} onChange={(ev) => one(k, { place: { ...c.place, side: ev.target.value as Place["side"] } })}><option value="down">Bottom of the plan</option><option value="up">Top of the plan</option></select></label>
              </div>
              <p className="muted small">You can also drag them on the Lighting page under Place icons.</p>
            </details>
          </fieldset>
        );
      })}
      {check("show_on_plan", "Show the awnings on the floor plan")}
      <h3>WIND AND WEATHER</h3>
      <p className="notice small">These numbers are only starting points. Set them to what your awning's manual says. No wind speed is guaranteed to be safe.</p>
      {check("protection", "Warn about wind and storms while an awning may be out")}
      {numbers(WIND)}
      {check("watch_storms", "Thunderstorms in the forecast")}
      {check("watch_alerts", "Official wind and storm alerts (National Weather Service, US)")}
      <h3>REMINDERS</h3>
      {numbers(REMIND)}
      <label className="field"><span>Atlas may address (name, empty: nobody)</span><input value={val(draft.address_name)} maxLength={40} onChange={(e) => set("address_name", e.target.value)} /></label>
      <p className="muted small">Who gets them, and quiet hours: Settings › Notifications, category "Awnings and wind protection".</p>
      <h3>TRACKING AND TRAVEL</h3>
      {numbers(TRACK)}
      {check("contact_alert", "Alert when the motor status is missing")}
      {check("checklist_gate", "The checklist stage before travel needs both awnings confirmed by looking")}
      <label className="field"><span>Time zone (empty: the RV's own)</span><input value={val(draft.timezone)} placeholder="America/Chicago" onChange={(e) => set("timezone", e.target.value)} /></label>
      {msg && <p className="small" role="status">{msg}</p>}
      <div className="row"><button className="primary" disabled={save.isPending}>Save awning settings</button><button type="button" onClick={() => { setDraft(fresh(settings.data!.values)); setMsg(null); }}>Undo changes</button></div>
    </form>
  );
}
