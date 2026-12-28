import { useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, post, put } from "../../core/api";
import { useMe } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { TankGraphic } from "./TankGraphic";
import { day, localDate, money, parseAmount, SPARE_LABEL, SPARE_LEVEL, SPARE_PERCENT, useRefills } from "./data";
import type { Refill, SpareNow, SpareStateValue } from "./types";

const STATES: SpareStateValue[] = ["full", "partial", "empty"];
const SHOWN = 8;

/** Spare tanks: no sensor, so people say whether one is full, partly used or empty. */
export function SpareTanks({ spares }: { spares: SpareNow[] }) {
  const me = useMe().data;
  const qc = useQueryClient();
  const set = useMutation({
    mutationFn: ({ key, state }: { key: string; state: SpareStateValue }) => put(`/api/propane/spares/${key}`, { state, on: localDate() }),
    onSettled: () => qc.invalidateQueries({ queryKey: ["propane", "current"] }),
  });
  if (spares.length === 0) return null;
  const may = Boolean(me && atLeast(me.role, "member"));
  return (
    <div className="tile">
      <h3>{spares.length === 1 ? "SPARE TANK" : "SPARE TANKS"}</h3>
      {spares.map((t) => (
        <div key={t.key} className="pt-spare">
          <TankGraphic percent={t.state && SPARE_PERCENT[t.state]} status={SPARE_LEVEL(t.state)} size={0.6} label={SPARE_LABEL(t.state)} />
          <div className="pt-spare-main">
            <strong>{t.name}</strong>
            <span className="muted small">
              {t.capacity_lb} lb · {t.state ? `${SPARE_LABEL(t.state)} since ${day(t.since!)}` : "Not set yet"}
              {t.last_refill && ` · last refill ${day(t.last_refill)}`}
            </span>
            <div className="seg" role="group" aria-label={`${t.name} is`}>
              {STATES.map((s) => (
                <button key={s} className={t.state === s ? "primary" : ""} aria-pressed={t.state === s} disabled={!may || set.isPending}
                  onClick={() => t.state !== s && set.mutate({ key: t.key, state: s })}>{SPARE_LABEL(s)}</button>
              ))}
            </div>
          </div>
        </div>
      ))}
      {set.isError && <p className="error small">{errorMessage(set.error)}</p>}
      <p className="muted small">No sensor: set this when you use it. Logging a refill marks it full. It is not counted in the total or the forecast.</p>
    </div>
  );
}

type Draft = { id?: string; tank_key: string; filled_on: string; gallons: string; cost: string; place: string; notes: string; hint?: string };

/** Refills of every tank with what they cost, and the ones a sensor saw that still need a price. */
export function RefillLogTile({ tanks }: { tanks: { key: string; name: string }[] }) {
  const me = useMe().data;
  const q = useRefills();
  const [draft, setDraft] = useState<Draft | null>(null);
  const [all, setAll] = useState(false);
  const may = Boolean(me && atLeast(me.role, "adult"));
  const d = q.data;
  const blank = (p: Partial<Draft> = {}): Draft => ({ tank_key: tanks[0]?.key ?? "", filled_on: localDate(), gallons: "", cost: "", place: "", notes: "", ...p });
  const edit = (r: Refill) => setDraft({
    id: r.id, tank_key: r.tank_key, filled_on: r.filled_on, gallons: r.gallons?.toString() ?? "", cost: r.cost?.toFixed(2) ?? "", place: r.place, notes: r.notes,
  });
  if (draft) {
    // An entry can belong to a tank that was removed since: keep it in the list.
    const old = d?.refills.find((r) => r.id === draft.id);
    const options = old && !tanks.some((t) => t.key === old.tank_key) ? [...tanks, { key: old.tank_key, name: old.tank }] : tanks;
    return <RefillForm key={draft.id ?? "new"} draft={draft} tanks={options} places={[...new Set((d?.refills ?? []).map((r) => r.place).filter(Boolean))]} onClose={() => setDraft(null)} />;
  }
  return (
    <div className="tile">
      <header className="cc-card-head">
        <h3>REFILLS AND PRICES</h3>
        {may && tanks.length > 0 && <button className="primary" onClick={() => setDraft(blank())}>Log a refill</button>}
      </header>
      {!d ? <p className="muted">{q.isError ? errorMessage(q.error) : "Loading…"}</p> : (
        <>
          {d.year.count > 0 && (
            <div className="cc-stats">
              <div><span className="muted small">Spent in {d.year.year}</span><strong>{money(d.year.cost)}</strong></div>
              <div><span className="muted small">Average price</span><strong>{d.year.per_gallon == null ? "—" : `${money(d.year.per_gallon)}/gal`}</strong></div>
              <div><span className="muted small">Refills</span><strong>{d.year.count}</strong></div>
            </div>
          )}
          {may && d.unlogged.map((u) => (
            <div key={u.tank_key + u.on} className="pt-unlogged">
              <span className="grow small"><strong>{u.location}</strong> went from {Math.round(u.from_pct)}% to {Math.round(u.to_pct)}% on {day(u.on)}.</span>
              <button onClick={() => setDraft(blank({ tank_key: u.tank_key, filled_on: u.on, hint: `The sensor saw about ${u.gallons} gallons go in.` }))}>Add price</button>
            </div>
          ))}
          {d.refills.length === 0 ? <p className="muted">No refills logged yet.</p> : (
            <ul className="mt-list">
              {(all ? d.refills : d.refills.slice(0, SHOWN)).map((r) => (
                <li key={r.id} className="mt-row">
                  <div className="grow">
                    <strong>{r.tank}</strong>
                    <div className="muted small">{[day(r.filled_on), r.gallons != null && `${r.gallons} gal`, r.per_gallon != null && `${money(r.per_gallon)}/gal`, r.place].filter(Boolean).join(" · ")}</div>
                    {r.notes && <div className="small instructions">{r.notes}</div>}
                  </div>
                  <strong className="pt-cost">{r.cost == null ? <span className="muted small">No price</span> : money(r.cost)}</strong>
                  {may && <button aria-label={`Edit the ${r.tank} refill of ${day(r.filled_on)}`} onClick={() => edit(r)}>Edit</button>}
                </li>
              ))}
            </ul>
          )}
          {d.refills.length > SHOWN && <button className="link-button" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${d.refills.length}`}</button>}
        </>
      )}
    </div>
  );
}

function RefillForm({ draft, tanks, places, onClose }: { draft: Draft; tanks: { key: string; name: string }[]; places: string[]; onClose: () => void }) {
  const qc = useQueryClient();
  const [d, setD] = useState(draft);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const set = (p: Partial<Draft>) => setD({ ...d, ...p });
  const gallons = parseAmount(d.gallons);
  const cost = parseAmount(d.cost);
  const run = async (action: () => Promise<unknown>) => {
    setError(null);
    setBusy(true);
    try {
      await action();
      await qc.invalidateQueries({ queryKey: ["propane"] });
      onClose();
    } catch (err) {
      setError(errorMessage(err));
      setBusy(false);
    }
  };
  const save = () => {
    if (gallons === undefined || cost === undefined) return setError("Enter gallons and price as numbers, or leave them empty.");
    const body = { tank_key: d.tank_key, filled_on: d.filled_on, gallons, cost: cost === null ? null : cost.toFixed(2), place: d.place, notes: d.notes };
    return run(() => (d.id ? put(`/api/propane/refills/${d.id}`, body) : post("/api/propane/refills", body)));
  };
  const remove = () => {
    if (window.confirm("Delete this refill?")) run(() => api(`/api/propane/refills/${d.id}`, { method: "DELETE" }));
  };
  return (
    <form className="tile" onSubmit={(e) => { e.preventDefault(); save(); }}>
      <h3>{d.id ? "EDIT REFILL" : "LOG A REFILL"}</h3>
      <div className="pt-form-grid">
        <label className="field"><span>Tank</span>
          <select value={d.tank_key} onChange={(e) => set({ tank_key: e.target.value })}>{tanks.map((t) => <option key={t.key} value={t.key}>{t.name}</option>)}</select></label>
        <label className="field"><span>Date</span><input type="date" required max={localDate()} value={d.filled_on} onChange={(e) => set({ filled_on: e.target.value })} /></label>
        <label className="field"><span>Total price ($)</span><input inputMode="decimal" placeholder="e.g. 18.40" value={d.cost} onChange={(e) => set({ cost: e.target.value })} /></label>
        <label className="field"><span>Gallons (optional)</span><input inputMode="decimal" placeholder="e.g. 4.6" value={d.gallons} onChange={(e) => set({ gallons: e.target.value })} />
          {d.hint && <small className="muted">{d.hint}</small>}</label>
        <label className="field"><span>Where (optional)</span><input list="pt-places" maxLength={120} value={d.place} onChange={(e) => set({ place: e.target.value })} /></label>
        <label className="field"><span>Notes (optional)</span><input maxLength={2000} value={d.notes} onChange={(e) => set({ notes: e.target.value })} /></label>
      </div>
      <datalist id="pt-places">{places.map((p) => <option key={p} value={p} />)}</datalist>
      {gallons && cost ? <p className="small">{money(cost / gallons)} per gallon</p> : null}
      {error && <p className="error">{error}</p>}
      <div className="row">
        <button className="primary" disabled={busy || !d.filled_on}>Save</button>
        <button type="button" onClick={onClose}>Cancel</button>
        <span className="grow" />
        {d.id && <button type="button" className="danger" disabled={busy} onClick={remove}>Delete</button>}
      </div>
    </form>
  );
}
