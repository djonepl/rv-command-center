import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, post, put } from "../../core/api";
import { useMe, useSystemInfo } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { useCCSettings, useControlCenterLiveSync, useLocationNow } from "../control_center/data";
import { dateShort, distance, duration } from "../control_center/format";
import { useTripOverview } from "./data";
import { PlaceSearch } from "./PlaceSearch";
import { RouteWeatherPanel } from "./RouteWeather";
import { TripMap } from "./TripMap";
import type { TripLeg, TripStop } from "./types";
import { PageHeader } from "../../core/PageHeader";
import { Icon } from "../../core/Icon";
import "./travel.css";

const RANGES: { label: string; days: number | undefined }[] = [
  { label: "Default", days: undefined },
  { label: "30 days", days: 30 },
  { label: "1 year", days: 365 },
  { label: "Everything", days: 0 },
];

const dayTime = (iso: string) => new Date(iso).toLocaleString([], { weekday: "short", month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit" });
const day = (iso: string) => new Date(iso).toLocaleDateString([], { month: "short", day: "numeric", year: "numeric" });
const SOURCE: Record<string, string> = { auto: "From GPS", manual: "Added by hand", demo: "Demo" };

export function TripsPage() {
  useControlCenterLiveSync();
  const me = useMe().data!;
  const demoMode = useSystemInfo().data?.demo_mode ?? false;
  const units = useCCSettings().data?.units ?? "imperial";
  const [range, setRange] = useState(0);
  const days = RANGES[range].days;
  const q = useTripOverview(days);
  const qc = useQueryClient();
  const [selected, setSelected] = useState<string | null>(null);
  const [editing, setEditing] = useState<Draft | null>(null);
  const [error, setError] = useState<string | null>(null);
  const canEdit = atLeast(me.role, "adult");
  const isAdmin = atLeast(me.role, "admin");
  const refresh = () => qc.invalidateQueries({ queryKey: ["trips"] });
  const onSelect = useCallback((id: string) => setSelected(id), []);

  const run = async (fn: () => Promise<unknown>) => {
    setError(null);
    try {
      await fn();
      refresh();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  const d = q.data;
  // The log reads newest first; each place shows the drive that led to it.
  const legInto = useMemo(() => new Map((d?.legs ?? []).filter((l) => l.to_id && l.kind !== "planned").map((l) => [l.to_id!, l])), [d]);
  const driving = d?.legs.find((l) => l.in_progress);
  const here = d?.stops.find((s) => s.current);
  const hasDemo = d?.stops.some((s) => s.source === "demo");

  if (editing) return <PlaceForm draft={editing} onClose={() => { setEditing(null); refresh(); }} />;

  return (
    <section>
      <PageHeader title="Trips">
        {isAdmin && demoMode && !hasDemo && d && d.stops.length === 0 && <button onClick={() => run(() => post("/api/trips/demo"))}>Add demo places</button>}
        {isAdmin && hasDemo && <button onClick={() => run(() => api("/api/trips/demo", { method: "DELETE" }))}>Remove demo places</button>}
        {canEdit && <button className="primary" onClick={() => setEditing(blank())}>Add place</button>}
      </PageHeader>
      <div className="chips">
        {RANGES.map((r, i) => <button key={r.label} className={i === range ? "active" : ""} onClick={() => setRange(i)}>{r.label}</button>)}
      </div>
      {error && <p className="error">{error}</p>}
      {q.isLoading && <p className="muted">Loading…</p>}
      {q.isError && <p className="error">{errorMessage(q.error)}</p>}
      {d && (
        <>
          {here ? <HereNow s={here} leg={legInto.get(here.id)} units={units} /> : driving && (
            <div className="tile trv-hero driving">
              <span className="trv-hero-icon"><Icon name="route" size={30} /></span>
              <div className="grow">
                <p className="trv-eyebrow">{d.current?.moving ? "On the road" : "Between places"}</p>
                <p className="trv-hero-name">{distance(driving.distance_km, units)}</p>
                <p className="muted small">since leaving {d.stops.find((s) => s.id === driving.from_id)?.name}</p>
              </div>
            </div>
          )}
          <RouteWeatherPanel units={units} canEdit={canEdit} />
          <div className="trv-stats">
            <Stat icon="pin" label="Places" value={d.totals.places} />
            <Stat icon="moon" label="Nights" value={d.totals.nights} />
            <Stat icon="route" label="Driven" value={distance(d.totals.distance_km, units)} />
            <Stat icon="calendar" label="Planned" value={d.planned.length} />
          </div>
          <div className="tile trip-map-tile">
            <TripMap data={d} selectedId={selected} onSelect={onSelect} fitKey={String(days)} />
            <p className="muted tiny trip-legend">
              <i className="lg-track" /> Driven route <i className="lg-straight" /> Straight line (no GPS track) <i className="lg-planned" /> Planned
              <i className="lg-now" /> The RV now
            </p>
          </div>
          {d.stops.length === 0 && (
            <p className="muted">
              No places yet. With a GPS position (Modules &gt; Location), each place you stay {"≥"} 2 hours is logged here
              with the route you drove. You can also add past trips by hand.
            </p>
          )}
          {d.planned.length > 0 && (
            <>
              <h2 className="trv-h2">Coming up</h2>
              <div className="trv-line planned">
                {d.planned.map((p) => (
                  <div key={p.id} className="trv-stop">
                    <div className="trv-card">
                      <div className="grow">
                        <strong className="trv-name">{p.name}</strong>
                        <p className="muted small">{dateShort(p.arrival_date)} to {dateShort(p.departure_date)} · {nightsText(p.nights)}</p>
                      </div>
                      <Link className="trv-chip" to="/stays"><Icon name="calendar" size={15} /> {p.phase === "current" ? "Stay, now" : "Stay"}</Link>
                    </div>
                  </div>
                ))}
              </div>
            </>
          )}
          {d.stops.length > 0 && <h2 className="trv-h2">Places stayed</h2>}
          <div className="trv-line">
            {[...d.stops].reverse().map((s) => (
              <PlaceRow key={s.id} s={s} leg={legInto.get(s.id)} units={units} selected={s.id === selected}
                onSelect={() => setSelected(s.id)} onEdit={canEdit ? () => setEditing(fromStop(s)) : undefined} />
            ))}
          </div>
        </>
      )}
    </section>
  );
}

const nightsText = (n: number) => `${n} night${n === 1 ? "" : "s"}`;
const areaOf = (s: TripStop) => [s.address?.label !== s.name ? s.address?.label : null, s.address?.road].filter(Boolean).join(" · ");

function Stat({ icon, label, value }: { icon: string; label: string; value: ReactNode }) {
  return <div className="tile trv-stat"><Icon name={icon} size={20} /><strong>{value}</strong><span className="muted small">{label}</span></div>;
}

/** Shown on a place that shares its name with a stay. */
function SyncChip() {
  return <Link className="trv-chip synced" to="/stays" title="Shares its name with the stay" onClick={(e) => e.stopPropagation()}><Icon name="link" size={15} /> Synced with Stays</Link>;
}

function HereNow({ s, leg, units }: { s: TripStop; leg?: TripLeg; units: "imperial" | "metric" }) {
  const area = areaOf(s);
  return (
    <div className="tile trv-hero">
      <span className="trv-hero-icon"><Icon name="pin" size={30} /></span>
      <div className="grow">
        <p className="trv-eyebrow">You are here</p>
        <p className="trv-hero-name">{s.name}</p>
        {area && <p className="muted small">{area}</p>}
        <p className="small">Arrived {dayTime(s.arrived_at)}{leg ? ` after ${distance(leg.distance_km, units)}` : ""}</p>
        {s.stay_id && <SyncChip />}
      </div>
      <div className="trv-hero-count"><strong>{s.nights || duration(s.hours)}</strong>{s.nights > 0 && <span className="muted small">night{s.nights === 1 ? "" : "s"}</span>}</div>
    </div>
  );
}

function PlaceRow({ s, leg, units, selected, onSelect, onEdit }: {
  s: TripStop; leg?: TripLeg; units: "imperial" | "metric"; selected: boolean; onSelect: () => void; onEdit?: () => void;
}) {
  const area = areaOf(s);
  return (
    <div className={`trv-stop ${s.current ? "current" : ""} ${selected ? "selected" : ""}`}>
      <div className="trv-card" onClick={onSelect}>
        <div className="grow">
          <strong className="trv-name">{s.name}</strong>{s.current && <span className="badge good-badge">Here now</span>}
          <p className="small">{day(s.arrived_at)}{s.departed_at ? ` to ${day(s.departed_at)}` : ""} · {s.nights ? nightsText(s.nights) : duration(s.hours)}</p>
          {area && <p className="muted small">{area}</p>}
          {s.notes && <p className="small instructions">{s.notes}</p>}
          <div className="trv-chips">
            {s.stay_id && <SyncChip />}
            <span className="muted tiny">{SOURCE[s.source] ?? s.source}</span>
          </div>
        </div>
        {onEdit && <button aria-label={`Edit ${s.name}`} onClick={(e) => { e.stopPropagation(); onEdit(); }}>Edit</button>}
      </div>
      {leg && <p className="muted small trv-leg"><Icon name="route" size={16} /> {distance(leg.distance_km, units)}{leg.hours !== null ? ` · ${duration(leg.hours)} on the road` : ""}{leg.kind === "straight" ? " (straight line)" : ""}</p>}
    </div>
  );
}

// ---- add / edit a place ---------------------------------------------------------------------
interface Draft {
  id?: string;
  name: string;
  latitude: string;
  longitude: string;
  arrived: string; // datetime-local, this device's time
  departed: string;
  here_now: boolean;
  notes: string;
  /** null: no stay to share a name with. */
  sync: boolean | null;
}

const pad = (n: number) => String(n).padStart(2, "0");
const toLocalInput = (iso: string) => {
  const t = new Date(iso);
  return `${t.getFullYear()}-${pad(t.getMonth() + 1)}-${pad(t.getDate())}T${pad(t.getHours())}:${pad(t.getMinutes())}`;
};
const blank = (): Draft => ({ name: "", latitude: "", longitude: "", arrived: "", departed: "", here_now: false, notes: "", sync: null });
const fromStop = (s: TripStop): Draft => ({
  id: s.id, name: s.name, latitude: String(s.latitude), longitude: String(s.longitude), arrived: toLocalInput(s.arrived_at),
  departed: s.departed_at ? toLocalInput(s.departed_at) : "", here_now: s.departed_at === null, notes: s.notes,
  sync: s.stay_id ? true : s.separate_name ? false : null,
});

function PlaceForm({ draft, onClose }: { draft: Draft; onClose: () => void }) {
  const [d, setD] = useState(draft);
  useEffect(() => { window.scrollTo(0, 0); }, []); // opened from far down the timeline
  const [error, setError] = useState<string | null>(null);
  const loc = useLocationNow().data;
  const set = (patch: Partial<Draft>) => setD({ ...d, ...patch });
  const lat = Number(d.latitude), lon = Number(d.longitude);
  const valid = d.name.trim() && d.latitude !== "" && d.longitude !== "" && Number.isFinite(lat) && Number.isFinite(lon)
    && d.arrived && (d.here_now || d.departed);

  const save = async () => {
    setError(null);
    const body = {
      name: d.name.trim(), latitude: lat, longitude: lon, notes: d.notes,
      arrived_at: new Date(d.arrived).toISOString(), departed_at: d.here_now ? null : new Date(d.departed).toISOString(),
      ...(d.sync === null ? {} : { sync_stay: d.sync }),
    };
    try {
      if (d.id) await put(`/api/trips/stops/${d.id}`, body);
      else await post("/api/trips/stops", body);
      onClose();
    } catch (err) {
      setError(errorMessage(err));
    }
  };
  const remove = async () => {
    if (!d.id) return;
    await api(`/api/trips/stops/${d.id}`, { method: "DELETE" }).then(onClose).catch((err) => setError(errorMessage(err)));
  };

  return (
    <section className="tile">
      <h1>{d.id ? "Edit place" : "Add place"}</h1>
      <label className="field"><span>Name</span><input value={d.name} placeholder="e.g. Lakeside RV Park" onChange={(e) => set({ name: e.target.value })} /></label>
      {d.sync !== null && (
        <div className="trv-sync-choice">
          <label className="switch"><input type="checkbox" role="switch" checked={d.sync} onChange={(e) => set({ sync: e.target.checked })} /> <span>Same name as the stay</span></label>
          <p className="muted small">{!d.sync ? "This place keeps its own name. The stay is not changed."
            : draft.sync ? "Changing the name here also changes it under Stays."
            : "The place takes the name of the stay at this spot when you save."}</p>
        </div>
      )}
      <div className="field"><span>Where</span>
        <PlaceSearch initial={d.name} onPick={(r) => set({ latitude: String(r.latitude), longitude: String(r.longitude), name: d.name || r.name || r.label.split(",")[0] })} />
      </div>
      <div className="grid">
        <label className="field"><span>Latitude</span><input inputMode="decimal" value={d.latitude} onChange={(e) => set({ latitude: e.target.value })} /></label>
        <label className="field"><span>Longitude</span><input inputMode="decimal" value={d.longitude} onChange={(e) => set({ longitude: e.target.value })} /></label>
      </div>
      {loc?.latitude !== undefined && loc.longitude !== undefined && (
        <p><button type="button" onClick={() => set({ latitude: String(loc.latitude), longitude: String(loc.longitude), name: d.name || loc.place || "" })}>Use the RV's current position</button></p>
      )}
      <div className="grid">
        <label className="field"><span>Arrived</span><input type="datetime-local" value={d.arrived} onChange={(e) => set({ arrived: e.target.value })} /></label>
        {!d.here_now && <label className="field"><span>Left</span><input type="datetime-local" value={d.departed} onChange={(e) => set({ departed: e.target.value })} /></label>}
      </div>
      <label className="check"><input type="checkbox" checked={d.here_now} onChange={(e) => set({ here_now: e.target.checked })} /> We're still here</label>
      <label className="field"><span>Notes</span><textarea rows={3} value={d.notes} onChange={(e) => set({ notes: e.target.value })} /></label>
      {d.arrived && <p className="muted tiny">Times are in this device's time zone. Saved: arrived {dayTime(new Date(d.arrived).toISOString())}.</p>}
      {error && <p className="error">{error}</p>}
      <div className="row">
        <button className="primary" disabled={!valid} onClick={save}>Save</button>
        <button onClick={onClose}>Back</button>
        <span className="grow" />
        {d.id && <button className="danger" onClick={remove}>Delete</button>}
      </div>
    </section>
  );
}
