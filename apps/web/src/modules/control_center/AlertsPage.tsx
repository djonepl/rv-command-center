import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { SpokenLog, useAnnouncementsOn } from "../announcements/SpokenLog";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, post, put } from "../../core/api";
import { useMe, useModules } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { useAlertRules, useAlerts } from "./data";
import { ago } from "./format";
import type { Alert, AlertAction, AlertRule, AlertRuleInput, Severity } from "./types";

type Tab = "active" | "history" | "spoken" | "rules";

export function AlertsPage() {
  const me = useMe().data;
  const [params] = useSearchParams();
  const [tab, setTab] = useState<Tab>((params.get("tab") as Tab) || "active");
  const admin = !!me && atLeast(me.role, "admin");
  const spoken = useAnnouncementsOn();
  return (
    <section>
      <div className="row al-tabs" role="tablist">
        <button role="tab" className={`chip ${tab === "active" ? "on" : ""}`} aria-selected={tab === "active"} onClick={() => setTab("active")}>Active</button>
        <button role="tab" className={`chip ${tab === "history" ? "on" : ""}`} aria-selected={tab === "history"} onClick={() => setTab("history")}>History</button>
        {spoken && <button role="tab" className={`chip ${tab === "spoken" ? "on" : ""}`} aria-selected={tab === "spoken"} onClick={() => setTab("spoken")}>Spoken on speakers</button>}
        {admin && <button role="tab" className={`chip ${tab === "rules" ? "on" : ""}`} aria-selected={tab === "rules"} onClick={() => setTab("rules")}>Custom alerts &amp; actions</button>}
      </div>
      {tab === "active" && <ActiveAlerts />}
      {tab === "history" && <AlertHistory />}
      {tab === "spoken" && spoken && <SpokenLog />}
      {tab === "rules" && admin && <RulesPanel />}
    </section>
  );
}

function AlertRow({ a, actions }: { a: Alert; actions?: React.ReactNode }) {
  return (
    <div className={`al-row sev-${a.severity} ${a.cleared_at ? "cleared" : ""} ${a.acknowledged_at && !a.cleared_at ? "acked" : ""}`}>
      <span className="al-sev" aria-hidden="true">{a.severity === "critical" ? "!" : a.severity === "warning" ? "⚠" : "i"}</span>
      <div className="grow">
        <div className="row"><strong className="grow">{a.title}</strong>
          <span className={`badge al-badge sev-${a.severity}`}>{a.cleared_at ? "Cleared" : a.severity}</span></div>
        {a.detail && <div className="small">{a.detail}</div>}
        <div className="muted small">
          {a.module === "manual" ? "Posted" : "Raised"} {ago(a.raised_at)}{a.cleared_at ? ` · cleared ${ago(a.cleared_at)}` : ""}
          {a.acknowledged_at ? ` · seen ${ago(a.acknowledged_at)}` : ""}
        </div>
      </div>
      {actions}
    </div>
  );
}

function ActiveAlerts() {
  const q = useAlerts();
  const me = useMe().data;
  const qc = useQueryClient();
  const alerts = q.data ?? [];
  const refresh = () => qc.invalidateQueries({ queryKey: ["cc", "alerts"] });
  const unseen = alerts.filter((a) => !a.acknowledged_at).length;
  return (
    <>
      {me && atLeast(me.role, "adult") && <ManualAlertForm onDone={refresh} />}
      <div className="tile list">
        <div className="row">
          <strong className="grow">{alerts.length === 0 ? "" : `${alerts.length} active`}</strong>
          {unseen > 0 && me && atLeast(me.role, "member") && (
            <button onClick={async () => { await post("/api/alerts/ack-all").catch(() => undefined); refresh(); }}>Mark all seen</button>
          )}
        </div>
        {q.isLoading && <p className="muted">Loading…</p>}
        {!q.isLoading && alerts.length === 0 && <div className="al-clear"><span aria-hidden="true">✓</span> All clear. Nothing needs attention.</div>}
        {alerts.map((a) => (
          <AlertRow key={a.id} a={a} actions={
            <div className="al-actions">
              {!a.acknowledged_at && me && atLeast(me.role, "member") && (
                <button onClick={async () => { await post(`/api/alerts/${a.id}/ack`).catch(() => undefined); refresh(); }}>Seen</button>
              )}
              {a.module === "manual" && me && atLeast(me.role, "adult") && (
                <button onClick={async () => { await post(`/api/alerts/${a.id}/clear`).catch(() => undefined); refresh(); }}>Clear</button>
              )}
            </div>
          } />
        ))}
      </div>
    </>
  );
}

function AlertHistory() {
  const q = useAlerts(true, true);
  const items = (q.data ?? []).filter((a) => a.cleared_at);
  return (
    <div className="tile list">
      {q.isLoading && <p className="muted">Loading…</p>}
      {!q.isLoading && items.length === 0 && <p className="muted">No cleared alerts yet.</p>}
      {items.map((a) => <AlertRow key={a.id} a={a} />)}
    </div>
  );
}

function ManualAlertForm({ onDone }: { onDone: () => void }) {
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [detail, setDetail] = useState("");
  const [severity, setSeverity] = useState<Severity>("info");
  const [error, setError] = useState<string | null>(null);
  if (!open) return <button className="al-new" onClick={() => setOpen(true)}>+ Post an alert</button>;
  const submit = async () => {
    try {
      await post("/api/alerts/manual", { title, detail, severity });
      setTitle(""); setDetail(""); setOpen(false); setError(null);
      onDone();
    } catch (err) {
      setError(errorMessage(err));
    }
  };
  return (
    <form className="tile settings" onSubmit={(e) => { e.preventDefault(); submit(); }}>
      <p className="muted small">Shows on every screen until someone clears it. Custom actions for this level also run.</p>
      <label className="field"><span>Alert</span><input required maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Propane delivery at 3 PM" /></label>
      <label className="field"><span>Details (optional)</span><input maxLength={1000} value={detail} onChange={(e) => setDetail(e.target.value)} /></label>
      <SeverityPick value={severity} onChange={setSeverity} />
      {error && <p className="error">{error}</p>}
      <div className="row"><button className="primary" disabled={!title.trim()}>Post alert</button><button type="button" onClick={() => setOpen(false)}>Cancel</button></div>
    </form>
  );
}

function SeverityPick({ value, onChange, label = "Level" }: { value: Severity; onChange: (s: Severity) => void; label?: string }) {
  return (
    <div className="field"><span>{label}</span>
      <div className="row">
        {(["info", "warning", "critical"] as Severity[]).map((s) => (
          <button type="button" key={s} className={`chip sev-chip sev-${s} ${value === s ? "on" : ""}`} aria-pressed={value === s} onClick={() => onChange(s)}>
            {s === "info" ? "Info" : s === "warning" ? "Warning" : "Critical"}
          </button>
        ))}
      </div>
    </div>
  );
}

// ---- custom rules --------------------------------------------------------------------------------
const OPS: { v: AlertRuleInput["operator"]; label: string }[] = [
  { v: "above", label: "is above" }, { v: "below", label: "is below" }, { v: "equals", label: "is" },
  { v: "not_equals", label: "is not" }, { v: "unavailable", label: "is unavailable" },
];

const EMPTY: AlertRuleInput = {
  name: "", enabled: true, trigger: "entity", severity: "warning", entity_id: "", operator: "above", value: "",
  for_minutes: 0, modules: [], detail: "", actions: [], cooldown_minutes: 10,
};

function describe(r: AlertRule): string {
  if (r.trigger === "alert") return `When any ${r.severity === "info" ? "" : r.severity + " or worse "}alert is raised${r.modules.length ? ` by ${r.modules.join(", ")}` : ""}`;
  const op = OPS.find((o) => o.v === r.operator)?.label ?? r.operator;
  return `When ${r.entity_id} ${op}${r.operator === "unavailable" ? "" : ` ${r.value}`}${r.for_minutes ? ` for ${r.for_minutes} min` : ""}`;
}

function actionText(a: AlertAction): string {
  if (a.type === "flash") return `Flash ${a.entity_id} ${a.times ?? 3}×`;
  if (a.type === "script") return `Run ${a.entity_id}`;
  if (a.type === "announce") return `Say "${a.message || "{title}"}" on ${a.destinations?.length ? a.destinations.join(", ") : "all speakers"}`;
  return `${a.type === "turn_on" ? "Turn on" : "Turn off"} ${a.entity_id}${a.brightness_pct ? ` at ${a.brightness_pct}%` : ""}`;
}

function RulesPanel() {
  const q = useAlertRules();
  const ha = useModules().data?.find((m) => m.id === "homeassistant")?.enabled ?? false;
  const qc = useQueryClient();
  const [editing, setEditing] = useState<AlertRule | "new" | null>(null);
  const [msg, setMsg] = useState<Record<string, string>>({});
  const refresh = () => qc.invalidateQueries({ queryKey: ["cc", "alert-rules"] });
  if (editing) return <RuleEditor rule={editing === "new" ? null : editing} onDone={() => { setEditing(null); refresh(); }} />;
  return (
    <div className="tile list">
      <p className="muted">
        Make your own alerts from any Home Assistant sensor or switch, and choose what happens when an alert is raised:
        flash a light, switch a light on or off, say a message on the speakers (Sonos), or start a Home Assistant script
        (which can do anything you set up there, like a phone notification).
      </p>
      {!ha && <p className="notice small">Turn on the Home Assistant module to use sensors and actions.</p>}
      <div className="row"><button className="primary" onClick={() => setEditing("new")}>+ New custom alert</button></div>
      {(q.data ?? []).length === 0 && !q.isLoading && <p className="muted">No custom alerts yet.</p>}
      {(q.data ?? []).map((r) => (
        <div key={r.id} className={`list-item rule-row ${r.enabled ? "" : "cz-hidden"}`}>
          <div className="row">
            <strong className="grow">{r.name}</strong>
            {!r.enabled && <span className="badge">Off</span>}
            {r.trigger === "entity" && <span className={`badge al-badge sev-${r.severity}`}>{r.severity}</span>}
            <button onClick={() => setEditing(r)}>Edit</button>
            {r.actions.length > 0 && (
              <button onClick={async () => {
                try {
                  const res = await post<{ result: string }>(`/api/alerts/rules/${r.id}/test`);
                  setMsg({ ...msg, [r.id]: res.result });
                } catch (err) { setMsg({ ...msg, [r.id]: errorMessage(err) }); }
                refresh();
              }}>Test actions</button>
            )}
          </div>
          <div className="small">{describe(r)}</div>
          {r.actions.length > 0 && <div className="small muted">Then: {r.actions.map(actionText).join(" · ")}</div>}
          <div className="muted small">
            {r.last_fired_at ? `Last ran ${ago(r.last_fired_at)}` : "Not run yet"}{r.last_result ? ` · ${r.last_result}` : ""}
            {msg[r.id] ? ` · Test: ${msg[r.id]}` : ""}
          </div>
        </div>
      ))}
    </div>
  );
}

interface Entity { entity_id: string; name: string | null; state: string | null; unit: string | null }

/** Text box with suggestions from Home Assistant's entities. */
export function EntityInput({ value, onChange, domains, placeholder }: { value: string; onChange: (v: string) => void; domains?: string[]; placeholder?: string }) {
  const id = `ents-${(domains ?? ["all"]).join("-")}-${Math.random().toString(36).slice(2, 7)}`;
  const [listId] = useState(id);
  const q = useQuery<{ items: Entity[] }>({
    queryKey: ["homeassistant", "entities", value, domains?.join(",")],
    queryFn: async () => {
      const lists = await Promise.all((domains ?? [""]).map((d) => api<{ items: Entity[] }>(`/api/homeassistant/entities?limit=60&q=${encodeURIComponent(value)}&domain=${d}`)));
      return { items: lists.flatMap((l) => l.items) };
    },
    staleTime: 30_000,
  });
  const current = q.data?.items.find((e) => e.entity_id === value);
  return (
    <>
      <input list={listId} value={value} placeholder={placeholder} onChange={(e) => onChange(e.target.value.trim())} autoComplete="off" />
      <datalist id={listId}>
        {(q.data?.items ?? []).map((e) => <option key={e.entity_id} value={e.entity_id}>{e.name ?? ""}{e.state ? ` (${e.state}${e.unit ? " " + e.unit : ""})` : ""}</option>)}
      </datalist>
      {current && <small className="muted">{current.name} · now {current.state}{current.unit ? ` ${current.unit}` : ""}</small>}
    </>
  );
}

interface Speaker { key: string; name: string; enabled: boolean }

/** Speakers set up in the Announcements module, to pick where a rule speaks. */
function useSpeakers(enabled: boolean) {
  return useQuery<{ destinations: Speaker[] }>({
    queryKey: ["announcements", "status"], queryFn: () => api("/api/announcements/status"), enabled, staleTime: 60_000,
  });
}

/** What on/off means for a binary sensor, so "equals on" is not a guess. */
function stateHint(entityId: string): string | null {
  if (!entityId.startsWith("binary_sensor.")) return null;
  return "On/off sensors: doors, windows and hatches are on = open, off = closed; leak sensors on = water detected; battery warnings on = low.";
}

function RuleEditor({ rule, onDone }: { rule: AlertRule | null; onDone: () => void }) {
  const announcementsOn = useModules().data?.find((m) => m.id === "announcements")?.enabled ?? false;
  const speakers = useSpeakers(announcementsOn).data?.destinations ?? [];
  const [r, setR] = useState<AlertRuleInput>(() => (rule ? { ...rule, entity_id: rule.entity_id ?? "" } : EMPTY));
  const [error, setError] = useState<string | null>(null);
  const set = (patch: Partial<AlertRuleInput>) => setR({ ...r, ...patch });
  const setAction = (i: number, patch: Partial<AlertAction>) => set({ actions: r.actions.map((a, j) => (j === i ? { ...a, ...patch } : a)) });
  const save = async () => {
    try {
      const body = { ...r, entity_id: r.trigger === "entity" ? r.entity_id : null };
      if (rule) await put(`/api/alerts/rules/${rule.id}`, body);
      else await post("/api/alerts/rules", body);
      onDone();
    } catch (err) {
      setError(errorMessage(err));
    }
  };
  return (
    <form className="tile settings rule-editor" onSubmit={(e) => { e.preventDefault(); save(); }}>
      <h2>{rule ? "Edit custom alert" : "New custom alert"}</h2>
      <label className="field"><span>Name</span><input required maxLength={120} value={r.name} onChange={(e) => set({ name: e.target.value })} placeholder="Fridge too warm" /></label>
      <div className="field"><span>When</span>
        <div className="row">
          <button type="button" className={`chip ${r.trigger === "entity" ? "on" : ""}`} onClick={() => set({ trigger: "entity" })}>A sensor or switch…</button>
          <button type="button" className={`chip ${r.trigger === "alert" ? "on" : ""}`} onClick={() => set({ trigger: "alert" })}>Any other alert is raised</button>
        </div>
      </div>
      {r.trigger === "entity" ? (
        <>
          <label className="field"><span>Home Assistant entity</span>
            <EntityInput value={r.entity_id ?? ""} onChange={(v) => set({ entity_id: v })} placeholder="sensor.fridge_temperature" /></label>
          <div className="row rule-cond">
            <label className="field"><span>Condition</span>
              <select value={r.operator} onChange={(e) => set({ operator: e.target.value as AlertRuleInput["operator"] })}>
                {OPS.map((o) => <option key={o.v} value={o.v}>{o.label}</option>)}
              </select></label>
            {r.operator !== "unavailable" && (
              <label className="field"><span>{r.operator === "above" || r.operator === "below" ? "Number" : "State"}</span>
                <input value={r.value} onChange={(e) => set({ value: e.target.value })} placeholder={r.operator === "above" || r.operator === "below" ? "45" : "on"} /></label>
            )}
            {stateHint(r.entity_id ?? "") && <small className="muted">{stateHint(r.entity_id ?? "")} For "left open", set "For at least" minutes.</small>}
            <label className="field"><span>For at least (minutes)</span>
              <input type="number" min={0} max={1440} value={r.for_minutes} onChange={(e) => set({ for_minutes: Number(e.target.value) })} /></label>
          </div>
          <SeverityPick value={r.severity} onChange={(s) => set({ severity: s })} />
          <label className="field"><span>Message (optional)</span><input maxLength={500} value={r.detail} onChange={(e) => set({ detail: e.target.value })} placeholder="Check the fridge door" /></label>
        </>
      ) : (
        <SeverityPick label="Alerts at this level or worse" value={r.severity} onChange={(s) => set({ severity: s })} />
      )}
      <div className="field"><span>Then do this (optional for sensor alerts)</span>
        {r.actions.map((a, i) => (
          <div key={i} className="row rule-action">
            <select value={a.type} onChange={(e) => setAction(i, { type: e.target.value as AlertAction["type"] })}>
              <option value="flash">Flash a light</option>
              <option value="turn_on">Turn on</option>
              <option value="turn_off">Turn off</option>
              <option value="script">Run a Home Assistant script</option>
              <option value="announce" disabled={!announcementsOn}>Say it on the speakers{announcementsOn ? "" : " (turn on Announcements)"}</option>
            </select>
            {a.type === "announce" ? (
              <div className="grow field">
                <input maxLength={300} value={a.message ?? ""} onChange={(e) => setAction(i, { message: e.target.value })}
                  placeholder="The outside kitchen hatch is open." aria-label="Message to say" />
                <small className="muted">Empty = the alert's title. You can use {"{title}"}, {"{detail}"}, {"{severity}"}.</small>
                <div className="chips" role="group" aria-label="Speakers">
                  {speakers.map((sp) => {
                    const on = (a.destinations ?? []).includes(sp.key);
                    return <button key={sp.key} type="button" className={`chip ${on ? "on" : ""}`}
                      onClick={() => setAction(i, { destinations: on ? (a.destinations ?? []).filter((k) => k !== sp.key) : [...(a.destinations ?? []), sp.key] })}>{sp.name}</button>;
                  })}
                  <small className="muted">{(a.destinations ?? []).length ? "" : "No speaker picked = every speaker that is turned on."}</small>
                </div>
              </div>
            ) : (
              <div className="grow field">
                <EntityInput value={a.entity_id} onChange={(v) => setAction(i, { entity_id: v })}
                  domains={a.type === "script" ? ["script"] : ["light", "switch"]} placeholder={a.type === "script" ? "script.rv_alarm" : "light.kitchen"} />
              </div>
            )}
            {a.type === "flash" && (
              <label className="field rule-times"><span>Times</span><input type="number" min={1} max={10} value={a.times ?? 3} onChange={(e) => setAction(i, { times: Number(e.target.value) })} /></label>
            )}
            {a.type === "turn_on" && a.entity_id.startsWith("light.") && (
              <label className="field rule-times"><span>Brightness %</span><input type="number" min={1} max={100} value={a.brightness_pct ?? ""}
                onChange={(e) => setAction(i, { brightness_pct: e.target.value ? Number(e.target.value) : null })} /></label>
            )}
            <button type="button" aria-label="Remove action" onClick={() => set({ actions: r.actions.filter((_, j) => j !== i) })}>✕</button>
          </div>
        ))}
        {r.actions.length < 8 && (
          <div><button type="button" onClick={() => set({ actions: [...r.actions, { type: "flash", entity_id: "", times: 3, seconds: 1.5 }] })}>+ Add action</button></div>
        )}
        {r.actions.length > 0 && (
          <label className="field rule-times"><span>Don't repeat actions within (minutes)</span>
            <input type="number" min={0} max={1440} value={r.cooldown_minutes} onChange={(e) => set({ cooldown_minutes: Number(e.target.value) })} /></label>
        )}
      </div>
      <label className="check"><input type="checkbox" checked={r.enabled} onChange={(e) => set({ enabled: e.target.checked })} /> <span>On</span></label>
      {error && <p className="error">{error}</p>}
      <div className="row">
        <button className="primary">Save</button>
        <button type="button" onClick={onDone}>Cancel</button>
        <span className="grow" />
        {rule && <button type="button" className="danger" onClick={async () => { await api(`/api/alerts/rules/${rule.id}`, { method: "DELETE" }); onDone(); }}>Delete</button>}
      </div>
    </form>
  );
}
