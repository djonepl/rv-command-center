import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, post, put } from "../../core/api";
import { useSystemInfo } from "../../core/hooks";
import { AwningsStrip } from "../awnings/AwningsCard";
import { DataBadge } from "./DataBadge";
import { useCCSettings, useEquipment } from "./data";
import { tempIn, tempOut, type Units } from "./format";
import type { Equipment, EquipmentConfig, EquipmentKind } from "./types";

const KINDS: { kind: EquipmentKind; label: string }[] = [
  { kind: "tank", label: "Tank (water, waste, propane)" },
  { kind: "battery", label: "Battery (state of charge)" },
  { kind: "power", label: "Power flow (solar, shore, loads)" },
  { kind: "voltage", label: "Voltage" },
  { kind: "temperature", label: "Temperature" },
  { kind: "humidity", label: "Humidity" },
  { kind: "leak", label: "Leak sensor" },
  { kind: "door", label: "Door or hatch sensor" },
  { kind: "status", label: "Status text (inverter, charger…)" },
];
const NUMERIC: EquipmentKind[] = ["tank", "battery", "power", "voltage", "temperature", "humidity"];
const BINARY: EquipmentKind[] = ["leak", "door"];
const THRESHOLDS = ["warn_below", "warn_above", "critical_below", "critical_above"] as const;
const THRESHOLD_LABEL: Record<(typeof THRESHOLDS)[number], string> = {
  warn_below: "Warn at or below", warn_above: "Warn at or above", critical_below: "Critical at or below", critical_above: "Critical at or above",
};

const unitLabel = (kind: EquipmentKind, units: Units) =>
  ({ tank: "%", battery: "%", humidity: "%", power: "W", voltage: "V", temperature: units === "imperial" ? "°F" : "°C" } as Record<string, string>)[kind] ?? "";

interface Draft {
  id?: string;
  name: string;
  kind: EquipmentKind;
  module: "power" | "rv_sensors";
  source_key: string;
  enabled: boolean;
  config: EquipmentConfig;
}

const blank: Draft = { name: "", kind: "tank", module: "rv_sensors", source_key: "", enabled: true, config: {} };

export function EquipmentPage() {
  const all = useQuery<Equipment[]>({ queryKey: ["cc", "equipment", "all"], queryFn: () => api("/api/control-center/equipment/all") });
  const live = useEquipment();
  const units = useCCSettings().data?.units ?? "imperial";
  const qc = useQueryClient();
  const demoMode = useSystemInfo().data?.demo_mode ?? false;
  const [editing, setEditing] = useState<Draft | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState<string | null>(null);
  const items = all.data ?? [];
  const readingOf = (id: string) => live.data?.find((e) => e.id === id)?.reading;
  const refresh = () => qc.invalidateQueries({ queryKey: ["cc"] });

  const run = async (fn: () => Promise<unknown>) => {
    setError(null);
    try {
      await fn();
      refresh();
    } catch (err) {
      setError(errorMessage(err));
    }
  };
  const move = (i: number, d: number) => {
    const ids = items.map((e) => e.id);
    [ids[i], ids[i + d]] = [ids[i + d], ids[i]];
    run(() => post("/api/control-center/equipment/reorder", ids));
  };

  if (editing) return <EquipmentForm draft={editing} units={units} onClose={() => { setEditing(null); refresh(); }} />;

  return (
    <>
      <div className="row cc-toolbar">
        <p className="muted grow">Everything the Control Center shows comes from this list. Add only what your RV has.</p>
        {items.length === 0 && demoMode && <button onClick={() => run(() => post("/api/control-center/equipment/demo"))}>Add demo equipment</button>}
        <button className="primary" onClick={() => setEditing({ ...blank })}>Add equipment</button>
      </div>
      {error && <p className="error">{error}</p>}
      <AwningsStrip />
      <section className="tile list">
        {all.isLoading && <p className="muted">Loading…</p>}
        {!all.isLoading && items.length === 0 && <p className="muted">No equipment yet.</p>}
        {items.map((e, i) => {
          const r = readingOf(e.id);
          return (
            <div key={e.id} className="list-item row">
              <div className="grow">
                <strong>{e.name}</strong> {!e.enabled && <span className="badge">Hidden</span>}
                <div className="muted small">{KINDS.find((k) => k.kind === e.kind)?.label} · {e.module === "power" ? "Power" : "RV sensors"} · id {e.id}</div>
              </div>
              {r && <DataBadge status={r.status} observedAt={r.observed_at} />}
              <button aria-label={`Move ${e.name} up`} disabled={i === 0} onClick={() => move(i, -1)}>↑</button>
              <button aria-label={`Move ${e.name} down`} disabled={i === items.length - 1} onClick={() => move(i, 1)}>↓</button>
              <button onClick={() => setEditing({ id: e.id, name: e.name, kind: e.kind, module: e.module as Draft["module"], source_key: e.source_key ?? "", enabled: e.enabled, config: e.config })}>Edit</button>
              {confirmDelete === e.id ? (
                <button className="danger" onClick={() => run(() => api(`/api/control-center/equipment/${e.id}`, { method: "DELETE" }))}>Confirm delete</button>
              ) : (
                <button onClick={() => setConfirmDelete(e.id)}>Delete</button>
              )}
            </div>
          );
        })}
      </section>
    </>
  );
}

function EquipmentForm({ draft, units, onClose }: { draft: Draft; units: Units; onClose: () => void }) {
  const [d, setD] = useState<Draft>(draft);
  const [error, setError] = useState<string | null>(null);
  const cfg = d.config;
  const setCfg = (patch: Partial<EquipmentConfig>) => setD({ ...d, config: { ...cfg, ...patch } });
  const isTemp = d.kind === "temperature";
  const shown = (v: number | undefined) => (v === undefined ? "" : String(Math.round((isTemp ? tempIn(v, units) : v) * 10) / 10));
  const parsed = (s: string) => (s.trim() === "" ? undefined : isTemp ? tempOut(Number(s), units) : Number(s));

  const save = async () => {
    setError(null);
    const config = Object.fromEntries(Object.entries(cfg).filter(([, v]) => v !== undefined && v !== ""));
    const body = { name: d.name, kind: d.kind, module: d.kind === "status" ? d.module : null, source_key: d.source_key || null, enabled: d.enabled, config };
    try {
      if (d.id) await put(`/api/control-center/equipment/${d.id}`, { ...body, id: d.id });
      else await post("/api/control-center/equipment", body);
      onClose();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  return (
    <section className="tile">
      <h1>{d.id ? `Edit ${draft.name}` : "Add equipment"}</h1>
      <label className="field"><span>Name</span><input value={d.name} onChange={(e) => setD({ ...d, name: e.target.value })} placeholder="e.g. Fresh water" /></label>
      <label className="field"><span>Type</span>
        <select value={d.kind} disabled={!!d.id} onChange={(e) => setD({ ...d, kind: e.target.value as EquipmentKind, config: {} })}>
          {KINDS.map((k) => <option key={k.kind} value={k.kind}>{k.label}</option>)}
        </select>
      </label>
      {d.kind === "status" && (
        <label className="field"><span>Shown with</span>
          <select value={d.module} onChange={(e) => setD({ ...d, module: e.target.value as Draft["module"] })}>
            <option value="power">Power</option><option value="rv_sensors">RV sensors</option>
          </select>
        </label>
      )}
      {d.kind === "tank" && (
        <div className="grid">
          <label className="field"><span>Contents</span>
            <select value={cfg.tank_type ?? ""} onChange={(e) => setCfg({ tank_type: (e.target.value || undefined) as EquipmentConfig["tank_type"] })}>
              <option value="">Choose…</option><option value="fresh">Fresh water</option><option value="gray">Gray water</option>
              <option value="black">Black water</option><option value="propane">Propane</option><option value="other">Other</option>
            </select>
          </label>
          <label className="field"><span>Capacity (optional)</span><input type="number" min={0} value={cfg.capacity ?? ""} onChange={(e) => setCfg({ capacity: e.target.value === "" ? undefined : Number(e.target.value) })} /></label>
          <label className="field"><span>Capacity unit</span><input value={cfg.capacity_unit ?? ""} placeholder="gal, L, lb" onChange={(e) => setCfg({ capacity_unit: e.target.value || undefined })} /></label>
        </div>
      )}
      {d.kind === "power" && (
        <label className="field"><span>Role</span>
          <select value={cfg.role ?? ""} onChange={(e) => setCfg({ role: (e.target.value || undefined) as EquipmentConfig["role"] })}>
            <option value="">Choose…</option><option value="solar">Solar input</option><option value="shore">Shore power</option>
            <option value="generator">Generator</option><option value="load">AC loads</option><option value="dc_load">DC loads</option>
            <option value="inverter">Inverter</option><option value="charger">Charger</option><option value="other">Other</option>
          </select>
        </label>
      )}
      {(d.kind === "temperature" || d.kind === "humidity") && (
        <label className="field"><span>Place</span><input value={cfg.place ?? ""} placeholder="Indoor, Outdoor, Fridge, Bay…" onChange={(e) => setCfg({ place: e.target.value || undefined })} /></label>
      )}
      {NUMERIC.includes(d.kind) && (
        <>
          <h3>ALERT THRESHOLDS ({unitLabel(d.kind, units)}, optional)</h3>
          <div className="grid">
            {THRESHOLDS.map((t) => (
              <label key={t} className="field"><span>{THRESHOLD_LABEL[t]}</span>
                <input type="number" step="any" value={shown(cfg[t] as number | undefined)} onChange={(e) => setCfg({ [t]: parsed(e.target.value) })} />
              </label>
            ))}
          </div>
        </>
      )}
      {BINARY.includes(d.kind) && (
        <label className="field"><span>Raise an alert</span>
          <select value={cfg.alert_when === undefined ? "" : String(cfg.alert_when)} onChange={(e) => setCfg({ alert_when: e.target.value === "" ? undefined : e.target.value === "true" })}>
            <option value="">Never</option>
            <option value="true">{d.kind === "leak" ? "When a leak is detected" : "When open"}</option>
          </select>
        </label>
      )}
      <label className="field"><span>Source (for real integrations later, e.g. a Home Assistant entity id)</span>
        <input value={d.source_key} onChange={(e) => setD({ ...d, source_key: e.target.value })} placeholder="optional" />
      </label>
      <label className="check"><input type="checkbox" checked={d.enabled} onChange={(e) => setD({ ...d, enabled: e.target.checked })} /> Show on the dashboard</label>
      {error && <p className="error">{error}</p>}
      <div className="row">
        <button className="primary" disabled={!d.name.trim()} onClick={save}>Save</button>
        <button onClick={onClose}>Cancel</button>
      </div>
    </section>
  );
}
