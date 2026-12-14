import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, put } from "../../core/api";
import { useHAEntities } from "../homeassistant/data";
import { useTBBKinds } from "./data";
import type { KindDef } from "./types";

interface Device {
  key: string; name: string; model: string; kind: string; entities: Record<string, string | null>; rated_power_w: number | null; enabled: boolean;
}
type Values = Record<string, unknown> & { devices: Device[] };

const NUMBERS: { key: string; label: string }[] = [
  { key: "online_within_seconds", label: "Online: device communicated within (seconds)" },
  { key: "stale_after_seconds", label: "Stale: no communication for (seconds); degraded in between" },
  { key: "fallback_stale_seconds", label: "Devices without a communication entity: stale after (seconds)" },
  { key: "sample_seconds", label: "History: store a sample every (seconds)" },
  { key: "keep_days", label: "History: keep (days)" },
];

const blankDevice = (n: number, kind: KindDef): Device => ({
  key: `${kind.key.split("_")[0]}${n}`, name: `${kind.label} ${n}`, model: "", kind: kind.key, enabled: true, rated_power_w: null,
  entities: Object.fromEntries(kind.measures.map((m) => [m.key, null])),
});

/** TBB Power settings: devices, their kind and the Home Assistant entity for each measurement. */
export function TbbSettings() {
  const qc = useQueryClient();
  const settings = useQuery<{ values: Values }>({ queryKey: ["module-settings", "tbb_power"], queryFn: () => api("/api/modules/tbb_power/settings") });
  const kinds = useTBBKinds().data?.kinds ?? [];
  const sensors = useHAEntities({ q: "", domain: "sensor", device_class: "", unit: "", limit: 5000 });
  const [draft, setDraft] = useState<Values | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  useEffect(() => {
    if (settings.data && !draft) setDraft(structuredClone(settings.data.values));
  }, [settings.data, draft]);
  const save = useMutation({
    mutationFn: () => put<{ values: Values }>("/api/modules/tbb_power/settings", draft),
    onSuccess: (data) => {
      qc.setQueryData(["module-settings", "tbb_power"], data);
      setDraft(structuredClone(data.values));
      setMsg("Saved.");
      qc.invalidateQueries({ queryKey: ["tbb"] });
    },
    onError: (err) => setMsg(errorMessage(err)),
  });
  if (!draft || kinds.length === 0) return <p className="muted">Loading settings…</p>;

  const byId = new Map((sensors.data?.items ?? []).map((e) => [e.entity_id, e]));
  const setDevice = (i: number, patch: Partial<Device>) =>
    setDraft({ ...draft, devices: draft.devices.map((d, j) => (j === i ? { ...d, ...patch } : d)) });

  return (
    <form className="settings" onSubmit={(e) => { e.preventDefault(); setMsg(null); save.mutate(); }}>
      <datalist id="tbb-ha-sensors">
        {(sensors.data?.items ?? []).map((e) => <option key={e.entity_id} value={e.entity_id}>{e.name}</option>)}
      </datalist>
      <p className="muted small">Readings come from the TBB Power integration in Home Assistant, using the Home Assistant module's connection. Monitoring only. Leave an entity empty when the device or integration does not have it.</p>
      <h3>DEVICES ({draft.devices.length})</h3>
      {draft.devices.map((d, i) => {
        const kind = kinds.find((k) => k.key === d.kind) ?? kinds[0];
        return (
          <fieldset key={i} className="pt-tank-edit">
            <legend>{d.name || `Device ${i + 1}`}</legend>
            <div className="pt-form-grid">
              <label className="field"><span>Display name</span><input value={d.name} maxLength={60} onChange={(e) => setDevice(i, { name: e.target.value })} /></label>
              <label className="field"><span>Model</span><input value={d.model} maxLength={40} onChange={(e) => setDevice(i, { model: e.target.value })} /></label>
              <label className="field"><span>Kind</span>
                <select value={d.kind} onChange={(e) => setDevice(i, { kind: e.target.value, entities: {} })}>
                  {kinds.map((k) => <option key={k.key} value={k.key}>{k.label}</option>)}
                </select>
              </label>
              <label className="field"><span>Short id (history is kept under it)</span><input value={d.key} maxLength={24} pattern="[a-z0-9_\-]+" onChange={(e) => setDevice(i, { key: e.target.value })} /></label>
              <label className="field"><span>Nominal capacity (W, from the nameplate)</span><input type="number" step="any" value={d.rated_power_w ?? ""} onChange={(e) => setDevice(i, { rated_power_w: e.target.value === "" ? null : Number(e.target.value) })} /></label>
            </div>
            {kind.measures.map((m, j) => {
              const value = d.entities[m.key] ?? "";
              const e = value ? byId.get(value) : undefined;
              return (
                <div key={m.key}>
                {m.role === "diagnostic" && kind.measures[j - 1]?.role !== "diagnostic" && (
                  <p className="small"><strong>Communication diagnostics</strong> <span className="muted">· the last successful communication entity sets the device status</span></p>
                )}
                <label className="field">
                  <span>{m.label} entity{m.unit_hint && <span className="muted"> · usually {m.unit_hint}</span>}</span>
                  <input list="tbb-ha-sensors" value={value} placeholder="sensor.… (leave empty if the device has none)"
                    onChange={(ev) => setDevice(i, { entities: { ...d.entities, [m.key]: ev.target.value || null } })} />
                  {value && sensors.data && (
                    <small className={e ? (e.available ? "good" : "notice") : "error"}>
                      {e ? `${e.name ?? ""}: ${e.state}${e.unit ? ` ${e.unit}` : ""}` : "Not found in Home Assistant (discover entities, or check the id)."}
                    </small>
                  )}
                </label>
                </div>
              );
            })}
            <div className="row">
              <label className="check grow"><input type="checkbox" checked={d.enabled} onChange={(e) => setDevice(i, { enabled: e.target.checked })} /> <span>Show this device</span></label>
              {Object.keys(kind.defaults).length > 0 && (
                <button type="button" onClick={() => setDevice(i, { entities: { ...kind.defaults } })}>Use TBB Power default entities</button>
              )}
              <button type="button" className="danger" onClick={() => setDraft({ ...draft, devices: draft.devices.filter((_, j) => j !== i) })}>Remove device</button>
            </div>
          </fieldset>
        );
      })}
      {draft.devices.length < 12 && (
        <button type="button" onClick={() => setDraft({ ...draft, devices: [...draft.devices, blankDevice(draft.devices.length + 1, kinds[0])] })}>Add device</button>
      )}
      <h3>STATUS AND HISTORY</h3>
      <div className="pt-form-grid">
        {NUMBERS.map((n) => (
          <label key={n.key} className="field">
            <span>{n.label}</span>
            <input type="number" step="1" value={String(draft[n.key] ?? "")} onChange={(e) => setDraft({ ...draft, [n.key]: e.target.value === "" ? null : Number(e.target.value) })} />
          </label>
        ))}
      </div>
      <p className="muted small">How often live values are read is set on the Home Assistant module ("Read live entities every", 5 s by default).</p>
      {msg && <p className="small">{msg}</p>}
      <div className="row">
        <button className="primary" disabled={save.isPending}>Save TBB Power settings</button>
        <button type="button" onClick={() => { setDraft(structuredClone(settings.data!.values)); setMsg(null); }}>Undo changes</button>
      </div>
    </form>
  );
}
