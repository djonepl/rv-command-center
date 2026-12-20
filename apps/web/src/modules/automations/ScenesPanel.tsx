import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { errorMessage, post, put } from "../../core/api";
import { useOptions } from "./AutomationsPage";
import { ColorPick } from "./ColorPick";
import { hsToHex } from "./logic";
import type { Options, Scene, SceneLight } from "./types";

function sceneKey(name: string, taken: string[]): string {
  const base = name.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 24) || "scene";
  let key = base;
  for (let n = 2; taken.includes(key); n++) key = `${base}_${n}`;
  return key;
}

/** Lighting scenes: a set of lights, each on or off, with brightness and (color lights) a color. */
export function ScenesPanel() {
  const q = useOptions();
  const qc = useQueryClient();
  const [editing, setEditing] = useState<{ index: number | null; scene: Scene } | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  if (!q.data) return <p className="muted">Loading…</p>;
  const opts = q.data;
  const scenes = opts.scenes;
  const saveAll = async (next: Scene[]) => {
    await put("/api/compass/scenes", { scenes: next });
    await qc.invalidateQueries({ queryKey: ["automations"] });
    await qc.invalidateQueries({ queryKey: ["compass"] });
  };
  if (editing) {
    return <SceneEditor opts={opts} scene={editing.scene} isNew={editing.index === null}
      onCancel={() => setEditing(null)}
      onDelete={editing.index === null ? undefined : async () => { await saveAll(scenes.filter((_, j) => j !== editing.index)); setEditing(null); }}
      onSave={async (sc) => {
        const next = editing.index === null ? [...scenes, sc] : scenes.map((x, j) => (j === editing.index ? sc : x));
        await saveAll(next);
        setEditing(null);
      }} />;
  }
  return (
    <div className="tile list">
      <p className="muted">
        A scene sets the lights it lists, each on or off, at a brightness and, for color lights, in a color. Run it from
        the Lighting page and the dashboard, or from an automation ("at sunset, run Evening").
      </p>
      {opts.lights.length === 0 && <p className="notice small">No lights yet. Add them under Settings › Lighting.</p>}
      <div className="row">
        <button className="primary" disabled={opts.lights.length === 0}
          onClick={() => setEditing({ index: null, scene: { key: "", name: "", icon: "", order: (scenes.length + 1) * 10, actions: [] } })}>+ New scene</button>
      </div>
      {msg && <p className="small notice">{msg}</p>}
      {scenes.length === 0 && <p className="muted">No scenes yet.</p>}
      {scenes.map((sc, i) => (
        <div key={sc.key} className="list-item rule-row">
          <div className="row">
            <strong className="grow">{sc.name}</strong>
            <button onClick={() => setEditing({ index: i, scene: structuredClone(sc) })}>Edit</button>
            <button onClick={async () => {
              setMsg(null);
              try {
                const res = await post<{ sent: string[]; skipped: { name: string; reason: string | null }[]; errors: string[] }>(`/api/compass/scenes/${encodeURIComponent(sc.key)}/activate`);
                setMsg(`${sc.name}: ${res.sent.length} light${res.sent.length === 1 ? "" : "s"} set${res.skipped.length ? `, skipped ${res.skipped.map((s) => s.name).join(", ")}` : ""}${res.errors.length ? `. ${res.errors.join("; ")}` : "."}`);
              } catch (err) { setMsg(errorMessage(err)); }
            }}>Run</button>
          </div>
          <div className="small muted au-scene-lights">
            {sc.actions.map((a) => {
              const l = opts.lights.find((x) => x.key === a.device);
              return (
                <span key={a.device} className="au-scene-light">
                  {a.hs_color && <span className="au-swatch" style={{ background: hsToHex(a.hs_color) }} aria-hidden="true" />}
                  {l?.name ?? a.device} {a.on ? `on${a.brightness_pct ? ` ${a.brightness_pct}%` : ""}${a.color_temp_kelvin ? ` ${a.color_temp_kelvin} K` : ""}` : "off"}
                </span>
              );
            })}
          </div>
        </div>
      ))}
    </div>
  );
}

function SceneEditor({ opts, scene, isNew, onSave, onCancel, onDelete }: {
  opts: Options; scene: Scene; isNew: boolean; onSave: (s: Scene) => Promise<void>; onCancel: () => void; onDelete?: () => Promise<void>;
}) {
  const [sc, setSc] = useState<Scene>(scene);
  const [error, setError] = useState<string | null>(null);
  const byDevice = new Map(sc.actions.map((a) => [a.device, a]));
  const setLight = (device: string, patch: Partial<SceneLight> | null) => {
    if (patch === null) { setSc({ ...sc, actions: sc.actions.filter((a) => a.device !== device) }); return; }
    const cur = byDevice.get(device);
    const next = { device, on: true, brightness_pct: null, hs_color: null, color_temp_kelvin: null, ...cur, ...patch };
    setSc({ ...sc, actions: cur ? sc.actions.map((a) => (a.device === device ? next : a)) : [...sc.actions, next] });
  };
  const save = async () => {
    const key = isNew ? sceneKey(sc.name, opts.scenes.map((s) => s.key)) : sc.key;
    try { await onSave({ ...sc, key }); } catch (err) { setError(errorMessage(err)); }
  };
  return (
    <form className="tile settings au-editor" onSubmit={(e) => { e.preventDefault(); save(); }}>
      <h2>{isNew ? "New scene" : "Edit scene"}</h2>
      <label className="field"><span>Name</span><input required maxLength={40} value={sc.name} onChange={(e) => setSc({ ...sc, name: e.target.value })} placeholder="Movie night" /></label>
      <p className="muted small">Tick the lights this scene sets. Lights left unticked are not touched.</p>
      {opts.lights.map((l) => {
        const a = byDevice.get(l.key);
        return (
          <div key={l.key} className={`au-block ${a ? "" : "au-off"}`}>
            <div className="row">
              <label className="check grow"><input type="checkbox" checked={!!a} onChange={(e) => setLight(l.key, e.target.checked ? { on: true } : null)} />
                <span>{l.name}{l.room ? <span className="muted"> · {l.room}</span> : null}</span></label>
              {a && (
                <select value={a.on ? "on" : "off"} aria-label={`${l.name} on or off`}
                  onChange={(e) => setLight(l.key, e.target.value === "on" ? { on: true } : { on: false, brightness_pct: null, hs_color: null, color_temp_kelvin: null })}>
                  <option value="on">on</option><option value="off">off</option>
                </select>
              )}
              {a?.on && l.dimmable && (
                <input type="number" className="au-num" min={1} max={100} value={a.brightness_pct ?? ""} placeholder="%" aria-label={`${l.name} brightness`}
                  onChange={(e) => setLight(l.key, { brightness_pct: e.target.value ? Number(e.target.value) : null })} />
              )}
            </div>
            {a?.on && <ColorPick light={l} presets={opts.presets} value={a} onChange={(v) => setLight(l.key, v)} />}
          </div>
        );
      })}
      {error && <p className="error">{error}</p>}
      <div className="row">
        <button className="primary" disabled={!sc.name.trim()}>Save</button>
        <button type="button" onClick={onCancel}>Cancel</button>
        <span className="grow" />
        {onDelete && <button type="button" className="danger" onClick={() => onDelete().catch((err) => setError(errorMessage(err)))}>Delete</button>}
      </div>
    </form>
  );
}
