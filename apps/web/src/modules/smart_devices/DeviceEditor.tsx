import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, patch, post } from "../../core/api";
import { useModules } from "../../core/hooks";
import { SmartIcon } from "./SmartIcon";
import { Modal } from "./DeviceViews";
import { useDiscover, useSmartTypes } from "./data";
import type { Candidate, DeviceConfig, Display, Entities, SmartDevice, TypesInfo } from "./types";
import type { LightCandidate } from "../compass/types";

const LIGHT_TYPES = [
  { key: "color", label: "RGB / color light" },
  { key: "color_temp", label: "Color temperature light" },
  { key: "dimmable", label: "Dimmable light" },
  { key: "onoff", label: "On/off light" },
] as const;

const DEFAULT_DISPLAY: Display = { size: "m", text_scale: 1, mode: "compact", show_label: false, show_value: true };

interface Draft {
  name: string; room: string; device_type: string; manufacturer: string; model: string; integration: string;
  ha_device_id: string | null; entities: Entities; config: Partial<DeviceConfig>; enabled: boolean;
}

function fromCandidate(c: Candidate): Draft {
  const entities: Entities = {};
  for (const [role, ids] of Object.entries(c.entities)) entities[role] = role === "identify" ? ids : ids[0];
  return {
    name: c.name, room: c.area, device_type: c.suggested_type ?? "climate", manufacturer: c.manufacturer, model: c.model,
    integration: c.integration, ha_device_id: c.ha_device_id, entities, config: {}, enabled: true,
  };
}

/** Entities that fit one role, for choosing or overriding an association by hand. */
function RoleField({ role, label, multiple, value, suggestions, onChange }: {
  role: string; label: string; multiple: boolean; value: string | string[] | undefined; suggestions: string[]; onChange: (v: string | string[] | undefined) => void;
}) {
  const [q, setQ] = useState("");
  const [open, setOpen] = useState(false);
  const list = useQuery<{ entities: { entity_id: string; name: string | null; state: string | null; unit: string | null; fits: boolean }[] }>({
    queryKey: ["smart", "entities", role, q], queryFn: () => api(`/api/smart-devices/entities?role=${role}&q=${encodeURIComponent(q)}`),
    enabled: open, staleTime: 20_000,
  });
  const values = multiple ? (Array.isArray(value) ? value : value ? [value] : []) : [];
  const single = !multiple ? (typeof value === "string" ? value : "") : "";
  const options = [...new Set([...suggestions, ...(list.data?.entities.map((e) => e.entity_id) ?? []), ...(single ? [single] : []), ...values])];
  const describe = (id: string) => {
    const e = list.data?.entities.find((x) => x.entity_id === id);
    return e ? `${id}${e.state ? ` (${e.state}${e.unit ? " " + e.unit : ""})` : ""}${e.fits ? "" : " – unusual for this role"}` : id;
  };
  return (
    <div className="field sd-role">
      <span>{label}</span>
      {multiple ? (
        <div className="chips">
          {options.map((id) => {
            const on = values.includes(id);
            return <button key={id} type="button" className={`chip ${on ? "on" : ""}`} onClick={() => onChange(on ? values.filter((x) => x !== id) : [...values, id])}>{id}</button>;
          })}
          {options.length === 0 && <small className="muted">None found.</small>}
        </div>
      ) : (
        <select value={single} onFocus={() => setOpen(true)} onChange={(e) => onChange(e.target.value || undefined)}>
          <option value="">— none —</option>
          {options.map((id) => <option key={id} value={id}>{describe(id)}</option>)}
        </select>
      )}
      {open ? (
        <input placeholder="Search Home Assistant entities…" value={q} onChange={(e) => setQ(e.target.value)} aria-label={`Search entities for ${label}`} />
      ) : (
        <button type="button" className="link-button small" onClick={() => setOpen(true)}>Choose another entity…</button>
      )}
    </div>
  );
}

function Num({ label, value, onChange, step = 0.5, unit }: { label: string; value: number | null | undefined; onChange: (v: number | null) => void; step?: number; unit?: string }) {
  return (
    <label className="field sd-num"><span>{label}{unit ? ` (${unit})` : ""}</span>
      <input type="number" step={step} value={value ?? ""} onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))} /></label>
  );
}

function Check({ label, checked, onChange }: { label: string; checked: boolean; onChange: (v: boolean) => void }) {
  return <label className="check"><input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} /> <span>{label}</span></label>;
}

/** The device form: type, entities by role, name, room, icon, alerts, announcements, travel readiness, display. */
function DeviceForm({ types, draft, setDraft, candidate, tempUnit }: {
  types: TypesInfo; draft: Draft; setDraft: (d: Draft) => void; candidate: Candidate | null; tempUnit: string;
}) {
  const announcementsOn = useModules().data?.find((m) => m.id === "announcements")?.enabled ?? false;
  const speakers = useQuery<{ destinations: { key: string; name: string }[] }>({
    queryKey: ["announcements", "status"], queryFn: () => api("/api/announcements/status"), enabled: announcementsOn, staleTime: 60_000,
  }).data?.destinations ?? [];
  const t = types.types.find((x) => x.key === draft.device_type) ?? types.types[0];
  const cfg = draft.config;
  const setCfg = (p: Partial<DeviceConfig>) => setDraft({ ...draft, config: { ...cfg, ...p } });
  const display = { ...DEFAULT_DISPLAY, ...(cfg.display ?? {}) };
  const setDisplay = (p: Partial<Display>) => setCfg({ display: { ...display, ...p } });
  const defaults = t.defaults as Partial<DeviceConfig>;
  const val = <K extends keyof DeviceConfig>(k: K): DeviceConfig[K] | undefined => (k in cfg ? cfg[k] : defaults[k]) as DeviceConfig[K] | undefined;
  const roleLabel = (r: string) => types.roles.find((x) => x.key === r)?.label ?? r;
  return (
    <div className="settings sd-form">
      <div className="row sd-form-row">
        <label className="field grow"><span>Display name</span><input required maxLength={60} value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} /></label>
        <label className="field grow"><span>Room or area</span><input maxLength={40} value={draft.room} onChange={(e) => setDraft({ ...draft, room: e.target.value })} placeholder="Kitchen" /></label>
      </div>
      <div className="row sd-form-row">
        <label className="field grow"><span>Device type</span>
          <select value={draft.device_type} onChange={(e) => setDraft({ ...draft, device_type: e.target.value })}>
            {types.types.map((x) => <option key={x.key} value={x.key}>{x.label}</option>)}
          </select></label>
        <div className="field grow"><span>Icon</span>
          <div className="chips sd-icons">
            {types.icons.map((ic) => (
              <button key={ic} type="button" className={`chip ${(val("icon") || t.icon) === ic ? "on" : ""}`} aria-label={ic} title={ic} onClick={() => setCfg({ icon: ic })}><SmartIcon name={ic} size={18} /></button>
            ))}
          </div>
        </div>
      </div>
      <fieldset className="sd-fieldset">
        <legend>Home Assistant entities</legend>
        <p className="small muted">Filled in from Home Assistant where possible. Change any of them if needed.</p>
        {t.roles.map((r) => (
          <RoleField key={r} role={r} label={roleLabel(r)} multiple={types.roles.find((x) => x.key === r)?.multiple ?? false}
            value={draft.entities[r]} suggestions={candidate?.entities[r] ?? []}
            onChange={(v) => {
              const e = { ...draft.entities };
              if (v === undefined || (Array.isArray(v) && v.length === 0)) delete e[r]; else e[r] = v;
              setDraft({ ...draft, entities: e });
            }} />
        ))}
      </fieldset>
      <details className="sd-fieldset" open>
        <summary>Alerts and announcements</summary>
        <Check label="Raise alerts for this device" checked={val("alerts") ?? true} onChange={(v) => setCfg({ alerts: v })} />
        {t.category === "climate" && (
          <div className="row sd-form-row">
            <Num label="Too warm above" unit={tempUnit} value={val("temperature_high")} onChange={(v) => setCfg({ temperature_high: v })} />
            <Num label="Too cold below" unit={tempUnit} value={val("temperature_low")} onChange={(v) => setCfg({ temperature_low: v })} />
            <Num label="Too humid above" unit="%" step={1} value={val("humidity_high")} onChange={(v) => setCfg({ humidity_high: v })} />
            <Num label="Too dry below" unit="%" step={1} value={val("humidity_low")} onChange={(v) => setCfg({ humidity_low: v })} />
            <Num label="For at least" unit="min" step={1} value={val("threshold_minutes") ?? 5} onChange={(v) => setCfg({ threshold_minutes: v ?? 0 })} />
          </div>
        )}
        {t.category === "contact" && (
          <Num label="Alert when left open longer than (empty = never)" unit="min" step={1} value={val("left_open_minutes")} onChange={(v) => setCfg({ left_open_minutes: v })} />
        )}
        {(t.category === "leak" || t.category === "contact") && (
          <Check label="Alert when the sensor goes offline" checked={val("offline_alert") ?? false} onChange={(v) => setCfg({ offline_alert: v })} />
        )}
        <Check label="Low battery alerts" checked={val("battery_alerts") ?? true} onChange={(v) => setCfg({ battery_alerts: v })} />
        {announcementsOn && (
          <>
            <div className="field"><span>Speak this device's alerts</span>
              <div className="seg">
                {(["default", "on", "off"] as const).map((m) => (
                  <button key={m} type="button" className={(val("announce") ?? "default") === m ? "primary" : ""} onClick={() => setCfg({ announce: m })}>
                    {m === "default" ? "Leaks only" : m === "on" ? "Always" : "Never"}
                  </button>
                ))}
              </div>
              <small className="muted">"Leaks only" speaks a water leak (each speaker's own filters apply) and nothing else. "Always" speaks every alert of this device on the speakers picked below. For anything else, such as a door open for a while, make a custom rule under Alerts › Rules with "Say it on the speakers".</small>
            </div>
            {(t.category === "leak" || t.category === "contact") && (
              <label className="field"><span>Where it is, spoken</span>
                <input maxLength={80} value={val("spoken_location") ?? ""} onChange={(e) => setCfg({ spoken_location: e.target.value })} placeholder="under the master bathroom sink" /></label>
            )}
            {val("announce") === "on" && (
              <>
                <div className="chips" role="group" aria-label="Speakers">
                  {speakers.map((sp) => {
                    const list = val("announce_destinations") ?? [];
                    const on = list.includes(sp.key);
                    return <button key={sp.key} type="button" className={`chip ${on ? "on" : ""}`} onClick={() => setCfg({ announce_destinations: on ? list.filter((k) => k !== sp.key) : [...list, sp.key] })}>{sp.name}</button>;
                  })}
                  {!(val("announce_destinations") ?? []).length && <small className="muted">None picked = every speaker that is on.</small>}
                </div>
                <label className="field"><span>Message (empty = the standard wording)</span>
                  <input maxLength={200} value={val("announce_message") ?? ""} onChange={(e) => setCfg({ announce_message: e.target.value })}
                    placeholder="Warning. Water leak detected {location}." /></label>
                <div className="row sd-form-row">
                  <Num label="Repeat every (0 = once)" unit="min" step={1} value={val("announce_repeat_minutes") ?? 0} onChange={(v) => setCfg({ announce_repeat_minutes: v ?? 0 })} />
                  <Num label="Repeat at most" unit="times" step={1} value={val("announce_max_repeats") ?? 5} onChange={(v) => setCfg({ announce_max_repeats: v ?? 5 })} />
                </div>
                <small className="muted">Repeats stop when someone acknowledges the alert. Acknowledging never clears an active leak.</small>
              </>
            )}
          </>
        )}
      </details>
      <details className="sd-fieldset">
        <summary>Where it shows up</summary>
        <Check label="Show on the dashboard" checked={val("dashboard") ?? true} onChange={(v) => setCfg({ dashboard: v })} />
        <Check label="Show on the floor plan" checked={val("show_floorplan") ?? true} onChange={(v) => setCfg({ show_floorplan: v })} />
        {t.category === "contact" && <Check label="Include in Travel Readiness" checked={val("travel_readiness") ?? false} onChange={(v) => setCfg({ travel_readiness: v })} />}
        {t.category === "climate" && (
          <>
            <Check label="Include in the RV interior average" checked={val("include_in_average") ?? true} onChange={(v) => setCfg({ include_in_average: v })} />
            <Check label="Show a comfort indicator" checked={val("show_comfort") ?? true} onChange={(v) => setCfg({ show_comfort: v })} />
            <div className="row sd-form-row">
              <Num label="Comfortable from" unit={tempUnit} value={val("comfort_temp_low")} onChange={(v) => v !== null && setCfg({ comfort_temp_low: v })} />
              <Num label="to" unit={tempUnit} value={val("comfort_temp_high")} onChange={(v) => v !== null && setCfg({ comfort_temp_high: v })} />
              <Num label="Humidity from" unit="%" step={1} value={val("comfort_humidity_low") ?? 30} onChange={(v) => v !== null && setCfg({ comfort_humidity_low: v })} />
              <Num label="to" unit="%" step={1} value={val("comfort_humidity_high") ?? 60} onChange={(v) => v !== null && setCfg({ comfort_humidity_high: v })} />
            </div>
          </>
        )}
        <div className="field"><span>Floor plan marker</span>
          <div className="row sd-form-row">
            <div className="seg" role="group" aria-label="Marker size">
              {(["s", "m", "l"] as const).map((sz) => <button key={sz} type="button" className={display.size === sz ? "primary" : ""} onClick={() => setDisplay({ size: sz })}>{{ s: "Small", m: "Medium", l: "Large" }[sz]}</button>)}
            </div>
            <div className="seg" role="group" aria-label="Marker mode">
              {(["compact", "expanded"] as const).map((m) => <button key={m} type="button" className={display.mode === m ? "primary" : ""} onClick={() => setDisplay({ mode: m })}>{m === "compact" ? "Compact" : "Expanded"}</button>)}
            </div>
            <label className="field sd-num"><span>Text size</span>
              <input type="range" min={0.6} max={2} step={0.1} value={display.text_scale} onChange={(e) => setDisplay({ text_scale: Number(e.target.value) })} /></label>
          </div>
          <Check label="Show the name" checked={display.show_label} onChange={(v) => setDisplay({ show_label: v })} />
          <Check label="Show the reading" checked={display.show_value} onChange={(v) => setDisplay({ show_value: v })} />
        </div>
      </details>
      <details className="sd-fieldset">
        <summary>Device details</summary>
        <div className="row sd-form-row">
          <label className="field grow"><span>Manufacturer</span><input maxLength={40} value={draft.manufacturer} onChange={(e) => setDraft({ ...draft, manufacturer: e.target.value })} /></label>
          <label className="field grow"><span>Model</span><input maxLength={60} value={draft.model} onChange={(e) => setDraft({ ...draft, model: e.target.value })} /></label>
          <label className="field grow"><span>Integration</span><input maxLength={40} value={draft.integration} onChange={(e) => setDraft({ ...draft, integration: e.target.value })} placeholder="Matter" /></label>
        </div>
        <Check label="Enabled" checked={draft.enabled} onChange={(v) => setDraft({ ...draft, enabled: v })} />
      </details>
    </div>
  );
}

/** Pick a Home Assistant device to add: search by name, room or entity id; filter by type and capability. */
function Picker({ types, onPick, onPickLight }: { types: TypesInfo; onPick: (c: Candidate | null) => void; onPickLight: () => void }) {
  const [q, setQ] = useState("");
  const [type, setType] = useState("");
  const [cap, setCap] = useState("");
  const [all, setAll] = useState(false);
  const d = useDiscover(q, type, cap, all);
  const roleLabel = (r: string) => types.roles.find((x) => x.key === r)?.label ?? r;
  return (
    <div className="sd-picker">
      <div className="row sd-form-row">
        <input className="grow" placeholder="Search by name, room or entity id" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search devices" />
        <select value={type} onChange={(e) => setType(e.target.value)} aria-label="Device type">
          <option value="">Any type</option>
          {types.types.map((t) => <option key={t.key} value={t.key}>{t.label}</option>)}
        </select>
        <select value={cap} onChange={(e) => setCap(e.target.value)} aria-label="Capability">
          <option value="">Any capability</option>
          {types.roles.map((r) => <option key={r.key} value={r.key}>{r.label}</option>)}
        </select>
      </div>
      <div className="row small">
        <label className="check"><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /> <span>Also show equipment sensors{d.data?.hidden ? ` (${d.data.hidden} hidden)` : ""}</span></label>
        <span className="grow" />
        <button type="button" onClick={onPickLight}>Add a light instead…</button>
        <button type="button" onClick={() => onPick(null)}>Set up by hand…</button>
      </div>
      {d.data?.note && <p className="small muted">{d.data.note}</p>}
      {d.isLoading && <p className="muted">Looking in Home Assistant…</p>}
      {d.isError && <p className="error">{errorMessage(d.error)}</p>}
      <div className="list sd-cands">
        {(d.data?.candidates ?? []).map((c) => (
          <button key={c.id} type="button" className={`list-item sd-cand ${c.added_as.length ? "sd-cand-added" : ""}`} onClick={() => onPick(c)}>
            <div className="row">
              <strong className="grow">{c.name}</strong>
              {c.area && <span className="small muted">{c.area}</span>}
              {c.added_as.length > 0 ? <span className="badge">Already added</span> : c.suggested_type
                ? <span className="badge">{types.types.find((t) => t.key === c.suggested_type)?.label}</span> : <span className="badge">Choose a type</span>}
            </div>
            <div className="small muted">{[c.manufacturer, c.model, c.integration].filter(Boolean).join(" · ") || (c.source === "entity_id" ? "Grouped by entity id" : "")}</div>
            <div className="small">{c.capabilities.map(roleLabel).join(", ")}</div>
            {c.warnings.map((w) => <div key={w} className="small notice">{w}</div>)}
          </button>
        ))}
        {d.data && d.data.candidates.length === 0 && <p className="muted">No matching devices. Is the device in Home Assistant, and has RV Central read it? (Modules › Home Assistant › Read now)</p>}
      </div>
    </div>
  );
}

/** Add a light (color, color temperature, dimmable or on/off) to the lighting registry. */
function LightAdder({ onDone, onBack }: { onDone: (key: string) => void; onBack: () => void }) {
  const q = useQuery<{ entities: LightCandidate[] }>({ queryKey: ["compass", "lighting", "discover"], queryFn: () => api("/api/compass/lighting/discover") });
  const [pick, setPick] = useState<LightCandidate | null>(null);
  const [name, setName] = useState("");
  const [room, setRoom] = useState("");
  const [lt, setLt] = useState<(typeof LIGHT_TYPES)[number]["key"]>("dimmable");
  const [confirm, setConfirm] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const qc = useQueryClient();
  if (!pick) {
    return (
      <div className="list sd-cands">
        <div className="row"><button type="button" onClick={onBack}>‹ Back to sensors</button></div>
        {(q.data?.entities ?? []).filter((e) => !e.used_by?.startsWith("Compass") && !e.gd_compass).map((e) => (
          <button key={e.entity_id} type="button" className="list-item sd-cand" onClick={() => {
            setPick(e); setName(e.name ?? e.entity_id);
            setLt(e.domain === "switch" ? "onoff" : (e as LightCandidate & { color_possible?: boolean }).color_possible ? "color" : e.dimmable_possible ? "dimmable" : "onoff");
          }}>
            <div className="row"><strong className="grow">{e.name ?? e.entity_id}</strong><span className="badge">{e.domain}</span></div>
            <div className="small muted">{e.entity_id}{e.used_by ? ` · also used by ${e.used_by}` : ""}</div>
          </button>
        ))}
        {q.data && q.data.entities.length === 0 && <p className="muted">No light or switch entities found.</p>}
      </div>
    );
  }
  const save = async () => {
    setErr(null);
    try {
      const r = await post<{ key: string }>("/api/compass/lighting/lights", {
        entity_id: pick.entity_id, name, room, dimmable: lt !== "onoff", color: lt === "color" || lt === "color_temp", source: "ha",
        confirm_switch_is_light: confirm, firmware_entity: pick.firmware_entity, power_on_entity: pick.power_on_entity,
      });
      await qc.invalidateQueries({ queryKey: ["compass"] });
      onDone(r.key);
    } catch (e) { setErr(errorMessage(e)); }
  };
  return (
    <form className="settings" onSubmit={(e) => { e.preventDefault(); save(); }}>
      <p className="small muted">{pick.entity_id}</p>
      <label className="field"><span>Display name</span><input required maxLength={60} value={name} onChange={(e) => setName(e.target.value)} /></label>
      <label className="field"><span>Room</span><input maxLength={40} value={room} onChange={(e) => setRoom(e.target.value)} /></label>
      <div className="field"><span>Light type</span>
        <div className="seg">{LIGHT_TYPES.map((x) => (
          <button key={x.key} type="button" disabled={pick.domain === "switch" && x.key !== "onoff"} className={lt === x.key ? "primary" : ""} onClick={() => setLt(x.key)}>{x.label}</button>
        ))}</div>
        <small className="muted">Color and white-temperature limits are read from the light itself.</small>
      </div>
      {pick.domain === "switch" && <label className="check"><input type="checkbox" checked={confirm} onChange={(e) => setConfirm(e.target.checked)} /> <span>This switch really controls a light</span></label>}
      {err && <p className="error">{err}</p>}
      <div className="row"><button className="primary">Add light</button><button type="button" onClick={() => setPick(null)}>Back</button></div>
    </form>
  );
}

export type AddedDevice = { kind: "smart" | "light"; key: string };

/**
 * Add device wizard (also used to edit a device). Adds sensors of any brand through Home Assistant discovery,
 * or a light to the lighting registry. Nothing is placed on the floor plan by itself.
 */
export function DeviceEditor({ device, onClose, onSaved }: { device?: SmartDevice | null; onClose: () => void; onSaved?: (d: AddedDevice) => void }) {
  const types = useSmartTypes().data;
  const qc = useQueryClient();
  const [step, setStep] = useState<"pick" | "light" | "form">(device ? "form" : "pick");
  const [cand, setCand] = useState<Candidate | null>(null);
  const [draft, setDraft] = useState<Draft | null>(() => device ? {
    name: device.name, room: device.room, device_type: device.device_type, manufacturer: device.manufacturer, model: device.model,
    integration: device.integration, ha_device_id: null, entities: device.entities, config: device.config ?? {}, enabled: device.enabled,
  } : null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const tempUnit = device?.config?.temperature_unit ?? (types ? "°F" : "°F");
  const save = async () => {
    if (!draft) return;
    setBusy(true); setErr(null);
    try {
      let key = device?.key;
      const { ha_device_id, ...rest } = draft;
      if (device) await patch(`/api/smart-devices/devices/${device.key}`, rest);
      else key = (await post<{ key: string }>("/api/smart-devices/devices", { ...rest, ha_device_id })).key;
      await qc.invalidateQueries({ queryKey: ["smart"] });
      onSaved?.({ kind: "smart", key: key! });
      onClose();
    } catch (e) { setErr(errorMessage(e)); } finally { setBusy(false); }
  };
  const remove = async () => {
    if (!device || !confirm(`Remove ${device.name} from RV Central? Home Assistant and the device are not changed.`)) return;
    try {
      await api(`/api/smart-devices/devices/${device.key}`, { method: "DELETE" });
      await qc.invalidateQueries({ queryKey: ["smart"] });
      onClose();
    } catch (e) { setErr(errorMessage(e)); }
  };
  return (
    <Modal title={device ? `Edit ${device.name}` : "Add device"} onClose={onClose} wide>
      {!types ? <p className="muted">Loading…</p> : step === "pick" ? (
        <Picker types={types} onPickLight={() => setStep("light")} onPick={(c) => {
          setCand(c);
          setDraft(c ? fromCandidate(c) : { name: "", room: "", device_type: "climate", manufacturer: "", model: "", integration: "", ha_device_id: null, entities: {}, config: {}, enabled: true });
          setStep("form");
        }} />
      ) : step === "light" ? (
        <LightAdder onBack={() => setStep("pick")} onDone={(key) => { onSaved?.({ kind: "light", key }); onClose(); }} />
      ) : draft && (
        <form onSubmit={(e) => { e.preventDefault(); save(); }}>
          {!device && <div className="row"><button type="button" onClick={() => setStep("pick")}>‹ Back</button>{cand?.added_as.length ? <span className="notice small">Some of these entities are already used by {cand.added_as.join(", ")}.</span> : null}</div>}
          <DeviceForm types={types} draft={draft} setDraft={setDraft} candidate={cand} tempUnit={tempUnit} />
          {err && <p className="error">{err}</p>}
          <div className="row">
            <button className="primary" disabled={busy}>{device ? "Save" : "Add device"}</button>
            <button type="button" onClick={onClose}>Cancel</button>
            <span className="grow" />
            {device && <button type="button" className="danger" onClick={remove}>Remove from RV Central</button>}
          </div>
        </form>
      )}
    </Modal>
  );
}
