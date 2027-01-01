import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, post, put } from "../../core/api";
import { PageHeader } from "../../core/PageHeader";
import { EntityInput } from "../control_center/AlertsPage";
import { ago } from "../control_center/format";
import { ColorPick } from "./ColorPick";
import { ScenesPanel } from "./ScenesPanel";
import {
  DAYS, EMPTY, actionText, conditionText, endText, hasEntityTrigger, newAction, newCondition, newTrigger, sensorChoices, triggerText,
} from "./logic";
import type { Action, Automation, AutomationInput, Condition, Options, Severity, Trigger } from "./types";

export function useOptions() {
  return useQuery<Options>({ queryKey: ["automations", "options"], queryFn: () => api("/api/automations/options"), staleTime: 15_000 });
}

function useAutomations() {
  return useQuery<Automation[]>({ queryKey: ["automations", "list"], queryFn: () => api("/api/automations"), refetchInterval: 10_000 });
}

/** Automations (when / only if / do / afterwards) and the lighting scenes they can use. Admins only. */
export function AutomationsPage() {
  const [tab, setTab] = useState<"rules" | "scenes">("rules");
  const opts = useOptions().data;
  return (
    <section className="au-page">
      <PageHeader title="Automations" />
      <PauseLine />
      {opts && <SunLine opts={opts} />}
      <div className="row al-tabs" role="tablist">
        <button role="tab" className={`chip ${tab === "rules" ? "on" : ""}`} aria-selected={tab === "rules"} onClick={() => setTab("rules")}>Automations</button>
        <button role="tab" className={`chip ${tab === "scenes" ? "on" : ""}`} aria-selected={tab === "scenes"} onClick={() => setTab("scenes")}>Scenes</button>
      </div>
      {tab === "rules" ? <AutomationList /> : <ScenesPanel />}
    </section>
  );
}

interface Pause { paused: boolean; moving: boolean; until: string | null; turned_on: boolean; watching: boolean }

/** Automations wait while the RV is travelling (Settings › Location). */
function PauseLine() {
  const p = useQuery<Pause>({ queryKey: ["automations", "pause"], queryFn: () => api("/api/automations/pause"), refetchInterval: 10_000 }).data;
  if (!p) return null;
  if (p.paused) {
    const at = p.until && new Date(p.until).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
    return <p className="notice">{p.moving ? "Paused: the RV is moving. No automation runs until it has stopped." : `Still paused: the RV only just stopped. Automations start again${at ? ` at ${at}` : " soon"} if it stays put.`}</p>;
  }
  if (!p.turned_on) return <p className="notice small">Automations also run while the RV is moving. You can change that in Settings › Location.</p>;
  if (!p.watching) return <p className="notice small">RV Central can't tell when the RV is moving, so automations won't pause on the road. Choose the router's GPS or Starlink in Settings › Location.</p>;
  return null;
}

function SunLine({ opts }: { opts: Options }) {
  const s = opts.sun;
  if (!s.known) return <p className="notice small">No GPS position yet, so "when it's dark" and sunset/sunrise can't be worked out. Set up Location first.</p>;
  return (
    <p className="muted small au-sun">
      Here today: sunrise {s.sunrise ?? "–"}, sunset {s.sunset ?? "–"} ({s.timezone}). It's {s.dark ? "dark" : "daylight"} now.
      Worked out from the RV's own GPS position, so it follows you when you travel.
    </p>
  );
}

function AutomationList() {
  const q = useAutomations();
  const opts = useOptions().data;
  const qc = useQueryClient();
  const [editing, setEditing] = useState<Automation | "new" | null>(null);
  const [msg, setMsg] = useState<Record<string, string>>({});
  const refresh = () => qc.invalidateQueries({ queryKey: ["automations"] });
  if (editing) return <Editor rule={editing === "new" ? null : editing} onDone={() => { setEditing(null); refresh(); }} />;
  const items = q.data ?? [];
  const act = async (a: Automation, what: "run" | "stop") => {
    try {
      const res = await post<{ result: string | null }>(`/api/automations/${a.id}/${what}`);
      setMsg({ ...msg, [a.id]: res.result ?? "" });
    } catch (err) { setMsg({ ...msg, [a.id]: errorMessage(err) }); }
    setTimeout(refresh, 800);
  };
  return (
    <div className="tile list">
      <p className="muted">
        Make the RV react by itself: when a sensor changes (a hatch opens, water is detected), at sunset or sunrise, at a
        time or when an alert is raised, and only if it's dark or within hours you choose, turn lights on or off, set a
        color, flash a light, run a scene, switch a plug, speak on the speakers or run a Home Assistant script. When the
        sensor goes back (the hatch closes) the lights can go back the way they were.
      </p>
      <div className="row"><button className="primary" onClick={() => setEditing("new")}>+ New automation</button></div>
      {!q.isLoading && items.length === 0 && <p className="muted">No automations yet.</p>}
      {items.map((a) => (
        <div key={a.id} className={`list-item rule-row au-row ${a.enabled ? "" : "cz-hidden"} ${a.active ? "au-active" : ""}`}>
          <div className="row">
            <strong className="grow">{a.name}</strong>
            {!a.enabled && <span className="badge">Off</span>}
            {a.active && <span className="badge au-running">Running</span>}
            <button onClick={() => setEditing(a)}>Edit</button>
            {a.active ? <button onClick={() => act(a, "stop")}>Stop</button> : <button onClick={() => act(a, "run")} title="Run the actions now, without checking the conditions">Try it</button>}
          </div>
          <div className="small">{a.triggers.map((t) => triggerText(t, opts)).join(" or ")}
            {a.conditions.length > 0 && <>, only if {a.conditions.map((c) => conditionText(c, opts)).join(" and ")}</>}</div>
          <div className="small muted">Then: {a.actions.map((x) => actionText(x, opts)).join(" · ")}</div>
          {endText(a) && <div className="small muted">{endText(a)}</div>}
          <div className="muted small">
            {a.active && a.active_since ? `Running since ${ago(a.active_since)}${a.ends_at ? `, ends ${new Date(a.ends_at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}` : ""}` : a.last_fired_at ? `Last ran ${ago(a.last_fired_at)}` : "Not run yet"}
            {a.last_result ? ` · ${a.last_result}` : ""}{msg[a.id] ? ` · ${msg[a.id]}` : ""}
          </div>
        </div>
      ))}
    </div>
  );
}

// ---- editor --------------------------------------------------------------------------------------
function Editor({ rule, onDone }: { rule: Automation | null; onDone: () => void }) {
  const opts = useOptions().data;
  const [r, setR] = useState<AutomationInput>(() => (rule ? { ...rule } : structuredClone(EMPTY)));
  const [error, setError] = useState<string | null>(null);
  const set = (patch: Partial<AutomationInput>) => setR({ ...r, ...patch });
  const save = async () => {
    try {
      if (rule) await put(`/api/automations/${rule.id}`, r);
      else await post("/api/automations", r);
      onDone();
    } catch (err) { setError(errorMessage(err)); }
  };
  if (!opts) return <p className="muted">Loading…</p>;
  const entityTrig = hasEntityTrigger(r);
  return (
    <form className="tile settings rule-editor au-editor" onSubmit={(e) => { e.preventDefault(); save(); }}>
      <h2>{rule ? "Edit automation" : "New automation"}</h2>
      <label className="field"><span>Name</span>
        <input required maxLength={120} value={r.name} onChange={(e) => set({ name: e.target.value })} placeholder="Hatch light at night" /></label>

      <h3>WHEN</h3>
      {r.triggers.map((t, i) => (
        <TriggerRow key={i} t={t} opts={opts} onChange={(p) => set({ triggers: r.triggers.map((x, j) => (j === i ? { ...x, ...p } : x)) })}
          onRemove={r.triggers.length > 1 ? () => set({ triggers: r.triggers.filter((_, j) => j !== i) }) : undefined} />
      ))}
      {r.triggers.length < 6 && <div><button type="button" onClick={() => set({ triggers: [...r.triggers, newTrigger()] })}>+ Or when…</button></div>}

      <h3>ONLY IF <span className="muted small">(optional, all must be true)</span></h3>
      {r.conditions.map((c, i) => (
        <ConditionRow key={i} c={c} opts={opts} onChange={(p) => set({ conditions: r.conditions.map((x, j) => (j === i ? { ...x, ...p } : x)) })}
          onRemove={() => set({ conditions: r.conditions.filter((_, j) => j !== i) })} />
      ))}
      {r.conditions.length < 6 && (
        <div className="row">
          <button type="button" onClick={() => set({ conditions: [...r.conditions, newCondition({ type: "dark" })] })}>+ It's dark</button>
          <button type="button" onClick={() => set({ conditions: [...r.conditions, newCondition({ type: "time" })] })}>+ Between times</button>
          <button type="button" onClick={() => set({ conditions: [...r.conditions, newCondition({ type: "entity" })] })}>+ A sensor is…</button>
        </div>
      )}

      <h3>DO</h3>
      <ActionList actions={r.actions} opts={opts} onChange={(actions) => set({ actions })} canFlashUntilEnd={entityTrig || r.end_after_minutes != null} />

      <h3>AFTERWARDS</h3>
      <p className="muted small">
        {entityTrig ? "Ends when the sensor goes back (for example the hatch closes)" : "Sun, time and alert triggers only end with End after"}
        {r.end_after_minutes ? `, or after ${r.end_after_minutes} minutes` : ""}.
      </p>
      <div className="row">
        {([["restore", "Put the lights back as they were"], ["nothing", "Leave them"], ["actions", "Do these actions"]] as const).map(([v, label]) => (
          <button key={v} type="button" className={`chip ${r.end === v ? "on" : ""}`} aria-pressed={r.end === v} onClick={() => set({ end: v })}>{label}</button>
        ))}
      </div>
      {r.end === "actions" && <ActionList actions={r.end_actions} opts={opts} onChange={(end_actions) => set({ end_actions })} canFlashUntilEnd={false} />}
      <div className="row">
        <label className="field rule-times"><span>End after (minutes, optional)</span>
          <input type="number" min={1} max={1440} value={r.end_after_minutes ?? ""}
            onChange={(e) => set({ end_after_minutes: e.target.value ? Number(e.target.value) : null })} placeholder="—" /></label>
        <label className="field rule-times"><span>Don't run again within (seconds)</span>
          <input type="number" min={0} max={86400} value={r.cooldown_seconds} onChange={(e) => set({ cooldown_seconds: Number(e.target.value) })} /></label>
      </div>
      <label className="check"><input type="checkbox" checked={r.enabled} onChange={(e) => set({ enabled: e.target.checked })} /> <span>On</span></label>
      {error && <p className="error">{error}</p>}
      <div className="row">
        <button className="primary">Save</button>
        <button type="button" onClick={onDone}>Cancel</button>
        <span className="grow" />
        {rule && <button type="button" className="danger" onClick={async () => { await api(`/api/automations/${rule.id}`, { method: "DELETE" }); onDone(); }}>Delete</button>}
      </div>
    </form>
  );
}

function Days({ value, onChange }: { value: number[]; onChange: (d: number[]) => void }) {
  return (
    <div className="chips au-days" role="group" aria-label="Days">
      {DAYS.map((d, i) => {
        const on = value.includes(i);
        return <button key={d} type="button" className={`chip ${on ? "on" : ""}`} aria-pressed={on}
          onClick={() => onChange(on ? value.filter((x) => x !== i) : [...value, i].sort())}>{d}</button>;
      })}
      <small className="muted">{value.length ? "" : "Every day"}</small>
    </div>
  );
}

/** Sensor picker: smart devices by name (with plain choices like "opens"), or any Home Assistant entity. */
function SensorPick({ entityId, operator, value, opts, onChange, present }: {
  entityId: string; operator: Trigger["operator"]; value: string; opts: Options; present?: boolean;
  onChange: (p: { entity_id?: string; operator?: Trigger["operator"]; value?: string }) => void;
}) {
  const known = opts.sensors.find((s) => s.entity_id === entityId);
  const [other, setOther] = useState(!known && entityId !== "");
  const choices = known ? sensorChoices(known.role) : [];
  const numeric = known && (known.role === "temperature" || known.role === "humidity");
  return (
    <div className="grow au-sensor">
      <div className="row">
        <select value={other ? "__other" : entityId} aria-label="Sensor" onChange={(e) => {
          if (e.target.value === "__other") { setOther(true); return; }
          setOther(false);
          const s = opts.sensors.find((x) => x.entity_id === e.target.value);
          const c = s ? sensorChoices(s.role)[0] : null;
          onChange({ entity_id: e.target.value, operator: c?.operator ?? "equals", value: c?.value ?? "" });
        }}>
          <option value="" disabled>Choose a sensor…</option>
          {opts.sensors.map((s) => <option key={`${s.key}-${s.role}`} value={s.entity_id}>{s.name}{s.room ? ` (${s.room})` : ""}{s.role === "temperature" || s.role === "humidity" ? ` · ${s.role}` : ""}</option>)}
          <option value="__other">Other Home Assistant entity…</option>
        </select>
        {known && !numeric && (
          <select value={`${operator}:${value}`} aria-label="Change" onChange={(e) => { const [op, v] = e.target.value.split(":"); onChange({ operator: op as Trigger["operator"], value: v }); }}>
            {choices.map((c) => <option key={c.label} value={`${c.operator}:${c.value}`}>{present ? c.label.replace("opens", "is open").replace("closes", "is closed").replace("detects water", "is wet").replace("is dry again", "is dry") : c.label}</option>)}
          </select>
        )}
        {known && numeric && (
          <>
            <select value={operator} aria-label="Above or below" onChange={(e) => onChange({ operator: e.target.value as Trigger["operator"] })}>
              <option value="above">{present ? "is above" : "goes above"}</option><option value="below">{present ? "is below" : "goes below"}</option>
            </select>
            <input type="number" className="au-num" value={value} onChange={(e) => onChange({ value: e.target.value })} placeholder="80" aria-label="Value" />
          </>
        )}
      </div>
      {other && (
        <div className="row">
          <div className="grow field"><EntityInput value={entityId} onChange={(v) => onChange({ entity_id: v })} placeholder="binary_sensor.outside_hatch" /></div>
          <select value={operator} aria-label="Condition" onChange={(e) => onChange({ operator: e.target.value as Trigger["operator"] })}>
            <option value="equals">{present ? "is" : "becomes"}</option><option value="not_equals">is not</option>
            <option value="above">above</option><option value="below">below</option><option value="unavailable">unavailable</option>
          </select>
          {operator !== "unavailable" && <input className="au-num" value={value} onChange={(e) => onChange({ value: e.target.value })} placeholder="on" aria-label="State" />}
        </div>
      )}
      {other && entityId.startsWith("binary_sensor.") && <small className="muted">On/off sensors: doors and hatches on = open; leak sensors on = wet.</small>}
    </div>
  );
}

function TriggerRow({ t, opts, onChange, onRemove }: { t: Trigger; opts: Options; onChange: (p: Partial<Trigger>) => void; onRemove?: () => void }) {
  return (
    <div className="au-block">
      <div className="row">
        <select value={t.type} aria-label="Trigger" onChange={(e) => onChange({ type: e.target.value as Trigger["type"] })}>
          <option value="entity">A sensor changes</option>
          <option value="sun">Sunset or sunrise</option>
          <option value="time">A time of day</option>
          <option value="alert">An alert is raised</option>
        </select>
        {t.type === "entity" && <SensorPick entityId={t.entity_id} operator={t.operator} value={t.value} opts={opts} onChange={onChange} />}
        {t.type === "sun" && (
          <>
            <input type="number" className="au-num" min={0} max={240} value={Math.abs(t.offset_minutes)} aria-label="Minutes"
              onChange={(e) => onChange({ offset_minutes: Math.sign(t.offset_minutes || 1) * Number(e.target.value) })} />
            <select value={t.offset_minutes < 0 ? "before" : "after"} aria-label="Before or after"
              onChange={(e) => onChange({ offset_minutes: (e.target.value === "before" ? -1 : 1) * Math.abs(t.offset_minutes) })}>
              <option value="after">min after</option><option value="before">min before</option>
            </select>
            <select value={t.event} aria-label="Sun event" onChange={(e) => onChange({ event: e.target.value as Trigger["event"] })}>
              <option value="sunset">sunset</option><option value="sunrise">sunrise</option>
            </select>
          </>
        )}
        {t.type === "time" && <input type="time" value={t.at} onChange={(e) => onChange({ at: e.target.value })} aria-label="Time" />}
        {t.type === "alert" && (
          <select value={t.severity} aria-label="Level" onChange={(e) => onChange({ severity: e.target.value as Severity })}>
            <option value="info">any level</option><option value="warning">warning or worse</option><option value="critical">critical</option>
          </select>
        )}
        {onRemove && <button type="button" aria-label="Remove trigger" onClick={onRemove}>✕</button>}
      </div>
      {t.type === "entity" && (
        <label className="field rule-times"><span>For at least (seconds)</span>
          <input type="number" min={0} max={86400} value={t.for_seconds} onChange={(e) => onChange({ for_seconds: Number(e.target.value) })} /></label>
      )}
      {(t.type === "time" || t.type === "sun") && <Days value={t.days} onChange={(days) => onChange({ days })} />}
    </div>
  );
}

function ConditionRow({ c, opts, onChange, onRemove }: { c: Condition; opts: Options; onChange: (p: Partial<Condition>) => void; onRemove: () => void }) {
  return (
    <div className="au-block">
      <div className="row">
        {c.type === "dark" || c.type === "light" ? (
          <>
            <select value={c.type} aria-label="Dark or daylight" onChange={(e) => onChange({ type: e.target.value as Condition["type"] })}>
              <option value="dark">It's dark</option><option value="light">It's daylight</option>
            </select>
            {c.type === "dark" && (
              <span className="small muted grow">from sunset
                {" "}<input type="number" className="au-num" min={-240} max={240} value={c.sunset_offset_minutes} aria-label="Minutes after sunset"
                  onChange={(e) => onChange({ sunset_offset_minutes: Number(e.target.value) })} /> min
                {" "}to sunrise <input type="number" className="au-num" min={-240} max={240} value={c.sunrise_offset_minutes} aria-label="Minutes after sunrise"
                  onChange={(e) => onChange({ sunrise_offset_minutes: Number(e.target.value) })} /> min
                {" "}(+ = later, − = earlier)</span>
            )}
          </>
        ) : c.type === "time" ? (
          <>
            <span>Between</span>
            <input type="time" value={c.start} onChange={(e) => onChange({ start: e.target.value })} aria-label="From" />
            <span>and</span>
            <input type="time" value={c.end} onChange={(e) => onChange({ end: e.target.value })} aria-label="To" />
          </>
        ) : (
          <SensorPick entityId={c.entity_id} operator={c.operator} value={c.value} opts={opts} onChange={onChange} present />
        )}
        <span className="grow" />
        <button type="button" aria-label="Remove condition" onClick={onRemove}>✕</button>
      </div>
      {c.type === "time" && <Days value={c.days} onChange={(days) => onChange({ days })} />}
    </div>
  );
}

function ActionList({ actions, opts, onChange, canFlashUntilEnd }: { actions: Action[]; opts: Options; onChange: (a: Action[]) => void; canFlashUntilEnd: boolean }) {
  const setA = (i: number, p: Partial<Action>) => onChange(actions.map((x, j) => (j === i ? { ...x, ...p } : x)));
  return (
    <>
      {actions.map((a, i) => (
        <ActionRow key={i} a={a} opts={opts} canFlashUntilEnd={canFlashUntilEnd} onChange={(p) => setA(i, p)}
          onRemove={() => onChange(actions.filter((_, j) => j !== i))}
          onUp={i > 0 ? () => { const n = [...actions]; [n[i - 1], n[i]] = [n[i], n[i - 1]]; onChange(n); } : undefined} />
      ))}
      {actions.length < 12 && <div><button type="button" onClick={() => onChange([...actions, newAction()])}>+ Add action</button></div>}
    </>
  );
}

function ActionRow({ a, opts, onChange, onRemove, onUp, canFlashUntilEnd }: {
  a: Action; opts: Options; onChange: (p: Partial<Action>) => void; onRemove: () => void; onUp?: () => void; canFlashUntilEnd: boolean;
}) {
  const light = opts.lights.find((l) => l.key === a.device);
  const lightPick = (
    <select value={a.device} aria-label="Light" onChange={(e) => onChange({ device: e.target.value, hs_color: null, color_temp_kelvin: null })}>
      <option value="" disabled>Choose a light…</option>
      {opts.lights.map((l) => <option key={l.key} value={l.key}>{l.name}{l.room ? ` (${l.room})` : ""}{l.color ? " · color" : ""}</option>)}
    </select>
  );
  return (
    <div className="au-block">
      <div className="row">
        <select value={a.type} aria-label="Action" onChange={(e) => onChange({ type: e.target.value as Action["type"] })}>
          <option value="light">Turn a light on or off</option>
          <option value="flash">Flash a light</option>
          <option value="scene" disabled={opts.scenes.length === 0}>Run a scene{opts.scenes.length ? "" : " (make one under Scenes)"}</option>
          <option value="switch">Switch a plug or other device</option>
          <option value="announce" disabled={opts.speakers.length === 0}>Say it on the speakers{opts.speakers.length ? "" : " (turn on Announcements)"}</option>
          <option value="script">Run a Home Assistant script</option>
          <option value="delay">Wait</option>
        </select>
        {(a.type === "light" || a.type === "flash") && lightPick}
        {a.type === "light" && (
          <select value={a.on ? "on" : "off"} aria-label="On or off" onChange={(e) => onChange({ on: e.target.value === "on" })}>
            <option value="on">on</option><option value="off">off</option>
          </select>
        )}
        {a.type === "scene" && (
          <select value={a.scene} aria-label="Scene" onChange={(e) => onChange({ scene: e.target.value })}>
            <option value="" disabled>Choose a scene…</option>
            {opts.scenes.map((s) => <option key={s.key} value={s.key}>{s.name}</option>)}
          </select>
        )}
        {(a.type === "switch" || a.type === "script") && (
          <div className="grow field">
            <EntityInput value={a.entity_id} onChange={(v) => onChange({ entity_id: v })} domains={a.type === "script" ? ["script"] : ["switch", "light"]}
              placeholder={a.type === "script" ? "script.rv_alarm" : "switch.outdoor_plug"} />
          </div>
        )}
        {a.type === "switch" && (
          <select value={a.on ? "on" : "off"} aria-label="On or off" onChange={(e) => onChange({ on: e.target.value === "on" })}>
            <option value="on">on</option><option value="off">off</option>
          </select>
        )}
        {a.type === "delay" && <><input type="number" className="au-num" min={1} max={3600} value={a.delay_seconds} onChange={(e) => onChange({ delay_seconds: Number(e.target.value) })} aria-label="Seconds" /><span>seconds</span></>}
        <span className="grow" />
        {onUp && <button type="button" aria-label="Move up" onClick={onUp}>↑</button>}
        <button type="button" aria-label="Remove action" onClick={onRemove}>✕</button>
      </div>
      {light && !light.can_control && light.blocked && <small className="muted">{light.blocked}</small>}
      {a.type === "light" && a.on && light?.dimmable && (
        <label className="field rule-times"><span>Brightness % (empty = as before)</span>
          <input type="number" min={1} max={100} value={a.brightness_pct ?? ""} onChange={(e) => onChange({ brightness_pct: e.target.value ? Number(e.target.value) : null })} /></label>
      )}
      {a.type === "light" && a.on && <ColorPick light={light} presets={opts.presets} value={a} onChange={(v) => onChange(v)} />}
      {a.type === "flash" && (
        <>
          <div className="row">
            <label className="check"><input type="checkbox" checked={a.until_end} disabled={!canFlashUntilEnd && !a.until_end}
              onChange={(e) => onChange({ until_end: e.target.checked })} /> <span>Keep flashing until it ends{canFlashUntilEnd ? "" : " (needs a sensor trigger or End after)"}</span></label>
            {!a.until_end && <label className="field rule-times"><span>Times</span><input type="number" min={1} max={30} value={a.times} onChange={(e) => onChange({ times: Number(e.target.value) })} /></label>}
            <label className="field rule-times"><span>Seconds each way</span><input type="number" min={0.5} max={10} step={0.5} value={a.seconds} onChange={(e) => onChange({ seconds: Number(e.target.value) })} /></label>
          </div>
          {light?.color && <ColorPick light={light} presets={opts.presets} value={a} onChange={(v) => onChange({ hs_color: v.hs_color, color_temp_kelvin: null })} whiteAllowed={false} />}
        </>
      )}
      {a.type === "announce" && (
        <div className="field">
          <input maxLength={300} value={a.message} onChange={(e) => onChange({ message: e.target.value })} placeholder="The outside kitchen hatch is open." aria-label="Message to say" />
          <div className="chips" role="group" aria-label="Speakers">
            {opts.speakers.map((sp) => {
              const on = a.destinations.includes(sp.key);
              return <button key={sp.key} type="button" className={`chip ${on ? "on" : ""}`}
                onClick={() => onChange({ destinations: on ? a.destinations.filter((k) => k !== sp.key) : [...a.destinations, sp.key] })}>{sp.name}</button>;
            })}
            <small className="muted">{a.destinations.length ? "" : "No speaker picked = every speaker that is turned on."}</small>
          </div>
        </div>
      )}
    </div>
  );
}
