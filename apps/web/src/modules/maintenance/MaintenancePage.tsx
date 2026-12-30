import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, post, put } from "../../core/api";
import { useMe } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { useControlCenterLiveSync } from "../control_center/data";
import { dateShort } from "../control_center/format";
import { intervalText, num, quickDone, statusClass, statusLabel, useDocuments, useMaintenance, useServiceLog } from "./data";
import { Documents } from "./Documents";
import type { ItemInput, MaintItem, ServiceEntry, TimeUnit, Vehicle, VehicleInput } from "./types";
import { PageHeader } from "../../core/PageHeader";

type View =
  | { kind: "list" }
  | { kind: "vehicle"; draft: VehicleInput & { id?: string } }
  | { kind: "item"; vehicle: Vehicle; draft: ItemInput & { id?: string } }
  | { kind: "service"; vehicle: Vehicle; entry: ServiceEntry | null; itemIds: string[] }
  | { kind: "history"; vehicle: Vehicle };

const today = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};

const blankVehicle = (): VehicleInput => ({
  name: "", kind: "rv", year: null, make: "", model: "", identifier: "", distance_unit: "mi", tracks_hours: false, notes: "", sort_order: 0,
});

const blankItem = (): ItemInput => ({
  name: "", notes: "", every_time: null, time_unit: "months", every_distance: null, every_hours: null,
  remind_days: null, remind_distance: null, remind_hours: null, baseline_on: null, baseline_odometer: null, baseline_hours: null,
  active: true, sort_order: 0,
});

/** Stands in for the general reminders list until its first reminder is added. */
const emptyGeneral = (): Vehicle => ({
  ...blankVehicle(), id: "", name: "Reminders", kind: "general", make: null, model: null, identifier: null, distance_unit: null,
  odometer: null, engine_hours: null, meters_on: null, distance_per_day: null, hours_per_day: null, demo: false, status: "ok", items: [],
});
const isGeneral = (v: Vehicle) => v.kind === "general";

const toNum = (s: string): number | null => (s.trim() === "" ? null : Number(s));
const kindLabel = (k: string) => (k === "rv" ? "RV" : k.charAt(0).toUpperCase() + k.slice(1));

/** only: the id of one vehicle, to show just that one inside another page (the truck under Equipment). */
export function MaintenancePage({ only = null }: { only?: string | null }) {
  useControlCenterLiveSync();
  const me = useMe().data!;
  const q = useMaintenance();
  const qc = useQueryClient();
  const [view, setView] = useState<View>({ kind: "list" });
  const [error, setError] = useState<string | null>(null);
  const canEdit = atLeast(me.role, "adult");
  const close = () => {
    setView({ kind: "list" });
    qc.invalidateQueries({ queryKey: ["maintenance"] });
  };
  const run = async (fn: () => Promise<unknown>) => {
    setError(null);
    try {
      await fn();
      qc.invalidateQueries({ queryKey: ["maintenance"] });
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  if (view.kind === "vehicle") return <VehicleForm draft={view.draft} kinds={q.data?.kinds ?? []} onClose={close} />;
  if (view.kind === "item") return <ItemForm vehicle={view.vehicle} draft={view.draft} onClose={close} />;
  if (view.kind === "service") return <ServiceForm vehicle={view.vehicle} entry={view.entry} itemIds={view.itemIds} onClose={close} />;
  if (view.kind === "history") {
    const fresh = q.data?.vehicles.find((v) => v.id === view.vehicle.id) ?? view.vehicle;
    return <History vehicle={fresh} canEdit={canEdit} canRead={atLeast(me.role, "member")} onBack={close} onEdit={(e) => setView({ kind: "service", vehicle: fresh, entry: e, itemIds: e.items.map((i) => i.id) })} />;
  }

  const d = q.data;
  const vehicles = (d?.vehicles ?? []).filter((v) => !only || v.id === only);
  const general = d?.general ?? emptyGeneral();
  const hasDemo = vehicles.some((v) => v.demo);
  const markDone = (itemId: string) => run(() => post(`/api/maintenance/items/${itemId}/done`));
  const tiles = (
    <div className={`maint-vehicles ${only ? "maint-one" : ""}`}>
      {vehicles.map((v) => (
        <VehicleTile key={v.id} v={v} canEdit={canEdit} canRead={atLeast(me.role, "member")} onError={setError}
          onEdit={() => setView({ kind: "vehicle", draft: { ...v, make: v.make ?? "", model: v.model ?? "", identifier: v.identifier ?? "" } })}
          onAddItem={() => setView({ kind: "item", vehicle: v, draft: blankItem() })}
          onEditItem={(i) => setView({ kind: "item", vehicle: v, draft: i })}
          onService={(ids) => setView({ kind: "service", vehicle: v, entry: null, itemIds: ids })}
          onHistory={() => setView({ kind: "history", vehicle: v })} />
      ))}
    </div>
  );
  if (only) return <>{error && <p className="error">{error}</p>}{tiles}</>;
  return (
    <section>
      <PageHeader title="Maintenance" className="maint-head">
        {atLeast(me.role, "admin") && (hasDemo
          ? <button onClick={() => run(() => api("/api/maintenance/demo", { method: "DELETE" }))}>Remove demo vehicles</button>
          : vehicles.length === 0 && <button onClick={() => run(() => post("/api/maintenance/demo"))}>Add demo vehicles</button>)}
        {canEdit && <button onClick={() => setView({ kind: "item", vehicle: general, draft: blankItem() })}>Add reminder</button>}
        {canEdit && <button className="primary" onClick={() => setView({ kind: "vehicle", draft: blankVehicle() })}>Add vehicle</button>}
      </PageHeader>
      {error && <p className="error">{error}</p>}
      {q.isLoading && <p className="muted">Loading…</p>}
      {q.isError && <p className="error">{errorMessage(q.error)}</p>}
      {d && vehicles.length === 0 && general.items.length === 0 && (
        <section className="tile">
          <p>Add your RV, tow car, trailer or generator, then the maintenance it needs: an oil change every 6 months or 5,000 miles, a roof inspection every spring, a generator service every 150 hours.</p>
          <p>For things that aren't a vehicle, such as the water softener, water filters or cleaning the ceiling vent fans, use <strong>Add reminder</strong>.</p>
          <p className="muted small">You'll see what is due soon or overdue here, on the dashboard and on the wall display.</p>
        </section>
      )}

      {d && d.attention.length > 0 && (
        <section className="tile maint-attention">
          <h3>NEEDS ATTENTION</h3>
          <ul className="cc-alert-list">
            {d.attention.map((r) => {
              const v = r.general ? general : vehicles.find((x) => x.id === r.vehicle_id);
              const it = v?.items.find((x) => x.id === r.item_id);
              return (
                <li key={r.item_id} className={`cc-alert ${r.status === "overdue" ? "sev-critical" : "sev-warning"}`}>
                  <div className="grow"><strong>{r.item}</strong>{!r.general && ` · ${r.vehicle}`}<br /><span className="small">{r.detail}</span></div>
                  {canEdit && v && (r.general && it && quickDone(it)
                    ? <button onClick={() => markDone(r.item_id)}>Done</button>
                    : <button onClick={() => setView({ kind: "service", vehicle: v, entry: null, itemIds: [r.item_id] })}>Log done</button>)}
                </li>
              );
            })}
          </ul>
        </section>
      )}

      {d && general.items.length > 0 && (
        <ReminderTile list={general} canEdit={canEdit} onDone={markDone}
          onAdd={() => setView({ kind: "item", vehicle: general, draft: blankItem() })}
          onEdit={(i) => setView({ kind: "item", vehicle: general, draft: i })}
          onService={(ids) => setView({ kind: "service", vehicle: general, entry: null, itemIds: ids })}
          onHistory={() => setView({ kind: "history", vehicle: general })} />
      )}

      {tiles}
    </section>
  );
}

/** General reminders that belong to no vehicle: water softener, filters, vents. Time-based, one tap to mark done. */
function ReminderTile({ list, canEdit, onDone, onAdd, onEdit, onService, onHistory }: {
  list: Vehicle; canEdit: boolean; onDone: (id: string) => void; onAdd: () => void; onEdit: (i: MaintItem) => void;
  onService: (ids: string[]) => void; onHistory: () => void;
}) {
  return (
    <article className={`tile maint-vehicle maint-general status-${list.status}`}>
      <div className="row">
        <div className="grow">
          <strong className="cc-mid">Reminders</strong>
          <div className="muted small">Around the RV, not tied to a vehicle</div>
        </div>
        {list.status !== "ok" && <span className={`badge ${statusClass(list.status)}`}>{statusLabel[list.status]}</span>}
      </div>
      <ul className="list maint-items">
        {list.items.map((i) => (
          <li key={i.id} className="list-item row">
            <div className="grow">
              <div><strong>{i.name}</strong></div>
              <div className={`small ${statusClass(i.due.status)}`}>{i.due.detail}</div>
              <div className="muted small">
                {intervalText(i, null)}
                {i.last_done_on && ` · last ${dateShort(i.last_done_on)}`}
                {i.due.due_on && i.due.status !== "overdue" && ` · next ${dateShort(i.due.due_on)}`}
              </div>
              {i.notes && <div className="muted small">{i.notes}</div>}
            </div>
            {canEdit && i.active && <button onClick={() => (quickDone(i) ? onDone(i.id) : onService([i.id]))} title="Mark done today">Done</button>}
            {canEdit && <button onClick={() => onEdit(i)}>Edit</button>}
          </li>
        ))}
      </ul>
      <div className="row">
        <button onClick={onHistory}>History</button>
        {canEdit && <button onClick={() => onService([])}>Log done on another date</button>}
        <span className="grow" />
        {canEdit && <button onClick={onAdd}>Add reminder</button>}
      </div>
    </article>
  );
}

function VehicleTile({ v, canEdit, canRead, onEdit, onAddItem, onEditItem, onService, onHistory, onError }: {
  v: Vehicle; canEdit: boolean; canRead: boolean; onEdit: () => void; onAddItem: () => void; onEditItem: (i: MaintItem) => void;
  onService: (ids: string[]) => void; onHistory: () => void; onError: (e: string | null) => void;
}) {
  const qc = useQueryClient();
  const [odo, setOdo] = useState("");
  const [hours, setHours] = useState("");
  const meters = v.distance_unit || v.tracks_hours;
  const saveReading = async () => {
    onError(null);
    try {
      await post(`/api/maintenance/vehicles/${v.id}/readings`, { odometer: toNum(odo), engine_hours: toNum(hours) });
      setOdo("");
      setHours("");
      qc.invalidateQueries({ queryKey: ["maintenance"] });
    } catch (err) {
      onError(errorMessage(err));
    }
  };
  const sub = [kindLabel(v.kind), v.year, v.make, v.model].filter(Boolean).join(" · ");
  return (
    <article className={`tile maint-vehicle status-${v.status}`}>
      <div className="row">
        <div className="grow">
          <strong className="cc-mid">{v.name}</strong>
          <div className="muted small">{sub}{v.identifier ? ` · ${v.identifier}` : ""}</div>
        </div>
        {v.status !== "ok" && <span className={`badge ${statusClass(v.status)}`}>{statusLabel[v.status]}</span>}
      </div>

      {meters && (
        <div className="row maint-meters">
          {v.distance_unit && <span><strong>{v.odometer !== null ? `${num(v.odometer)} ${v.distance_unit}` : "Odometer not set"}</strong></span>}
          {v.tracks_hours && <span><strong>{v.engine_hours !== null ? `${num(v.engine_hours)} h` : "Hours not set"}</strong></span>}
          {v.meters_on && <span className="muted small">as of {dateShort(v.meters_on)}</span>}
          {v.distance_per_day && <span className="muted small">~{num(v.distance_per_day * 30)} {v.distance_unit}/month</span>}
        </div>
      )}
      {meters && canRead && (
        <div className="row maint-reading">
          {v.distance_unit && <input inputMode="decimal" placeholder={`Odometer (${v.distance_unit})`} value={odo} onChange={(e) => setOdo(e.target.value)} />}
          {v.tracks_hours && <input inputMode="decimal" placeholder="Engine hours" value={hours} onChange={(e) => setHours(e.target.value)} />}
          <button disabled={!odo && !hours} onClick={saveReading}>Update</button>
        </div>
      )}

      {v.items.length === 0 ? <p className="muted">No maintenance items yet.</p> : (
        <ul className="list maint-items">
          {v.items.map((i) => (
            <li key={i.id} className="list-item row">
              <div className="grow">
                <div><strong>{i.name}</strong></div>
                <div className={`small ${statusClass(i.due.status)}`}>{i.due.detail}</div>
                <div className="muted small">
                  {intervalText(i, v.distance_unit)}
                  {i.last_done_on && ` · last ${dateShort(i.last_done_on)}`}
                  {i.last_done_odometer !== null && ` at ${num(i.last_done_odometer)} ${v.distance_unit ?? ""}`}
                  {i.last_done_hours !== null && ` at ${num(i.last_done_hours)} h`}
                  {i.due.due_on && i.due.status !== "overdue" && ` · next ${dateShort(i.due.due_on)}`}
                  {i.due.due_odometer !== null && ` · next at ${num(i.due.due_odometer)} ${v.distance_unit ?? ""}`}
                  {i.due.due_hours !== null && ` · next at ${num(i.due.due_hours)} h`}
                </div>
              </div>
              {canEdit && <button onClick={() => onService([i.id])}>Done</button>}
              {canEdit && <button onClick={() => onEditItem(i)}>Edit</button>}
            </li>
          ))}
        </ul>
      )}
      <div className="row">
        <button onClick={onHistory}>Service log</button>
        {canEdit && <button onClick={() => onService([])}>Log service</button>}
        {canEdit && <button onClick={onAddItem}>Add item</button>}
        <span className="grow" />
        {canEdit && <button onClick={onEdit}>Edit vehicle</button>}
      </div>
    </article>
  );
}

function VehicleForm({ draft, kinds, onClose }: { draft: VehicleInput & { id?: string }; kinds: string[]; onClose: () => void }) {
  const [d, setD] = useState(draft);
  const [year, setYear] = useState(draft.year?.toString() ?? "");
  const [error, setError] = useState<string | null>(null);
  const set = (p: Partial<VehicleInput>) => setD({ ...d, ...p });
  const save = async () => {
    setError(null);
    const { id, ...rest } = d;
    const body = { ...rest, year: toNum(year), make: d.make || null, model: d.model || null, identifier: d.identifier || null };
    try {
      if (id) await put(`/api/maintenance/vehicles/${id}`, body);
      else await post("/api/maintenance/vehicles", body);
      onClose();
    } catch (err) {
      setError(errorMessage(err));
    }
  };
  const remove = async () => {
    if (!d.id || !confirmDelete(`Delete ${d.name} with all its items and service history?`)) return;
    try {
      await api(`/api/maintenance/vehicles/${d.id}`, { method: "DELETE" });
      onClose();
    } catch (err) {
      setError(errorMessage(err));
    }
  };
  return (
    <section className="tile">
      <h1>{d.id ? "Edit vehicle" : "Add vehicle"}</h1>
      <label className="field"><span>Name</span><input value={d.name} placeholder="e.g. Motorhome, Jeep, Generator" onChange={(e) => set({ name: e.target.value })} /></label>
      <div className="grid">
        <label className="field"><span>Type</span>
          <input list="maint-kinds" value={d.kind} onChange={(e) => set({ kind: e.target.value })} />
          <datalist id="maint-kinds">{kinds.map((k) => <option key={k} value={k}>{kindLabel(k)}</option>)}</datalist>
        </label>
        <label className="field"><span>Year</span><input inputMode="numeric" value={year} onChange={(e) => setYear(e.target.value)} /></label>
        <label className="field"><span>Make</span><input value={d.make ?? ""} onChange={(e) => set({ make: e.target.value })} /></label>
        <label className="field"><span>Model</span><input value={d.model ?? ""} onChange={(e) => set({ model: e.target.value })} /></label>
        <label className="field"><span>Plate or VIN</span><input value={d.identifier ?? ""} onChange={(e) => set({ identifier: e.target.value })} /></label>
        <label className="field"><span>Odometer</span>
          <select value={d.distance_unit ?? ""} onChange={(e) => set({ distance_unit: (e.target.value || null) as VehicleInput["distance_unit"] })}>
            <option value="mi">Miles</option><option value="km">Kilometers</option><option value="">No odometer</option>
          </select>
        </label>
      </div>
      <label className="check"><input type="checkbox" checked={d.tracks_hours} onChange={(e) => set({ tracks_hours: e.target.checked })} /> Has an engine or generator hour meter</label>
      <label className="field"><span>Notes</span><textarea rows={3} value={d.notes} placeholder="Oil type, filter part numbers, tire size…" onChange={(e) => set({ notes: e.target.value })} /></label>
      {error && <p className="error">{error}</p>}
      <div className="row">
        <button className="primary" disabled={!d.name.trim() || !d.kind.trim()} onClick={save}>Save</button>
        <button onClick={onClose}>Back</button>
        <span className="grow" />
        {d.id && <button className="danger" onClick={remove}>Delete vehicle</button>}
      </div>
    </section>
  );
}

const confirmDelete = (text: string) => window.confirm(text);

function ItemForm({ vehicle, draft, onClose }: { vehicle: Vehicle; draft: ItemInput & { id?: string }; onClose: () => void }) {
  const s = (v: number | null) => (v === null ? "" : String(v));
  const [d, setD] = useState(draft);
  const [f, setF] = useState({
    every_time: s(draft.every_time), every_distance: s(draft.every_distance), every_hours: s(draft.every_hours),
    remind_days: s(draft.remind_days), remind_distance: s(draft.remind_distance), remind_hours: s(draft.remind_hours),
    baseline_odometer: s(draft.baseline_odometer), baseline_hours: s(draft.baseline_hours),
  });
  const [error, setError] = useState<string | null>(null);
  const set = (p: Partial<ItemInput>) => setD({ ...d, ...p });
  const field = (k: keyof typeof f, label: string, placeholder = "") => (
    <label className="field"><span>{label}</span><input inputMode="decimal" placeholder={placeholder} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></label>
  );
  const unit = vehicle.distance_unit;
  const general = isGeneral(vehicle);
  const save = async () => {
    setError(null);
    const { id, ...rest } = d;
    const body = { ...rest, ...Object.fromEntries(Object.entries(f).map(([k, v]) => [k, toNum(v)])), baseline_on: d.baseline_on || null };
    try {
      if (id) await put(`/api/maintenance/items/${id}`, body);
      else if (general) await post("/api/maintenance/general/items", body);
      else await post(`/api/maintenance/vehicles/${vehicle.id}/items`, body);
      onClose();
    } catch (err) {
      setError(errorMessage(err));
    }
  };
  const remove = async () => {
    if (!d.id || !confirmDelete(`Delete ${d.name}? Its service log entries are kept.`)) return;
    try {
      await api(`/api/maintenance/items/${d.id}`, { method: "DELETE" });
      onClose();
    } catch (err) {
      setError(errorMessage(err));
    }
  };
  const hasInterval = f.every_time || f.every_distance || f.every_hours;
  return (
    <section className="tile">
      <h1>{general ? (d.id ? "Edit reminder" : "Add reminder") : `${d.id ? "Edit item" : "Add item"} · ${vehicle.name}`}</h1>
      <label className="field"><span>What</span><input value={d.name} placeholder={general ? "e.g. Water softener salt, replace water filter" : "e.g. Engine oil and filter"} onChange={(e) => set({ name: e.target.value })} /></label>
      <fieldset className="plain">
        <p className="small muted">{general ? "Repeat every…" : "Repeat every… (fill in one or more; whichever comes first)"}</p>
        <div className="grid">
          <div className="row">
            {field("every_time", "Time", "6")}
            <label className="field"><span>&nbsp;</span>
              <select value={d.time_unit} onChange={(e) => set({ time_unit: e.target.value as TimeUnit })}>
                {(["days", "weeks", "months", "years"] as const).map((u) => <option key={u} value={u}>{u}</option>)}
              </select>
            </label>
          </div>
          {unit && field("every_distance", `Distance (${unit})`, "5000")}
          {vehicle.tracks_hours && field("every_hours", "Engine hours", "150")}
        </div>
      </fieldset>
      <fieldset className="plain">
        <p className="small muted">{general ? "Last done. Tapping Done later replaces this." : "Last done (before you started logging here). A logged service replaces this."}</p>
        <div className="grid">
          <label className="field"><span>Date</span><input type="date" value={d.baseline_on ?? ""} onChange={(e) => set({ baseline_on: e.target.value || null })} /></label>
          {unit && field("baseline_odometer", `At odometer (${unit})`)}
          {vehicle.tracks_hours && field("baseline_hours", "At engine hours")}
        </div>
      </fieldset>
      <details>
        <summary className="small">Remind earlier or later than the default</summary>
        <div className="grid">
          {field("remind_days", "Days before", "default")}
          {unit && field("remind_distance", `${unit} before`, "default")}
          {vehicle.tracks_hours && field("remind_hours", "Hours before", "default")}
        </div>
      </details>
      <label className="field"><span>Notes</span><textarea rows={3} value={d.notes} placeholder={general ? "Salt type, filter part numbers, how-to…" : "Part numbers, quantities, torque specs…"} onChange={(e) => set({ notes: e.target.value })} /></label>
      <label className="check"><input type="checkbox" checked={!d.active} onChange={(e) => set({ active: !e.target.checked })} /> Paused (no reminders)</label>
      {error && <p className="error">{error}</p>}
      <div className="row">
        <button className="primary" disabled={!d.name.trim() || !hasInterval} onClick={save}>Save</button>
        <button onClick={onClose}>Back</button>
        <span className="grow" />
        {d.id && <button className="danger" onClick={remove}>{general ? "Delete reminder" : "Delete item"}</button>}
      </div>
    </section>
  );
}

function ServiceForm({ vehicle, entry, itemIds, onClose }: { vehicle: Vehicle; entry: ServiceEntry | null; itemIds: string[]; onClose: () => void }) {
  const [on, setOn] = useState(entry?.performed_on ?? today());
  const [ids, setIds] = useState(new Set(itemIds));
  const [title, setTitle] = useState(entry?.title ?? "");
  const [odo, setOdo] = useState(entry ? entry.odometer?.toString() ?? "" : vehicle.odometer?.toString() ?? "");
  const [hours, setHours] = useState(entry ? entry.engine_hours?.toString() ?? "" : vehicle.engine_hours?.toString() ?? "");
  const [by, setBy] = useState(entry?.performed_by ?? "");
  const [cost, setCost] = useState(entry?.cost ?? "");
  const [notes, setNotes] = useState(entry?.notes ?? "");
  const [error, setError] = useState<string | null>(null);
  const save = async () => {
    setError(null);
    const body = {
      performed_on: on, title, item_ids: [...ids], odometer: toNum(odo), engine_hours: toNum(hours),
      performed_by: by || null, cost: cost.trim() === "" ? null : cost.trim(), notes,
    };
    try {
      if (entry) await put(`/api/maintenance/services/${entry.id}`, body);
      else await post(`/api/maintenance/vehicles/${vehicle.id}/services`, body);
      onClose();
    } catch (err) {
      setError(errorMessage(err));
    }
  };
  const remove = async () => {
    if (!entry || !confirmDelete("Delete this service log entry?")) return;
    try {
      await api(`/api/maintenance/services/${entry.id}`, { method: "DELETE" });
      onClose();
    } catch (err) {
      setError(errorMessage(err));
    }
  };
  return (
    <section className="tile">
      <h1>{entry ? "Edit service" : "Log service"} · {vehicle.name}</h1>
      {vehicle.items.length > 0 && (
        <fieldset className="plain">
          <p className="small muted">What was done</p>
          {vehicle.items.map((i) => (
            <label key={i.id} className="check"><input type="checkbox" checked={ids.has(i.id)} onChange={(e) => {
              const n = new Set(ids);
              if (e.target.checked) n.add(i.id); else n.delete(i.id);
              setIds(n);
            }} /> {i.name}</label>
          ))}
        </fieldset>
      )}
      <label className="field"><span>{vehicle.items.length ? "Title (optional, defaults to the items above)" : "What was done"}</span>
        <input value={title} placeholder="e.g. Annual service, replaced water pump" onChange={(e) => setTitle(e.target.value)} /></label>
      <div className="grid">
        <label className="field"><span>Date</span><input type="date" value={on} onChange={(e) => setOn(e.target.value)} /></label>
        {vehicle.distance_unit && <label className="field"><span>Odometer ({vehicle.distance_unit})</span><input inputMode="decimal" value={odo} onChange={(e) => setOdo(e.target.value)} /></label>}
        {vehicle.tracks_hours && <label className="field"><span>Engine hours</span><input inputMode="decimal" value={hours} onChange={(e) => setHours(e.target.value)} /></label>}
        <label className="field"><span>Done by</span><input value={by} placeholder="Me, or the shop" onChange={(e) => setBy(e.target.value)} /></label>
        <label className="field"><span>Cost</span><input inputMode="decimal" value={cost} onChange={(e) => setCost(e.target.value)} /></label>
      </div>
      <label className="field"><span>Notes</span><textarea rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} /></label>
      {error && <p className="error">{error}</p>}
      <div className="row">
        <button className="primary" disabled={!on || (!title.trim() && ids.size === 0)} onClick={save}>Save</button>
        <button onClick={onClose}>Back</button>
        <span className="grow" />
        {entry && <button className="danger" onClick={remove}>Delete entry</button>}
      </div>
    </section>
  );
}

function History({ vehicle, canEdit, canRead, onBack, onEdit }: { vehicle: Vehicle; canEdit: boolean; canRead: boolean; onBack: () => void; onEdit: (e: ServiceEntry) => void }) {
  const q = useServiceLog(vehicle.id);
  const docs = useDocuments(vehicle.id, canRead && vehicle.id !== "").data;
  const rows = q.data ?? [];
  const total = rows.reduce((sum, r) => sum + (r.cost ? Number(r.cost) : 0), 0);
  return (
    <section>
      <PageHeader title={`Service log · ${vehicle.name}`}>
        <button onClick={onBack}>Back</button>
      </PageHeader>
      {docs && !isGeneral(vehicle) && (canEdit || docs.some((d) => d.service_id === null)) && (
        <section className="tile">
          <h3>DOCUMENTS</h3>
          <p className="muted small">About the vehicle itself, such as the registration or a manual. Invoices go with their service below.</p>
          <Documents vehicleId={vehicle.id} docs={docs} canEdit={canEdit} />
        </section>
      )}
      {q.isLoading && <p className="muted">Loading…</p>}
      {!q.isLoading && rows.length === 0 && <p className="muted">Nothing logged yet.</p>}
      {rows.length > 0 && (
        <section className="tile list">
          {rows.map((r) => (
            <div key={r.id} className="list-item row">
              <div className="grow">
                <strong>{r.title}</strong>
                <div className="muted small">
                  {dateShort(r.performed_on)}
                  {r.odometer !== null && ` · ${num(r.odometer)} ${vehicle.distance_unit ?? ""}`}
                  {r.engine_hours !== null && ` · ${num(r.engine_hours)} h`}
                  {r.performed_by && ` · ${r.performed_by}`}
                  {r.cost && ` · ${Number(r.cost).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`}
                </div>
                {r.items.length > 0 && r.title !== r.items.map((i) => i.name).join(", ") && <div className="small">{r.items.map((i) => i.name).join(" · ")}</div>}
                {r.notes && <div className="small instructions">{r.notes}</div>}
                {docs && <Documents vehicleId={vehicle.id} serviceId={r.id} docs={docs} canEdit={canEdit} />}
              </div>
              {canEdit && <button onClick={() => onEdit(r)}>Edit</button>}
            </div>
          ))}
          {total > 0 && <div className="list-item muted small">Total cost shown: {total.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</div>}
        </section>
      )}
    </section>
  );
}
