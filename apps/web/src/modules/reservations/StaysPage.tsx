import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, post, put } from "../../core/api";
import { useMe, useSystemInfo } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { useControlCenterLiveSync, useStays } from "../control_center/data";
import { countdown, dateShort, timeIn } from "../control_center/format";
import type { Stay } from "../control_center/types";
import { PlaceSearch } from "../trips/PlaceSearch";
import { PageHeader } from "../../core/PageHeader";

type Draft = Omit<Stay, "id" | "cancelled_at" | "nights" | "phase" | "check_in_at" | "check_out_at" | "nights_remaining" |
  "seconds_to_check_out" | "seconds_to_check_in" | "days_until_arrival"> & { id?: string };

const deviceZone = () => Intl.DateTimeFormat().resolvedOptions().timeZone;
const zones = (): string[] => {
  const intl = Intl as unknown as { supportedValuesOf?: (k: string) => string[] };
  return intl.supportedValuesOf?.("timeZone") ?? [deviceZone()];
};

const blank = (): Draft => ({
  name: "", site: "", address: "", latitude: null, longitude: null, arrival_date: "", departure_date: "", check_in_time: "14:00", check_out_time: "11:00",
  timezone: deviceZone(), hookups: [], confirmation: "", phone: "", notes: "",
});

export function StaysPage() {
  useControlCenterLiveSync();
  const me = useMe().data!;
  const demoMode = useSystemInfo().data?.demo_mode ?? false;
  const [showPast, setShowPast] = useState(false);
  const stays = useStays(showPast);
  const qc = useQueryClient();
  const [editing, setEditing] = useState<Draft | null>(null);
  const [error, setError] = useState<string | null>(null);
  const canEdit = atLeast(me.role, "adult");
  const refresh = () => qc.invalidateQueries({ queryKey: ["cc", "stays"] });

  const run = async (fn: () => Promise<unknown>) => {
    setError(null);
    try {
      await fn();
      refresh();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  if (editing) return <StayForm draft={editing} onClose={() => { setEditing(null); refresh(); }} />;
  const list = stays.data ?? [];

  return (
    <section>
      <PageHeader title="Stays">
        <label className="check"><input type="checkbox" role="switch" checked={showPast} onChange={(e) => setShowPast(e.target.checked)} /> Show past</label>
        {canEdit && demoMode && list.length === 0 && atLeast(me.role, "admin") && <button onClick={() => run(() => post("/api/reservations/demo"))}>Add demo stays</button>}
        {canEdit && <button className="primary" onClick={() => setEditing(blank())}>Add stay</button>}
      </PageHeader>
      {error && <p className="error">{error}</p>}
      {stays.isLoading && <p className="muted">Loading…</p>}
      {!stays.isLoading && list.length === 0 && <p className="muted">No upcoming stays.</p>}
      <div className="grid">
        {list.map((s) => (
          <article key={s.id} className={`tile stay phase-${s.phase}`}>
            <div className="row">
              <strong className="grow cc-mid">{s.name}</strong>
              <span className="badge">{s.phase === "current" ? "Now" : s.phase === "past" ? "Past" : s.days_until_arrival === 1 ? "Tomorrow" : `In ${s.days_until_arrival} days`}</span>
            </div>
            <p>{dateShort(s.arrival_date)} to {dateShort(s.departure_date)} · {s.nights} night{s.nights === 1 ? "" : "s"}{s.site ? ` · Site ${s.site}` : ""}</p>
            <p className="muted small">
              Check-in {timeIn(s.check_in_at, s.timezone)} · Check-out {timeIn(s.check_out_at, s.timezone)}
              {s.phase === "current" && s.seconds_to_check_out !== null && ` · leaves in ${countdown(s.seconds_to_check_out)}`}
            </p>
            {s.hookups.length > 0 && <p className="small">{s.hookups.join(" · ")}</p>}
            {(s.confirmation || s.phone) && <p className="small">{s.confirmation && `Confirmation ${s.confirmation}`}{s.confirmation && s.phone && " · "}{s.phone && <a href={`tel:${s.phone}`}>{s.phone}</a>}</p>}
            {s.address && <p className="small muted">{s.address}</p>}
            {s.notes && <p className="small instructions">{s.notes}</p>}
            {canEdit && (
              <div className="row">
                <button onClick={() => setEditing({ ...s, site: s.site ?? "", address: s.address ?? "", confirmation: s.confirmation ?? "", phone: s.phone ?? "",
                  check_in_time: s.check_in_time?.slice(0, 5) ?? "", check_out_time: s.check_out_time?.slice(0, 5) ?? "" })}>Edit</button>
                <button onClick={() => run(() => post(`/api/reservations/${s.id}/cancel`))}>Cancel stay</button>
              </div>
            )}
          </article>
        ))}
      </div>
    </section>
  );
}

function StayForm({ draft, onClose }: { draft: Draft; onClose: () => void }) {
  const [d, setD] = useState<Draft>(draft);
  const [hookups, setHookups] = useState(draft.hookups.join(", "));
  const [lat, setLat] = useState(draft.latitude?.toString() ?? "");
  const [lon, setLon] = useState(draft.longitude?.toString() ?? "");
  const [error, setError] = useState<string | null>(null);
  const set = (patch: Partial<Draft>) => setD({ ...d, ...patch });
  const text = (k: keyof Draft, label: string, placeholder = "") => (
    <label className="field"><span>{label}</span><input value={(d[k] as string) ?? ""} placeholder={placeholder} onChange={(e) => set({ [k]: e.target.value } as Partial<Draft>)} /></label>
  );

  const save = async () => {
    setError(null);
    const { id, ...rest } = d;
    const body = {
      ...rest,
      site: d.site || null, address: d.address || null, confirmation: d.confirmation || null, phone: d.phone || null,
      check_in_time: d.check_in_time || null, check_out_time: d.check_out_time || null,
      hookups: hookups.split(",").map((h) => h.trim()).filter(Boolean),
      latitude: lat.trim() === "" ? null : Number(lat), longitude: lon.trim() === "" ? null : Number(lon),
    };
    try {
      if (id) await put(`/api/reservations/${id}`, body);
      else await post("/api/reservations", body);
      onClose();
    } catch (err) {
      setError(errorMessage(err));
    }
  };
  const remove = async () => {
    if (!d.id) return;
    await api(`/api/reservations/${d.id}`, { method: "DELETE" }).catch((err) => setError(errorMessage(err)));
    onClose();
  };

  return (
    <section className="tile">
      <h1>{d.id ? "Edit stay" : "Add stay"}</h1>
      {text("name", "Campground or park", "e.g. Lakeside RV Park")}
      <div className="grid">
        <label className="field"><span>Arrival</span><input type="date" value={d.arrival_date} onChange={(e) => set({ arrival_date: e.target.value })} /></label>
        <label className="field"><span>Departure</span><input type="date" value={d.departure_date} onChange={(e) => set({ departure_date: e.target.value })} /></label>
        <label className="field"><span>Check-in time</span><input type="time" value={d.check_in_time ?? ""} onChange={(e) => set({ check_in_time: e.target.value })} /></label>
        <label className="field"><span>Check-out time</span><input type="time" value={d.check_out_time ?? ""} onChange={(e) => set({ check_out_time: e.target.value })} /></label>
      </div>
      <label className="field"><span>Campground time zone (times above are local to the campground)</span>
        <select value={d.timezone} onChange={(e) => set({ timezone: e.target.value })}>
          {zones().map((z) => <option key={z} value={z}>{z}</option>)}
        </select>
      </label>
      <div className="grid">
        {text("site", "Site", "A12")}
        <label className="field"><span>Hookups (comma separated)</span><input value={hookups} placeholder="50A, water, sewer" onChange={(e) => setHookups(e.target.value)} /></label>
        {text("confirmation", "Confirmation number")}
        {text("phone", "Phone")}
      </div>
      {text("address", "Address")}
      <div className="field"><span>On the trip map (optional): find the campground, or type its coordinates</span>
        <PlaceSearch initial={d.address || d.name} onPick={(r) => { setLat(String(r.latitude)); setLon(String(r.longitude)); set({ address: d.address || r.label }); }} />
        <div className="grid">
          <label className="field"><span>Latitude</span><input inputMode="decimal" value={lat} onChange={(e) => setLat(e.target.value)} /></label>
          <label className="field"><span>Longitude</span><input inputMode="decimal" value={lon} onChange={(e) => setLon(e.target.value)} /></label>
        </div>
      </div>
      <label className="field"><span>Notes</span><textarea rows={3} value={d.notes} onChange={(e) => set({ notes: e.target.value })} /></label>
      {error && <p className="error">{error}</p>}
      <div className="row">
        <button className="primary" disabled={!d.name || !d.arrival_date || !d.departure_date} onClick={save}>Save</button>
        <button onClick={onClose}>Back</button>
        <span className="grow" />
        {d.id && <button className="danger" onClick={remove}>Delete</button>}
      </div>
    </section>
  );
}
