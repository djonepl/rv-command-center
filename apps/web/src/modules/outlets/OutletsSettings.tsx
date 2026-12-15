import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, put } from "../../core/api";
import { ICON_LABELS, OutletIcon } from "./OutletIcon";

type Role = "viewer" | "member" | "adult" | "admin";
interface Outlet {
  key: string; name: string; entity_id: string; icon: string; enabled: boolean; dashboard: boolean; order: number;
  control_role: Role | null; critical: boolean; checklist: boolean; checklist_note: string; auto_off: boolean; floorplan: { x: number; y: number } | null;
}
interface Energy { daily_entity: string | null; total_entity: string | null; power_entity: string | null; current_entity: string | null; voltage_entity: string | null; reset_button: string | null }
interface Diag { entity_id: string | null; ip_attribute: string | null; rssi_attribute: string | null; ssid_attribute: string | null; rssi_entity: string | null }
interface Device {
  key: string; name: string; manufacturer: string; model: string; identifier: string; enabled: boolean; order: number;
  outlets: Outlet[]; energy: Energy; diagnostics: Diag; show_energy_chart: boolean;
}
interface Group { key: string; name: string; outlets: string[] }
interface Schedule {
  key: string; name: string; enabled: boolean; action: "on" | "off"; outlets: string[]; groups: string[];
  trigger: "time" | "sunrise" | "sunset"; at: string | null; offset_minutes: number; days: number[];
}
interface Values { devices: Device[]; groups: Group[]; schedules: Schedule[] }
interface Found { entity_id: string; name: string | null; domain: string; state: string | null; device_class: string | null; unit: string | null; used_by: string | null }

const slug = (s: string, fallback: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "").slice(0, 32) || fallback;
const uniq = (base: string, taken: string[]) => { let k = base; let i = 2; while (taken.includes(k)) k = `${base.slice(0, 29)}_${i++}`; return k; };
const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const ENERGY_FIELDS: [keyof Energy, string, string][] = [
  ["daily_entity", "Energy today (kWh)", "sensor"], ["total_entity", "Total energy (kWh)", "sensor"], ["power_entity", "Power now (W)", "sensor"],
  ["current_entity", "Current (A)", "sensor"], ["voltage_entity", "Voltage (V)", "sensor"], ["reset_button", "Energy reset button", "button"],
];

function newOutlet(entity: string, name: string, taken: string[]): Outlet {
  return { key: uniq(slug(name, "outlet"), taken), name: name.slice(0, 60), entity_id: entity, icon: "plug", enabled: true, dashboard: true, order: 100,
    control_role: null, critical: false, checklist: false, checklist_note: "", auto_off: false, floorplan: null };
}

/**
 * Devices (physical plugs) with their outlets, energy sensors and network details; groups; schedules.
 * Everything is mapped by hand: Home Assistant switches are never imported automatically.
 */
export function OutletsSettingsEditor() {
  const qc = useQueryClient();
  const settings = useQuery<{ values: Values }>({ queryKey: ["module-settings", "outlets"], queryFn: () => api("/api/modules/outlets/settings") });
  const found = useQuery<{ entities: Found[]; icons: string[] }>({ queryKey: ["outlets", "discovered"], queryFn: () => api("/api/outlets/discovered") });
  const [draft, setDraft] = useState<Values | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const v = draft ?? settings.data?.values;
  if (!v) return <p className="muted small">Loading…</p>;
  const set = (next: Partial<Values>) => { setDraft({ ...v, ...next }); setMsg(null); };
  const setDev = (i: number, patch: Partial<Device>) => set({ devices: v.devices.map((d, j) => (j === i ? { ...d, ...patch } : d)) });
  const setOut = (i: number, k: number, patch: Partial<Outlet>) =>
    setDev(i, { outlets: v.devices[i].outlets.map((o, j) => (j === k ? { ...o, ...patch } : o)) });
  const allOutlets = v.devices.flatMap((d) => d.outlets);
  const outletKeys = allOutlets.map((o) => o.key);
  const ents = found.data?.entities ?? [];
  const switches = ents.filter((e) => e.domain === "switch");
  const freeSwitches = switches.filter((e) => !allOutlets.some((o) => o.entity_id === e.entity_id));
  const save = async () => {
    try {
      const r = await put<{ values: Values }>("/api/modules/outlets/settings", { devices: v.devices, groups: v.groups, schedules: v.schedules });
      qc.setQueryData(["module-settings", "outlets"], r);
      qc.invalidateQueries({ queryKey: ["outlets"] });
      setDraft(null);
      setMsg("Saved.");
    } catch (err) {
      setMsg(errorMessage(err));
    }
  };
  const addDevice = () => set({ devices: [...v.devices, {
    key: uniq("plug", v.devices.map((d) => d.key)), name: "New plug", manufacturer: "", model: "", identifier: "", enabled: true, order: 100,
    outlets: [], energy: { daily_entity: null, total_entity: null, power_entity: null, current_entity: null, voltage_entity: null, reset_button: null },
    diagnostics: { entity_id: null, ip_attribute: "IP", rssi_attribute: "RSSI", ssid_attribute: "SSID", rssi_entity: null }, show_energy_chart: true,
  }] });

  return (
    <div className="settings ol-settings">
      <datalist id="ol-switches">{switches.map((e) => <option key={e.entity_id} value={e.entity_id}>{e.name ?? ""}{e.used_by ? ` (${e.used_by})` : ""}</option>)}</datalist>
      <datalist id="ol-sensors">{ents.filter((e) => e.domain === "sensor").map((e) => <option key={e.entity_id} value={e.entity_id}>{e.name ?? ""} · {e.device_class} {e.unit ?? ""}</option>)}</datalist>
      <datalist id="ol-buttons">{ents.filter((e) => e.domain === "button").map((e) => <option key={e.entity_id} value={e.entity_id}>{e.name ?? ""}</option>)}</datalist>

      <h4>Devices and outlets</h4>
      <p className="muted small">One entry per physical plug. Each outlet is one Home Assistant switch. Energy sensors and network details belong to the plug, not to an outlet. Only switches listed here appear; nothing is imported automatically.</p>
      {v.devices.map((d, i) => (
        <fieldset key={i} className="ol-set-dev">
          <legend>{d.name || "Device"}</legend>
          <div className="row">
            <label className="field"><span>Name</span><input value={d.name} maxLength={60} onChange={(e) => setDev(i, { name: e.target.value })} /></label>
            <label className="field"><span>Manufacturer</span><input value={d.manufacturer} maxLength={60} onChange={(e) => setDev(i, { manufacturer: e.target.value })} /></label>
            <label className="field"><span>Model</span><input value={d.model} maxLength={60} onChange={(e) => setDev(i, { model: e.target.value })} /></label>
            <label className="field"><span>Device id</span><input className="mono" value={d.identifier} maxLength={60} onChange={(e) => setDev(i, { identifier: e.target.value })} /></label>
            <label className="field"><span>Short id</span><input className="mono" value={d.key} maxLength={32} onChange={(e) => setDev(i, { key: e.target.value })} /></label>
            <label className="field"><span>Order</span><input type="number" value={d.order} style={{ width: 80 }} onChange={(e) => setDev(i, { order: Number(e.target.value) })} /></label>
          </div>
          <div className="row">
            <label className="check small"><input type="checkbox" role="switch" checked={d.enabled} onChange={(e) => setDev(i, { enabled: e.target.checked })} /> Shown</label>
            <label className="check small"><input type="checkbox" role="switch" checked={d.show_energy_chart} onChange={(e) => setDev(i, { show_energy_chart: e.target.checked })} /> Energy history chart</label>
            <button type="button" className="grow-none" onClick={() => set({ devices: v.devices.filter((_, j) => j !== i) })}>Remove device</button>
          </div>

          {d.outlets.map((o, k) => (
            <div key={k} className="ol-set-outlet">
              <div className="row">
                <OutletIcon name={o.icon} />
                <input aria-label="Outlet name" value={o.name} maxLength={60} onChange={(e) => setOut(i, k, { name: e.target.value })} />
                <input aria-label="Switch entity" className="mono grow" list="ol-switches" value={o.entity_id} onChange={(e) => setOut(i, k, { entity_id: e.target.value.trim() })} />
                <select aria-label="Icon" value={o.icon} onChange={(e) => setOut(i, k, { icon: e.target.value })}>
                  {(found.data?.icons ?? Object.keys(ICON_LABELS)).map((n) => <option key={n} value={n}>{ICON_LABELS[n] ?? n}</option>)}
                </select>
                <button type="button" aria-label={`Remove ${o.name}`} onClick={() => setDev(i, { outlets: d.outlets.filter((_, j) => j !== k) })}>✕</button>
              </div>
              <div className="row small">
                <label className="check"><input type="checkbox" checked={o.enabled} onChange={(e) => setOut(i, k, { enabled: e.target.checked })} /> Shown</label>
                <label className="check"><input type="checkbox" checked={o.dashboard} onChange={(e) => setOut(i, k, { dashboard: e.target.checked })} /> Dashboard</label>
                <label className="check"><input type="checkbox" checked={o.critical} onChange={(e) => setOut(i, k, { critical: e.target.checked, auto_off: e.target.checked ? false : o.auto_off })} /> Critical equipment</label>
                <label className="check"><input type="checkbox" checked={o.checklist} onChange={(e) => setOut(i, k, { checklist: e.target.checked })} /> On departure checklist</label>
                <label className="check" title="Turned off when the checklist reaches the stage set above"><input type="checkbox" disabled={o.critical} checked={o.auto_off} onChange={(e) => setOut(i, k, { auto_off: e.target.checked })} /> Auto-off at checklist stage</label>
                <label>Who can switch <select value={o.control_role ?? ""} onChange={(e) => setOut(i, k, { control_role: (e.target.value || null) as Role | null })}>
                  <option value="">Module default</option>{(["member", "adult", "admin"] as const).map((r) => <option key={r} value={r}>{r}</option>)}
                </select></label>
                <span className="muted mono">id {o.key}</span>
              </div>
              {o.checklist && <input aria-label="Checklist reminder" placeholder="Checklist reminder, e.g. Disconnect and store the outdoor plug" value={o.checklist_note} maxLength={120} onChange={(e) => setOut(i, k, { checklist_note: e.target.value })} />}
            </div>
          ))}
          <div className="row">
            <button type="button" onClick={() => setDev(i, { outlets: [...d.outlets, newOutlet("", "New outlet", outletKeys)] })}>Add outlet</button>
            {freeSwitches.length > 0 && (
              <select aria-label="Add a switch from Home Assistant" value="" onChange={(e) => {
                const f = switches.find((s) => s.entity_id === e.target.value);
                if (f) setDev(i, { outlets: [...d.outlets, newOutlet(f.entity_id, f.name ?? f.entity_id, outletKeys)] });
              }}>
                <option value="">Add a Home Assistant switch…</option>
                {freeSwitches.map((s) => <option key={s.entity_id} value={s.entity_id} disabled={s.used_by === "compass"}>{s.name ?? s.entity_id} ({s.entity_id}){s.used_by === "compass" ? " · Compass Connect" : ""}</option>)}
              </select>
            )}
          </div>

          <details>
            <summary className="small">Energy sensors (optional)</summary>
            {ENERGY_FIELDS.map(([f, label, dom]) => (
              <label key={f} className="field"><span>{label}</span>
                <input className="mono" list={dom === "button" ? "ol-buttons" : "ol-sensors"} value={d.energy[f] ?? ""} placeholder="None"
                  onChange={(e) => setDev(i, { energy: { ...d.energy, [f]: e.target.value.trim() || null } })} />
              </label>
            ))}
            <p className="muted small">Leave power, current and voltage empty when the plug has no such sensors: nothing is estimated.</p>
          </details>
          <details>
            <summary className="small">Network diagnostics (optional)</summary>
            <label className="field"><span>Entity with the network attributes (empty = first outlet)</span>
              <input className="mono" value={d.diagnostics.entity_id ?? ""} onChange={(e) => setDev(i, { diagnostics: { ...d.diagnostics, entity_id: e.target.value.trim() || null } })} /></label>
            <div className="row">
              {(["ip_attribute", "rssi_attribute", "ssid_attribute"] as const).map((f) => (
                <label key={f} className="field"><span>{f === "ip_attribute" ? "IP attribute" : f === "rssi_attribute" ? "RSSI attribute" : "SSID attribute"}</span>
                  <input value={d.diagnostics[f] ?? ""} onChange={(e) => setDev(i, { diagnostics: { ...d.diagnostics, [f]: e.target.value.trim() || null } })} /></label>
              ))}
            </div>
            <label className="field"><span>Or a signal-strength sensor (dBm)</span>
              <input className="mono" list="ol-sensors" value={d.diagnostics.rssi_entity ?? ""} onChange={(e) => setDev(i, { diagnostics: { ...d.diagnostics, rssi_entity: e.target.value.trim() || null } })} /></label>
          </details>
        </fieldset>
      ))}
      <button type="button" onClick={addDevice}>Add device</button>

      <h4>Groups</h4>
      <p className="muted small">Switch several outlets at once. Critical outlets are always skipped.</p>
      {v.groups.map((g, i) => (
        <div key={i} className="row">
          <input aria-label="Group name" value={g.name} maxLength={60} onChange={(e) => set({ groups: v.groups.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)) })} />
          <div className="chips grow">
            {allOutlets.map((o) => (
              <label key={o.key} className="check small"><input type="checkbox" checked={g.outlets.includes(o.key)}
                onChange={(e) => set({ groups: v.groups.map((x, j) => (j !== i ? x : { ...x, outlets: e.target.checked ? [...x.outlets, o.key] : x.outlets.filter((k) => k !== o.key) })) })} /> {o.name}</label>
            ))}
          </div>
          <button type="button" aria-label={`Remove ${g.name}`} onClick={() => set({ groups: v.groups.filter((_, j) => j !== i) })}>✕</button>
        </div>
      ))}
      <button type="button" onClick={() => set({ groups: [...v.groups, { key: uniq("group", v.groups.map((g) => g.key)), name: "Outside", outlets: [] }] })}>Add group</button>

      <h4>Schedules</h4>
      <p className="muted small">Run on the RV Central server in the RV's local time zone; sunrise and sunset come from the GPS position. New schedules start paused.</p>
      {v.schedules.map((s, i) => {
        const upd = (patch: Partial<Schedule>) => set({ schedules: v.schedules.map((x, j) => (j === i ? { ...x, ...patch } : x)) });
        return (
          <fieldset key={i} className="ol-set-sched">
            <div className="row">
              <label className="check small"><input type="checkbox" role="switch" checked={s.enabled} onChange={(e) => upd({ enabled: e.target.checked })} /> Active</label>
              <input aria-label="Schedule name" value={s.name} maxLength={60} onChange={(e) => upd({ name: e.target.value })} />
              <select aria-label="Action" value={s.action} onChange={(e) => upd({ action: e.target.value as "on" | "off" })}><option value="on">Turn on</option><option value="off">Turn off</option></select>
              <select aria-label="When" value={s.trigger} onChange={(e) => upd({ trigger: e.target.value as Schedule["trigger"], at: e.target.value === "time" ? s.at ?? "18:00" : null })}>
                <option value="time">At a time</option><option value="sunrise">Sunrise</option><option value="sunset">Sunset</option>
              </select>
              {s.trigger === "time"
                ? <input type="time" aria-label="Time" value={s.at ?? ""} onChange={(e) => upd({ at: e.target.value })} />
                : <label className="small">offset <input type="number" style={{ width: 80 }} value={s.offset_minutes} onChange={(e) => upd({ offset_minutes: Number(e.target.value) })} /> min</label>}
              <button type="button" aria-label={`Remove ${s.name}`} onClick={() => set({ schedules: v.schedules.filter((_, j) => j !== i) })}>✕</button>
            </div>
            <div className="row small">
              {DAYS.map((name, d) => (
                <label key={d} className="check"><input type="checkbox" checked={s.days.includes(d)}
                  onChange={(e) => upd({ days: e.target.checked ? [...s.days, d].sort() : s.days.filter((x) => x !== d) })} /> {name}</label>
              ))}
            </div>
            <div className="row small">
              {allOutlets.map((o) => (
                <label key={o.key} className="check"><input type="checkbox" checked={s.outlets.includes(o.key)}
                  onChange={(e) => upd({ outlets: e.target.checked ? [...s.outlets, o.key] : s.outlets.filter((k) => k !== o.key) })} /> {o.name}</label>
              ))}
              {v.groups.map((g) => (
                <label key={g.key} className="check"><input type="checkbox" checked={s.groups.includes(g.key)}
                  onChange={(e) => upd({ groups: e.target.checked ? [...s.groups, g.key] : s.groups.filter((k) => k !== g.key) })} /> Group {g.name}</label>
              ))}
            </div>
          </fieldset>
        );
      })}
      <button type="button" onClick={() => set({ schedules: [...v.schedules, {
        key: uniq("schedule", v.schedules.map((s) => s.key)), name: "Evening lights", enabled: false, action: "on", outlets: [], groups: [],
        trigger: "sunset", at: null, offset_minutes: 0, days: [0, 1, 2, 3, 4, 5, 6],
      }] })}>Add schedule</button>

      <div className="row sticky-save">
        <button type="button" className="primary" disabled={draft === null} onClick={save}>Save outlets</button>
        {draft && <button type="button" onClick={() => { setDraft(null); setMsg(null); }}>Discard changes</button>}
        {msg && <span className="small" role="status">{msg}</span>}
      </div>
    </div>
  );
}
