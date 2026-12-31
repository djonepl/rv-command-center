import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, patch, post } from "../../core/api";
import { PageHeader } from "../../core/PageHeader";
import { Bulb } from "./LightControl";
import { PowerOnColorTemp } from "./ColorControl";
import type { LightCandidate, LightingRegistry as Registry, RegistryLight } from "./types";

/** What an admin can set for one light (the registry fields). */
interface LightForm {
  entity_id: string;
  name: string;
  room: string;
  dimmable: boolean;
  color: boolean;
  icon: string;
  manufacturer: string;
  model: string;
  integration: string;
  source: "compass" | "ha";
  show_floorplan: boolean;
  show_controls: boolean;
  include_in_all: boolean;
  dashboard: boolean;
  enabled: boolean;
  order: number | null;
  x: string;
  y: string;
  firmware_entity: string;
  power_on_entity: string;
  confirm_switch_is_light: boolean;
}

const useRegistry = () => useQuery<Registry>({ queryKey: ["compass", "registry"], queryFn: () => api("/api/compass/lighting/registry"), refetchInterval: 30_000 });
const useDiscover = (enabled: boolean) =>
  useQuery<{ entities: LightCandidate[] }>({ queryKey: ["compass", "discover"], queryFn: () => api("/api/compass/lighting/discover"), enabled });

function formFrom(l: RegistryLight): LightForm {
  return {
    entity_id: l.entity_id, name: l.name, room: l.room, dimmable: l.dimmable, color: !!l.color_light, icon: l.icon, manufacturer: l.manufacturer ?? "",
    model: l.model ?? "", integration: l.integration ?? "", source: l.source ?? "compass", show_floorplan: l.show_floorplan ?? true,
    show_controls: l.show_controls ?? true, include_in_all: l.include_in_all ?? true, dashboard: l.dashboard, enabled: l.enabled,
    order: l.order, x: l.floorplan ? String(l.floorplan.x) : "", y: l.floorplan ? String(l.floorplan.y) : "",
    firmware_entity: l.device_info?.firmware?.entity_id ?? "", power_on_entity: l.device_info?.power_on?.entity_id ?? "",
    confirm_switch_is_light: false,
  };
}

function formFromCandidate(c: LightCandidate): LightForm {
  return {
    entity_id: c.entity_id, name: c.name ?? c.entity_id, room: "", dimmable: c.dimmable_possible, color: !!c.color_possible, icon: "bulb", manufacturer: "",
    model: "", integration: "", source: c.gd_compass ? "compass" : "ha", show_floorplan: true, show_controls: true,
    include_in_all: true, dashboard: true, enabled: true, order: null, x: "", y: "", firmware_entity: c.firmware_entity ?? "",
    power_on_entity: c.power_on_entity ?? "", confirm_switch_is_light: false,
  };
}

/** The request body: registry fields, a position only when both numbers are filled in. */
function body(f: LightForm, editing: boolean) {
  const x = f.x === "" ? null : Number(f.x);
  const y = f.y === "" ? null : Number(f.y);
  const pos = x !== null && y !== null && !Number.isNaN(x) && !Number.isNaN(y) ? { x, y } : null;
  const { x: _x, y: _y, ...rest } = f;
  return {
    ...rest, firmware_entity: f.firmware_entity.trim() || null, power_on_entity: f.power_on_entity.trim() || null,
    ...(pos ? { floorplan: pos } : editing ? { clear_floorplan: true } : {}),
    ...(f.order === null ? { order: undefined } : {}),
  };
}

const domainOf = (eid: string) => eid.split(".")[0];

function stateLabel(l: RegistryLight): string {
  if (!l.found) return "Not found in Home Assistant";
  if (!l.available) return "Unavailable";
  if (l.is_on == null) return "Unknown";
  return l.is_on ? (l.dimmable && l.brightness_pct != null ? `On · ${l.brightness_pct}%` : "On") : "Off";
}

/** The fields of one light, shared by "Add" and "Edit". */
function LightFields({ f, set, rooms, entities, isNew }: {
  f: LightForm; set: (p: Partial<LightForm>) => void; rooms: string[]; entities: LightCandidate[]; isNew: boolean;
}) {
  const domain = domainOf(f.entity_id);
  return (
    <>
      <div className="pt-form-grid">
        <label className="field"><span>Display name</span><input value={f.name} maxLength={60} onChange={(e) => set({ name: e.target.value })} /></label>
        <label className="field"><span>Room or area</span><input value={f.room} maxLength={40} list="lr-rooms" onChange={(e) => set({ room: e.target.value })} /></label>
        <label className="field"><span>Home Assistant entity <span className="muted">· light.… or switch.…</span></span>
          <input value={f.entity_id} list="lr-entities" onChange={(e) => set({ entity_id: e.target.value.trim(), confirm_switch_is_light: false, dimmable: domainOf(e.target.value) === "light" ? f.dimmable : false, color: domainOf(e.target.value) === "light" ? f.color : false })} />
        </label>
        <label className="field"><span>Control</span>
          <select value={f.color ? "color" : f.dimmable ? "dim" : "onoff"} onChange={(e) => set({ dimmable: e.target.value !== "onoff", color: e.target.value === "color" })}>
            <option value="onoff">On/off</option>
            <option value="dim" disabled={domain !== "light"}>Dimmable{domain !== "light" ? " (light.… entities only)" : ""}</option>
            <option value="color" disabled={domain !== "light"}>Color / white temperature{domain !== "light" ? " (light.… entities only)" : ""}</option>
          </select>
        </label>
        <label className="field"><span>Manufacturer</span><input value={f.manufacturer} maxLength={40} placeholder="e.g. SONOFF" onChange={(e) => set({ manufacturer: e.target.value })} /></label>
        <label className="field"><span>Model</span><input value={f.model} maxLength={40} placeholder="e.g. MINI-D" onChange={(e) => set({ model: e.target.value })} /></label>
        <label className="field"><span>Integration</span><input value={f.integration} maxLength={40} list="lr-integrations" placeholder="e.g. Matter" onChange={(e) => set({ integration: e.target.value })} /></label>
        <label className="field"><span>Hardware</span>
          <select value={f.source} onChange={(e) => set({ source: e.target.value as LightForm["source"] })}>
            <option value="ha">Other Home Assistant device</option>
            <option value="compass">Compass Connect (waits for a healthy gateway)</option>
          </select>
        </label>
        <label className="field"><span>Icon</span><input value={f.icon} maxLength={32} placeholder="bulb" onChange={(e) => set({ icon: e.target.value })} /></label>
        <label className="field"><span>Display order</span><input type="number" value={f.order ?? ""} placeholder="last" onChange={(e) => set({ order: e.target.value === "" ? null : Number(e.target.value) })} /></label>
        <label className="field"><span>Floorplan across (%)</span><input type="number" min={0} max={100} step="0.1" value={f.x} placeholder="not placed" onChange={(e) => set({ x: e.target.value })} /></label>
        <label className="field"><span>Floorplan down (%)</span><input type="number" min={0} max={100} step="0.1" value={f.y} placeholder="not placed" onChange={(e) => set({ y: e.target.value })} /></label>
      </div>
      <div className="row lr-checks">
        <label className="check"><input type="checkbox" checked={f.enabled} onChange={(e) => set({ enabled: e.target.checked })} /> <span>Enabled</span></label>
        <label className="check"><input type="checkbox" checked={f.show_controls} onChange={(e) => set({ show_controls: e.target.checked })} /> <span>In lighting controls</span></label>
        <label className="check"><input type="checkbox" checked={f.dashboard} onChange={(e) => set({ dashboard: e.target.checked })} /> <span>On the dashboard card</span></label>
        <label className="check"><input type="checkbox" checked={f.show_floorplan} onChange={(e) => set({ show_floorplan: e.target.checked })} /> <span>On the floorplan</span></label>
        <label className="check"><input type="checkbox" checked={f.include_in_all} onChange={(e) => set({ include_in_all: e.target.checked })} /> <span>In All lights on/off</span></label>
      </div>
      <details className="cp-adv">
        <summary className="small muted">Device details (read-only in RV Central)</summary>
        <div className="pt-form-grid">
          <label className="field"><span>Firmware entity <span className="muted">· update.…</span></span><input value={f.firmware_entity} list="lr-extra" onChange={(e) => set({ firmware_entity: e.target.value })} /></label>
          <label className="field"><span>Power-on behaviour entity <span className="muted">· select.… or number.…</span></span><input value={f.power_on_entity} list="lr-extra" onChange={(e) => set({ power_on_entity: e.target.value })} /></label>
        </div>
        <p className="small muted">Shown in settings only. RV Central never installs firmware or changes a relay's configuration.</p>
      </details>
      {domain === "switch" && (isNew || entities.some((c) => c.entity_id === f.entity_id && c.used_by === null)) && (
        <label className="check lr-confirm">
          <input type="checkbox" checked={f.confirm_switch_is_light} onChange={(e) => set({ confirm_switch_is_light: e.target.checked })} />
          <span><strong>This switch controls a light.</strong> Switches also run appliances, pumps, heaters and equipment, so RV Central only treats this one as a light once you confirm it.</span>
        </label>
      )}
      <datalist id="lr-rooms">{rooms.map((r) => <option key={r} value={r} />)}</datalist>
    </>
  );
}

/** One light in the registry: state, where it comes from, and its edit form. */
function LightRow({ l, rooms, entities, onDone }: { l: RegistryLight; rooms: string[]; entities: LightCandidate[]; onDone: (m: string) => void }) {
  const qc = useQueryClient();
  const [f, setF] = useState<LightForm | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const changedEntity = f && f.entity_id !== l.entity_id;
  const save = useMutation({
    mutationFn: () => patch(`/api/compass/lighting/lights/${encodeURIComponent(l.key)}`, body(f!, true)),
    onSuccess: () => { setF(null); setErr(null); onDone(`${f!.name} saved.`); qc.invalidateQueries({ queryKey: ["compass"] }); },
    onError: (e) => setErr(errorMessage(e)),
  });
  const remove = useMutation({
    mutationFn: () => api(`/api/compass/lighting/lights/${encodeURIComponent(l.key)}`, { method: "DELETE" }),
    onSuccess: () => { onDone(`${l.name} removed from RV Central. Home Assistant and the device are unchanged.`); qc.invalidateQueries({ queryKey: ["compass"] }); },
    onError: (e) => setErr(errorMessage(e)),
  });
  const fw = l.device_info?.firmware;
  const po = l.device_info?.power_on;
  const hw = [l.manufacturer, l.model].filter(Boolean).join(" ");
  return (
    <details className="pt-tank-edit cp-dev lr-row" onToggle={(e) => { if ((e.target as HTMLDetailsElement).open && !f) setF(formFrom(l)); }}>
      <summary>
        <span className="lr-sum">
          <Bulb on={l.is_on ?? null} unavailable={!l.available} size={24} />
          <span className="lr-sum-text">
            <strong>{l.name}</strong>
            <span className="small muted">{l.room || "No room"} · {l.color_light ? "Color" : l.dimmable ? "Dimmable" : "On/off"} · {stateLabel(l)}</span>
          </span>
          <span className="lr-badges">
            <span className={`badge ${l.source === "compass" ? "" : "lr-ha"}`}>{l.source === "compass" ? "Compass" : hw || "Home Assistant"}{l.integration ? ` · ${l.integration}` : ""}</span>
            {!l.enabled && <span className="badge">Disabled</span>}
            {l.enabled && !l.show_controls && <span className="badge">Hidden from controls</span>}
            {!l.include_in_all && <span className="badge">Not in All lights</span>}
            {!l.floorplan && l.show_floorplan && <span className="badge">Not placed</span>}
            {l.also_used_by && <span className="badge notice">Also in {l.also_used_by}</span>}
          </span>
        </span>
      </summary>
      <p className="small muted lr-entity"><code>{l.entity_id}</code> → {l.domain}.turn_on / {l.domain}.turn_off{l.dimmable ? " with brightness" : ""}</p>
      {l.steps && (
        <p className="small muted lr-entity">
          {l.steps.map((s) => <span key={s.key}>{s.name}: <code>{s.entity_id}</code>{s.found ? "" : " (not found)"}<br /></span>)}
          {l.schedule && <>Override timer: <code>{l.schedule.timer_entity}</code>{l.schedule.available ? "" : " (not available)"}, {l.schedule.minutes} minutes, started before every change<br /></>}
          {l.max_brightness_pct && <>Never brighter than {l.max_brightness_pct}%</>}
        </p>
      )}
      {(fw || po) && (
        <div className="lr-device small">
          {fw && <span><span className="muted">Firmware</span> {!fw.available ? "unavailable" : `${fw.installed_version ?? "?"}${fw.update_available ? ` (update ${fw.latest_version} available in Home Assistant)` : " · up to date"}`}</span>}
          {po && po.kind !== "color_temperature" && <span><span className="muted">Power-on behaviour</span> {po.available ? po.option : "unavailable"}</span>}
        </div>
      )}
      {po?.kind === "color_temperature" && <PowerOnColorTemp d={l} onDone={onDone} />}
      {f && (
        <>
          <LightFields f={f} set={(p) => setF({ ...f, ...p })} rooms={rooms} entities={entities} isNew={Boolean(changedEntity)} />
          {err && <p className="small error">{err}</p>}
          <div className="row">
            <button type="button" className="primary" disabled={save.isPending} onClick={() => save.mutate()}>Save</button>
            <button type="button" onClick={() => { setF(formFrom(l)); setErr(null); }}>Undo changes</button>
            <span className="grow" />
            <button type="button" className="danger" disabled={remove.isPending}
              onClick={() => { if (window.confirm(`Remove ${l.name} from RV Central? It is also taken out of any scene. Nothing changes in Home Assistant.`)) remove.mutate(); }}>Remove</button>
          </div>
        </>
      )}
    </details>
  );
}

/** Discovered light.* and switch.* entities, and the form to add one. */
function AddLight({ entities, rooms, loading, onDone }: { entities: LightCandidate[]; rooms: string[]; loading: boolean; onDone: (m: string) => void }) {
  const qc = useQueryClient();
  const [q, setQ] = useState("");
  const [showAll, setShowAll] = useState(false);
  const [f, setF] = useState<LightForm | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const add = useMutation({
    mutationFn: () => post<{ key: string; also_used_by: string | null }>("/api/compass/lighting/lights", body(f!, false)),
    onSuccess: (r) => {
      onDone(`${f!.name} added.${r.also_used_by ? ` Note: it is also set up in ${r.also_used_by}.` : ""} ${f!.x ? "" : "Place it on the floorplan from the Lighting page (Place icons)."}`);
      setF(null); setErr(null);
      qc.invalidateQueries({ queryKey: ["compass"] });
    },
    onError: (e) => setErr(errorMessage(e)),
  });
  const list = entities.filter((c) => !c.used_by)
    .filter((c) => showAll || c.suggestion !== "switch")
    .filter((c) => !q || `${c.entity_id} ${c.name ?? ""}`.toLowerCase().includes(q.toLowerCase()));
  const hiddenSwitches = entities.filter((c) => !c.used_by && c.suggestion === "switch").length;
  if (f) {
    return (
      <div className="tile lr-add">
        <h3>ADD {f.name.toUpperCase()}</h3>
        <LightFields f={f} set={(p) => setF({ ...f, ...p })} rooms={rooms} entities={entities} isNew />
        {err && <p className="small error">{err}</p>}
        <div className="row">
          <button type="button" className="primary" disabled={add.isPending || (domainOf(f.entity_id) === "switch" && !f.confirm_switch_is_light)} onClick={() => add.mutate()}>Add light</button>
          <button type="button" onClick={() => { setF(null); setErr(null); }}>Cancel</button>
        </div>
      </div>
    );
  }
  return (
    <div className="tile lr-add">
      <div className="row">
        <h3 className="grow">ADD A LIGHT FROM HOME ASSISTANT</h3>
        <input type="search" placeholder="Search entities" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search entities" />
      </div>
      <p className="small muted">Light entities are suggested. Switches are listed only as possible lights: other switches run appliances, pumps and heaters, so you confirm each one. Entities already set up are left out.</p>
      {loading ? <p className="muted small">Looking in Home Assistant…</p> : list.length === 0 ? <p className="muted small">Nothing new found{q ? ` for "${q}"` : ""}.</p> : (
        <ul className="lr-cands">
          {list.map((c) => (
            <li key={c.entity_id}>
              <Bulb on={c.state === "on"} unavailable={!c.available} size={20} />
              <span className="grow lr-cand-text">
                <strong>{c.name ?? c.entity_id}</strong>
                <span className="small muted"><code>{c.entity_id}</code>{c.device_class ? ` · HA class: ${c.device_class}` : ""}{c.available ? "" : " · unavailable"}</span>
              </span>
              <span className={`badge ${c.suggestion === "light" ? "lr-ha" : ""}`}>{c.suggestion === "light" ? "Light" : c.suggestion === "possible_light" ? "Switch · possible light" : "Switch"}</span>
              <button type="button" onClick={() => setF(formFromCandidate(c))}>Add…</button>
            </li>
          ))}
        </ul>
      )}
      {hiddenSwitches > 0 && (
        <label className="check small"><input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} /> <span>Also list {hiddenSwitches} other switch{hiddenSwitches === 1 ? "" : "es"} that don't look like lights</span></label>
      )}
      <button type="button" className="lr-manual" onClick={() => setF(formFromCandidate({ entity_id: "light.", name: "New light", domain: "light", state: null, device_class: null, available: false, dimmable_possible: false, color_possible: false, suggestion: "light", needs_confirmation: false, used_by: null, firmware_entity: null, power_on_entity: null, gd_compass: false }))}>Enter an entity id by hand</button>
    </div>
  );
}

/**
 * Settings › Lighting: one registry for every light, whatever the hardware (Compass, SONOFF/Matter relays,
 * Zigbee bulbs…). Mappings are stored in the RV server's database and apply at once.
 */
export function LightingRegistryPage() {
  const reg = useRegistry();
  const disc = useDiscover(true);
  const [msg, setMsg] = useState<string | null>(null);
  const lights = reg.data?.lights ?? [];
  const entities = disc.data?.entities ?? [];
  const rooms = useMemo(() => [...new Set(lights.map((l) => l.room).filter(Boolean))], [lights]);
  const integrations = useMemo(() => [...new Set(["OneControl", "Matter", "Zigbee", "Z-Wave", "Wi-Fi", ...lights.map((l) => l.integration ?? "").filter(Boolean)])], [lights]);
  return (
    <section className="cp-page lr-page">
      <PageHeader title="Lighting">
        <Link to="/lighting" className="button-link">Open lighting</Link>
      </PageHeader>
      <p className="muted small">Every light in the RV, Compass or any other Home Assistant device, appears as one lighting system: on the Lighting page, the dashboard card, the floorplan, scenes and All lights. Changes apply right away, no restart. To place a light on the floorplan by tapping, use <Link to="/lighting">Lighting › Place icons</Link>.</p>
      {reg.data && !reg.data.lighting_enabled && <p className="notice small">The Lighting submodule is turned off under Modules › Compass Connect.</p>}
      {msg && <p className="small notice">{msg}</p>}
      <datalist id="lr-entities">{entities.map((c) => <option key={c.entity_id} value={c.entity_id}>{c.name ?? ""}</option>)}</datalist>
      <datalist id="lr-integrations">{integrations.map((i) => <option key={i} value={i} />)}</datalist>
      <datalist id="lr-extra">{entities.flatMap((c) => [c.firmware_entity, c.power_on_entity]).filter(Boolean).map((e) => <option key={e!} value={e!} />)}</datalist>
      <h2 className="pt-h2">Lights ({lights.length})</h2>
      {!reg.data ? <p className="muted">{reg.isError ? errorMessage(reg.error) : "Loading…"}</p> : (
        <div className="tile lr-list">
          {[...lights].sort((a, b) => a.order - b.order || a.name.localeCompare(b.name)).map((l) => (
            <LightRow key={l.key} l={l} rooms={rooms} entities={entities} onDone={setMsg} />
          ))}
        </div>
      )}
      <AddLight entities={entities} rooms={rooms} loading={disc.isLoading} onDone={setMsg} />
      <p className="muted small">Removing a light only takes it out of RV Central (and its scenes). Home Assistant and the device keep their configuration. Scenes are edited under Modules › Compass Connect.</p>
    </section>
  );
}
