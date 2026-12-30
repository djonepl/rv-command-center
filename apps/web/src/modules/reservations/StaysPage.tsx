import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, post, put } from "../../core/api";
import { Icon } from "../../core/Icon";
import { useMe, useModules, useSystemInfo } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { useControlCenterLiveSync, useStays } from "../control_center/data";
import { countdown, dateShort, timeIn } from "../control_center/format";
import type { Stay } from "../control_center/types";
import { useStayVisits } from "../trips/data";
import { PlaceSearch } from "../trips/PlaceSearch";
import type { StayVisit } from "../trips/types";
import "../trips/travel.css";
import { PageHeader } from "../../core/PageHeader";
import { StayInternet } from "../network/StayInternet";
import { StayWater } from "../water/StayWater";
import { useStayUsage } from "../network/tracking";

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

const toDraft = (s: Stay): Draft => ({
  ...s, site: s.site ?? "", address: s.address ?? "", confirmation: s.confirmation ?? "", phone: s.phone ?? "",
  check_in_time: s.check_in_time?.slice(0, 5) ?? "", check_out_time: s.check_out_time?.slice(0, 5) ?? "",
});

/** The three hookups, always in the same place; the ones a site lacks are struck through. */
export function HookupChips({ have }: { have: string[] }) {
  return (
    <span className="hookups">
      {HOOKUPS.map((h) => <span key={h} className={`hookup ${have.includes(h) ? "on" : "off"}`} title={have.includes(h) ? h : `No ${h.toLowerCase()}`}>{h}</span>)}
    </span>
  );
}

export const HOOKUPS = ["Power", "Water", "Sewer"] as const;

export function StaysPage() {
  useControlCenterLiveSync();
  const me = useMe().data!;
  const demoMode = useSystemInfo().data?.demo_mode ?? false;
  const [showPast, setShowPast] = useState(false);
  const stays = useStays(showPast);
  const net = useStayUsage(true).data?.stays ?? {};
  const tripsOn = useModules().data?.find((m) => m.id === "trips")?.enabled ?? false;
  const visits = useStayVisits(tripsOn).data ?? {};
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
  // Now first, then what is coming up, then past stays with the latest on top.
  const all = stays.data ?? [];
  const list = [...all.filter((s) => s.phase === "current"), ...all.filter((s) => s.phase === "upcoming"), ...all.filter((s) => s.phase === "past").reverse()];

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
      <div className="stay-grid">
        {list.map((s) => (
          <article key={s.id} className={`tile stay phase-${s.phase}`}>
            <header className="stay-head">
              <DateBlock date={s.arrival_date} />
              <strong className="cc-mid grow">{s.name}</strong>
              <span className="badge">{s.phase === "current" ? "Now" : s.phase === "past" ? "Past" : s.days_until_arrival === 1 ? "Tomorrow" : `In ${s.days_until_arrival} days`}</span>
            </header>
            {s.phase === "current" && <NightsBar s={s} />}
            <dl className="stay-facts">
              <dt>Dates</dt>
              <dd><span className="nowrap">{dateShort(s.arrival_date)}</span> to <span className="nowrap">{dateShort(s.departure_date)}</span>
                {" "}<span className="muted nowrap">· {s.nights} night{s.nights === 1 ? "" : "s"}</span></dd>
              <dt>Times</dt>
              <dd className="muted">
                <span className="nowrap">In {timeIn(s.check_in_at, s.timezone)}</span> · <span className="nowrap">Out {timeIn(s.check_out_at, s.timezone)}</span>
                {s.phase === "current" && s.seconds_to_check_out !== null && <><br /><span className="stay-leaves">Leaves in {countdown(s.seconds_to_check_out)}</span></>}
              </dd>
              {s.site && <><dt>Site</dt><dd>{s.site}</dd></>}
              <dt>Hookups</dt>
              <dd><HookupChips have={s.hookups} /></dd>
              {s.address && <><dt>Address</dt><dd className="muted">{s.address}</dd></>}
              {s.confirmation && <><dt>Conf.</dt><dd>{s.confirmation}</dd></>}
              {s.phone && <><dt>Phone</dt><dd><a href={`tel:${s.phone}`}>{s.phone}</a></dd></>}
            </dl>
            {visits[s.id] && <Visit v={visits[s.id]} />}
            {tripsOn && canEdit && s.phase !== "past" && s.latitude === null && (
              <button className="trv-hint" onClick={() => setEditing(toDraft(s))}><Icon name="pin" size={18} /> Add a map location so Trips can match this stay</button>
            )}
            {s.phase !== "upcoming" && <StayInternet u={net[s.id]} />}
            {s.phase !== "upcoming" && <StayWater id={s.id} />}
            {s.notes && <p className="small instructions">{s.notes}</p>}
            {canEdit && s.phase !== "past" && (
              <div className="row stay-actions">
                <button onClick={() => setEditing(toDraft(s))}>Edit</button>
                <button onClick={() => run(() => post(`/api/reservations/${s.id}/cancel`))}>Cancel stay</button>
              </div>
            )}
            {canEdit && s.phase === "past" && (
              <div className="row stay-actions"><button onClick={() => setEditing(toDraft(s))}>Edit</button></div>
            )}
          </article>
        ))}
      </div>
    </section>
  );
}

/** The arrival day as a small calendar leaf. */
function DateBlock({ date }: { date: string }) {
  const [y, m, d] = date.split("-").map(Number);
  return (
    <span className="trv-date" aria-hidden="true">
      <span>{new Date(y, m - 1, d).toLocaleDateString([], { month: "short" })}</span><strong>{d}</strong>
    </span>
  );
}

/** One segment per night, filled as they pass (a plain bar for long stays). */
function NightsBar({ s }: { s: Stay }) {
  const done = Math.max(0, s.nights - (s.nights_remaining ?? 0));
  const left = s.nights_remaining ?? 0;
  return (
    <div className="trv-nights">
      <div className="trv-nights-bar" aria-hidden="true">
        {s.nights <= 14 ? Array.from({ length: s.nights }, (_, i) => <i key={i} className={i < done ? "on" : ""} />)
          : <i style={{ background: `linear-gradient(to right, var(--accent-2) ${(100 * done) / s.nights}%, var(--panel-2) 0)` }} />}
      </div>
      <p className="small"><strong>{left === 0 ? "Leaving today" : `${left} night${left === 1 ? "" : "s"} left`}</strong> <span className="muted">of {s.nights}</span></p>
    </div>
  );
}

/** What the trip log saw at this stay. The place there carries the same name. */
function Visit({ v }: { v: StayVisit }) {
  const at = (iso: string) => new Date(iso).toLocaleString([], { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
  return (
    <Link className={`trv-visit ${v.current ? "current" : ""}`} to="/trips" title="Shares its name with the place in Trips">
      <Icon name={v.current ? "pin" : "link"} size={18} />
      <span className="grow">{v.current ? "The RV is here" : "Synced with Trips"}<br />
        <span className="muted small">Arrived {at(v.arrived_at)}{v.departed_at ? ` · left ${at(v.departed_at)}` : ""}</span></span>
    </Link>
  );
}

function StayForm({ draft, onClose }: { draft: Draft; onClose: () => void }) {
  const [d, setD] = useState<Draft>(draft);
  useEffect(() => { window.scrollTo(0, 0); }, []);
  const [hookups, setHookups] = useState<Set<string>>(new Set(draft.hookups));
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
      hookups: HOOKUPS.filter((h) => hookups.has(h)),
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
        {text("confirmation", "Confirmation number")}
        {text("phone", "Phone")}
      </div>
      <div className="field"><span>Hookups</span>
        <div className="hookup-switches">
          {HOOKUPS.map((h) => (
            <label key={h} className="switch">
              <input type="checkbox" role="switch" checked={hookups.has(h)} onChange={(e) => {
                const next = new Set(hookups);
                if (e.target.checked) next.add(h); else next.delete(h);
                setHookups(next);
              }} /> <span>{h}</span>
            </label>
          ))}
        </div>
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
