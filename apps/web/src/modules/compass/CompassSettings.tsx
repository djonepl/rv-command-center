import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, put } from "../../core/api";
import { useHAEntities } from "../homeassistant/data";
import { isDimmable, useCompass, useCompassKinds } from "./data";
import type { KindDef } from "./types";

interface Device {
  key: string; kind: string; entity_id: string; name: string; room: string; icon: string;
  installed: "installed" | "not_installed" | "unverified"; enabled: boolean; dashboard: boolean; order: number;
  floorplan: { x: number; y: number } | null; view_role: string; control_role: string | null; notify: boolean;
  tank_type: string | null; capacity_gal: number | null; low_pct: number | null; approaching_pct: number | null; full_pct: number | null;
  keep_days: number; alerts: boolean;
}
interface SceneAction { device: string; on: boolean; brightness_pct: number | null; hs_color?: [number, number] | null; color_temp_kelvin?: number | null }
interface Scene { key: string; name: string; icon: string; order: number; actions: SceneAction[] }
interface Values {
  submodules: Record<string, { enabled: boolean }>;
  devices: Device[];
  gateway: Record<string, string | null>;
  scenes: Scene[];
  require_healthy_gateway: boolean;
  command_timeout_seconds: number;
  detect_events: boolean;
  settle_minutes: number;
  entity_prefix: string;
}

const INSTALLED = { installed: "Installed", unverified: "Unverified", not_installed: "Not installed" };
const num = (v: string) => (v === "" ? null : Number(v));

/**
 * Compass Connect settings: submodules, every device (name, room, installed, shown, permissions,
 * tank details) and the gateway health entities. Changes only affect RV Central, never the
 * Lippert controller.
 */
export function CompassSettings() {
  const qc = useQueryClient();
  const settings = useQuery<{ values: Values }>({ queryKey: ["module-settings", "compass"], queryFn: () => api("/api/modules/compass/settings") });
  const info = useCompassKinds().data;
  const live = useCompass(true, true).data;
  const entities = useHAEntities({ q: "", domain: "", device_class: "", unit: "", limit: 5000 });
  const [draft, setDraft] = useState<Values | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [newKind, setNewKind] = useState("dimmable_light");
  useEffect(() => {
    if (settings.data && !draft) setDraft(structuredClone(settings.data.values));
  }, [settings.data, draft]);
  const save = useMutation({
    mutationFn: () => put<{ values: Values }>("/api/modules/compass/settings", draft),
    onSuccess: (data) => {
      qc.setQueryData(["module-settings", "compass"], data);
      setDraft(structuredClone(data.values));
      setMsg("Saved.");
      qc.invalidateQueries({ queryKey: ["compass"] });
    },
    onError: (err) => setMsg(errorMessage(err)),
  });
  if (!draft || !info) return <p className="muted">Loading settings…</p>;

  const kinds = new Map(info.kinds.map((k) => [k.key, k]));
  const byId = new Map((entities.data?.items ?? []).map((e) => [e.entity_id, e]));
  const setDevice = (key: string, patch: Partial<Device>) =>
    setDraft({ ...draft, devices: draft.devices.map((d) => (d.key === key ? { ...d, ...patch } : d)) });
  const missingDefaults = info.default_devices.filter((d) => !draft.devices.some((x) => x.key === d.key || x.entity_id === d.entity_id));

  const entityHint = (value: string | null) => {
    if (!value || !entities.data) return null;
    const e = byId.get(value);
    return <small className={e ? (e.available ? "good" : "notice") : "error"}>{e ? `${e.name ?? ""}: ${e.state}${e.unit ? ` ${e.unit}` : ""}` : "Not found in Home Assistant (discover entities, or check the id)."}</small>;
  };

  const addDevice = () => {
    const kind = kinds.get(newKind)!;
    let n = draft.devices.length + 1;
    while (draft.devices.some((d) => d.key === `${kind.key.split("_")[0]}_${n}`)) n++;
    const d: Device = {
      key: `${kind.key.split("_")[0]}_${n}`, kind: kind.key, entity_id: `${kind.domain}.`, name: `${kind.label} ${n}`, room: "", icon: "",
      installed: "unverified", enabled: true, dashboard: true, order: (draft.devices.length + 1) * 10, floorplan: null,
      view_role: "viewer", control_role: null, notify: false, tank_type: kind.key === "holding_tank" ? "fresh" : null,
      capacity_gal: null, low_pct: null, approaching_pct: null, full_pct: null, keep_days: 90, alerts: true,
    };
    setDraft({ ...draft, devices: [...draft.devices, d] });
  };

  // A plain function (not a component) so inputs keep focus while typing.
  const deviceEditor = (d: Device, kind: KindDef) => (
    <details key={d.key} className="pt-tank-edit cp-dev">
      <summary>
        <strong>{d.name}</strong> <span className="muted small">· {kind.label}{d.room ? ` · ${d.room}` : ""}</span>
        {!d.enabled && <span className="badge">Hidden</span>} {d.installed !== "installed" && <span className="badge">{INSTALLED[d.installed]}</span>}
      </summary>
      <div className="pt-form-grid">
        <label className="field"><span>Display name</span><input value={d.name} maxLength={60} onChange={(e) => setDevice(d.key, { name: e.target.value })} /></label>
        <label className="field"><span>Room or location</span><input value={d.room} maxLength={40} list="cp-rooms" onChange={(e) => setDevice(d.key, { room: e.target.value })} /></label>
        <label className="field"><span>Installed in this RV</span>
          <select value={d.installed} onChange={(e) => setDevice(d.key, { installed: e.target.value as Device["installed"] })}>
            {Object.entries(INSTALLED).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
        </label>
        <label className="field"><span>Display order</span><input type="number" value={d.order} onChange={(e) => setDevice(d.key, { order: Number(e.target.value) })} /></label>
        <label className="field"><span>Who can see it</span>
          <select value={d.view_role} onChange={(e) => setDevice(d.key, { view_role: e.target.value })}>
            {info.roles.map((r) => <option key={r} value={r}>{r}</option>)}
          </select>
        </label>
        {kind.controls.length > 0 && (
          <label className="field"><span>Who can control it</span>
            <select value={d.control_role ?? ""} onChange={(e) => setDevice(d.key, { control_role: e.target.value || null })}>
              <option value="">Default ({kind.default_control_role} and up)</option>
              {info.roles.map((r) => <option key={r} value={r}>{r} and up</option>)}
              <option value="none">Nobody (monitor only)</option>
            </select>
          </label>
        )}
        <label className="field"><span>Icon (empty = {kind.icon})</span><input value={d.icon} maxLength={32} onChange={(e) => setDevice(d.key, { icon: e.target.value })} /></label>
      </div>
      <label className="field">
        <span>Home Assistant entity <span className="muted">· {kind.domain}.…</span></span>
        <input list="cp-entities" value={d.entity_id} onChange={(e) => setDevice(d.key, { entity_id: e.target.value })} />
        {entityHint(d.entity_id)}
      </label>
      {d.kind === "holding_tank" && (
        <div className="pt-form-grid">
          <label className="field"><span>Tank type</span>
            <select value={d.tank_type ?? "fresh"} onChange={(e) => setDevice(d.key, { tank_type: e.target.value, low_pct: null, approaching_pct: null, full_pct: null })}>
              {info.tank_types.map((t) => <option key={t} value={t}>{t}</option>)}
            </select>
          </label>
          <label className="field"><span>This tank's capacity (gal, only if verified)</span>
            <input type="number" step="any" min={0} value={d.capacity_gal ?? ""} placeholder="unknown" onChange={(e) => setDevice(d.key, { capacity_gal: num(e.target.value) })} />
          </label>
          {d.tank_type === "fresh" ? (
            <label className="field"><span>Low at or below (%)</span><input type="number" min={0} max={100} value={d.low_pct ?? ""} onChange={(e) => setDevice(d.key, { low_pct: num(e.target.value) })} /></label>
          ) : (
            <>
              <label className="field"><span>Approaching full at or above (%)</span><input type="number" min={0} max={100} value={d.approaching_pct ?? ""} onChange={(e) => setDevice(d.key, { approaching_pct: num(e.target.value) })} /></label>
              <label className="field"><span>Full at or above (%)</span><input type="number" min={0} max={100} value={d.full_pct ?? ""} onChange={(e) => setDevice(d.key, { full_pct: num(e.target.value) })} /></label>
            </>
          )}
          <label className="field"><span>Keep history (days)</span><input type="number" min={1} value={d.keep_days} onChange={(e) => setDevice(d.key, { keep_days: Number(e.target.value) })} /></label>
          <label className="check"><input type="checkbox" checked={d.alerts ?? true} onChange={(e) => setDevice(d.key, { alerts: e.target.checked })} /> <span>Raise alerts for this tank</span></label>
        </div>
      )}
      <div className="row">
        <label className="check"><input type="checkbox" checked={d.enabled} onChange={(e) => setDevice(d.key, { enabled: e.target.checked })} /> <span>Enabled</span></label>
        <label className="check"><input type="checkbox" checked={d.dashboard} onChange={(e) => setDevice(d.key, { dashboard: e.target.checked })} /> <span>On the dashboard</span></label>
        <label className="check grow"><input type="checkbox" checked={d.notify} onChange={(e) => setDevice(d.key, { notify: e.target.checked })} /> <span>Notifications</span></label>
        <button type="button" className="danger" onClick={() => setDraft({ ...draft, devices: draft.devices.filter((x) => x.key !== d.key) })}>Remove</button>
      </div>
    </details>
  );


  const lights = draft.devices.filter((d) => kinds.get(d.kind)?.submodule === "lighting");
  const scenes = draft.scenes ?? [];
  const setScene = (i: number, patch: Partial<Scene>) => setDraft({ ...draft, scenes: scenes.map((sc, j) => (j === i ? { ...sc, ...patch } : sc)) });
  const newSceneKey = () => { let n = scenes.length + 1; while (scenes.some((sc) => sc.key === `scene_${n}`)) n++; return `scene_${n}`; };
  const captureScene = () => {
    // "Save current lights as a scene": every enabled light as it is right now.
    const actions = (live?.devices ?? []).filter((v) => v.submodule === "lighting" && v.available && v.is_on != null && lights.some((l) => l.key === v.key))
      .map((v) => ({ device: v.key, on: Boolean(v.is_on), brightness_pct: v.is_on && isDimmable(v) ? v.brightness_pct ?? null : null }));
    setDraft({ ...draft, scenes: [...scenes, { key: newSceneKey(), name: "New scene", icon: "", order: (scenes.length + 1) * 10, actions }] });
  };
  return (
    <form className="settings" onSubmit={(e) => { e.preventDefault(); setMsg(null); save.mutate(); }}>
      <datalist id="cp-entities">{(entities.data?.items ?? []).filter((e) => e.entity_id.includes("compass") || e.entity_id.includes("onecontrol")).map((e) => <option key={e.entity_id} value={e.entity_id}>{e.name}</option>)}</datalist>
      <datalist id="cp-rooms">{[...new Set(draft.devices.map((d) => d.room).filter(Boolean))].map((r) => <option key={r} value={r} />)}</datalist>
      <p className="muted small">Readings and commands go through Home Assistant (OneControl integration). The controller advertises equipment that may not be installed: mark it here. These settings only change RV Central, never the Lippert controller. Slides, awnings, leveling and the generator are always monitoring only.</p>
      <p className="small">Lights from any Home Assistant integration (SONOFF, Matter, Zigbee…) are added and mapped under <a href="/settings/lighting">Settings › Lighting</a>. They share the lighting settings below.</p>
      <h3>SUBMODULES</h3>
      <div className="pt-form-grid">
        {Object.entries(info.submodules).map(([k, label]) => (
          <label key={k} className="check"><input type="checkbox" checked={draft.submodules[k]?.enabled ?? false}
            onChange={(e) => setDraft({ ...draft, submodules: { ...draft.submodules, [k]: { enabled: e.target.checked } } })} /> <span>{label}</span></label>
        ))}
      </div>
      {Object.entries(info.submodules).filter(([k]) => k !== "gateway").map(([sub, label]) => {
        const items = draft.devices.filter((d) => kinds.get(d.kind)?.submodule === sub).sort((a, b) => a.order - b.order);
        if (items.length === 0) return null;
        return (
          <div key={sub} className={draft.submodules[sub]?.enabled ? "" : "muted"}>
            <h3>{label.toUpperCase()} ({items.length}){draft.submodules[sub]?.enabled ? "" : " · off"}</h3>
            {items.map((d) => deviceEditor(d, kinds.get(d.kind)!))}
          </div>
        );
      })}
      <div className="row">
        <select value={newKind} onChange={(e) => setNewKind(e.target.value)} aria-label="Kind of device to add">
          {info.kinds.map((k) => <option key={k.key} value={k.key}>{k.label}</option>)}
        </select>
        <button type="button" onClick={addDevice}>Add device</button>
        {missingDefaults.length > 0 && (
          <button type="button" onClick={() => setDraft({ ...draft, devices: [...draft.devices, ...(missingDefaults as unknown as Device[])] })}>
            Add {missingDefaults.length} missing default device{missingDefaults.length === 1 ? "" : "s"}
          </button>
        )}
      </div>
      <h3>FLOORPLAN</h3>
      <FloorplanUpload current={live?.floorplan ?? null} onDone={(m) => { setMsg(m); qc.invalidateQueries({ queryKey: ["compass"] }); }} />
      <h3>LIGHTING SCENES ({scenes.length})</h3>
      <p className="muted small">A scene only switches the lights it lists. Pumps, heaters, the generator and everything else can never be part of one. Colors for color lights, and automations that run scenes, are under <a href="/automations">Automations</a>.</p>
      {scenes.map((sc, i) => (
        <details key={i} className="pt-tank-edit cp-dev">
          <summary><strong>{sc.name}</strong> <span className="muted small">· {sc.actions.length} light{sc.actions.length === 1 ? "" : "s"}</span></summary>
          <div className="pt-form-grid">
            <label className="field"><span>Name</span><input value={sc.name} maxLength={40} onChange={(e) => setScene(i, { name: e.target.value })} /></label>
            <label className="field"><span>Display order</span><input type="number" value={sc.order} onChange={(e) => setScene(i, { order: Number(e.target.value) })} /></label>
          </div>
          <table className="pt-table small">
            <thead><tr><th>Light</th><th>In scene</th><th>State</th><th>Brightness</th></tr></thead>
            <tbody>
              {lights.map((l) => {
                const a = sc.actions.find((x) => x.device === l.key);
                const setA = (patch: Partial<SceneAction> | null) => setScene(i, {
                  actions: patch === null ? sc.actions.filter((x) => x.device !== l.key)
                    : a ? sc.actions.map((x) => (x.device === l.key ? { ...x, ...patch } : x)) : [...sc.actions, { device: l.key, on: true, brightness_pct: null, ...patch }],
                });
                return (
                  <tr key={l.key}>
                    <td>{l.name}</td>
                    <td><input type="checkbox" checked={Boolean(a)} aria-label={`${l.name} in ${sc.name}`} onChange={(e) => setA(e.target.checked ? {} : null)} /></td>
                    <td>{a && <select value={a.on ? "on" : "off"} onChange={(e) => setA({ on: e.target.value === "on", brightness_pct: e.target.value === "on" ? a.brightness_pct : null })}><option value="on">On</option><option value="off">Off</option></select>}</td>
                    <td>{a && a.on && (l.kind === "dimmable_light" || l.kind === "color_light") && (
                      <input type="number" min={1} max={100} placeholder="previous" value={a.brightness_pct ?? ""} style={{ width: 90 }}
                        onChange={(e) => setA({ brightness_pct: e.target.value === "" ? null : Math.max(1, Math.min(100, Number(e.target.value))) })} />
                    )}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <div className="row"><span className="grow" /><button type="button" className="danger" onClick={() => setDraft({ ...draft, scenes: scenes.filter((_, j) => j !== i) })}>Remove scene</button></div>
        </details>
      ))}
      <div className="row">
        <button type="button" onClick={() => setDraft({ ...draft, scenes: [...scenes, { key: newSceneKey(), name: "New scene", icon: "", order: (scenes.length + 1) * 10, actions: [] }] })}>Add scene</button>
        <button type="button" onClick={captureScene} disabled={!live}>Save current lights as a scene</button>
      </div>
      <h3>GATEWAY HEALTH ENTITIES</h3>
      {Object.entries(info.gateway).map(([role, g]) => (
        <label key={role} className="field">
          <span>{g.label} <span className="muted">· {g.domain}.…</span></span>
          <input list="cp-entities" value={draft.gateway[role] ?? ""} placeholder={info.default_gateway[role]}
            onChange={(e) => setDraft({ ...draft, gateway: { ...draft.gateway, [role]: e.target.value || null } })} />
          {entityHint(draft.gateway[role])}
        </label>
      ))}
      <h3>COMMANDS</h3>
      <label className="check"><input type="checkbox" checked={draft.require_healthy_gateway} onChange={(e) => setDraft({ ...draft, require_healthy_gateway: e.target.checked })} /> <span>Only allow commands while the gateway is connected, authenticated and healthy</span></label>
      <label className="field"><span>Wait for Home Assistant to report a command's result (seconds)</span>
        <input type="number" min={3} max={120} value={draft.command_timeout_seconds} onChange={(e) => setDraft({ ...draft, command_timeout_seconds: Number(e.target.value) })} />
      </label>
      <h3>DUMPS, REFILLS AND DIAGNOSTICS</h3>
      <label className="check"><input type="checkbox" checked={draft.detect_events} onChange={(e) => setDraft({ ...draft, detect_events: e.target.checked })} /> <span>Infer tank dumps and fresh-water refills from the level history (always marked inferred)</span></label>
      <label className="field"><span>A level must hold this long before it counts (minutes)</span>
        <input type="number" min={5} max={240} value={draft.settle_minutes} onChange={(e) => setDraft({ ...draft, settle_minutes: Number(e.target.value) })} />
      </label>
      <label className="field"><span>Advanced diagnostics: also list Home Assistant entities whose id contains</span>
        <input value={draft.entity_prefix} maxLength={60} onChange={(e) => setDraft({ ...draft, entity_prefix: e.target.value })} />
      </label>
      {msg && <p className="small">{msg}</p>}
      <div className="row">
        <button className="primary" disabled={save.isPending}>Save Compass settings</button>
        <button type="button" onClick={() => { setDraft(structuredClone(settings.data!.values)); setMsg(null); }}>Undo changes</button>
      </div>
    </form>
  );
}

/** Upload or replace the floorplan image (sent as-is; stored on the RV server, not in the code). */
function FloorplanUpload({ current, onDone }: { current: { width: number; height: number; version: number } | null; onDone: (m: string) => void }) {
  const [busy, setBusy] = useState(false);
  const upload = async (file: File | undefined) => {
    if (!file) return;
    setBusy(true);
    try {
      const r = await fetch("/api/compass/floorplan", { method: "PUT", body: file, credentials: "same-origin", headers: { "Content-Type": file.type || "application/octet-stream" } });
      const body = await r.json().catch(() => ({}));
      onDone(r.ok ? `Floorplan saved (${body.width} × ${body.height}). Place the icons on the Lighting page.` : body.detail?.message ?? `Upload failed (HTTP ${r.status}).`);
    } catch (err) {
      onDone(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };
  const remove = async () => {
    if (!window.confirm("Remove the floorplan image? Icon positions are kept.")) return;
    await api("/api/compass/floorplan", { method: "DELETE" }).then(() => onDone("Floorplan removed."), (err) => onDone(errorMessage(err)));
  };
  return (
    <div className="cp-fp-upload">
      {current ? <img src={`/api/compass/floorplan?v=${current.version}`} alt="Current floorplan" /> : <p className="muted small">No floorplan uploaded yet.</p>}
      <div className="row">
        <label className="button-link" style={{ cursor: "pointer" }}>
          <input type="file" accept="image/png,image/jpeg,image/webp" hidden disabled={busy} onChange={(e) => { upload(e.target.files?.[0]); e.target.value = ""; }} />
          {current ? "Replace image" : "Upload image"}
        </label>
        {current && <button type="button" onClick={remove}>Remove</button>}
        <span className="small muted">PNG, JPEG or WebP, up to 8 MB. Icon positions are kept when you replace it.</span>
      </div>
    </div>
  );
}
