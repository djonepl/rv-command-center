import { useState } from "react";
import { api, errorMessage } from "../../core/api";
import { PICTURES_AND_PDF, upload } from "../../core/upload";
import type { Units } from "../control_center/format";
import { weight } from "./data";
import { ConfirmButton, FileButton } from "./parts";
import { before, change, day, useCan, useSave, type Equipment, type Weighing } from "./rig";
import { WeighingForm } from "./WeighingForm";

type Column = [string, (w: Weighing) => number | null, string | null];
const COLUMNS: Column[] = [
  ["Steer axle", (w) => w.steer_lb, "front_axle"], ["Drive axle", (w) => w.drive_lb, "rear_axle"], ["Trailer axles", (w) => w.trailer_lb, "trailer_axles"],
  ["Combined", (w) => (w.kind === "hitched" ? w.analysis.total?.lb ?? null : null), "gcwr"], ["Truck alone", (w) => w.analysis.truck_only?.lb ?? null, null],
  ["Pin weight", (w) => w.analysis.pin?.lb ?? null, "hitch_vertical"], ["Trailer", (w) => w.analysis.trailer?.lb ?? null, "trailer_gvwr"],
];
const isOver = (w: Weighing, key: string | null) => w.analysis.checks.some((c) => c.key === key && c.status === "exceeded");

function Numbers({ w, prev, units }: { w: Weighing; prev: Weighing | null; units: Units }) {
  return (
    <div className="eq-numbers">
      {COLUMNS.map(([label, of, rating]) => {
        const v = of(w);
        if (v === null) return null;
        const d = prev && change(v, of(prev), units === "metric");
        return (
          <div key={label} className={isOver(w, rating) ? "over" : ""}>
            <span>{label}</span><strong>{weight(v, units)}</strong>{d && <small>{d}</small>}
          </div>
        );
      })}
    </div>
  );
}

function Card({ w, list, units, edit }: { w: Weighing; list: Weighing[]; units: Units; edit: (() => void) | null }) {
  const member = useCan("member");
  const url = `/api/equipment/weighings/${w.id}`;
  const ticket = useSave((f: File) => upload(`${url}/ticket?name=${encodeURIComponent(f.name)}`, f));
  const noTicket = useSave(() => api(`${url}/ticket`, { method: "DELETE" })), remove = useSave(() => api(url, { method: "DELETE" }));
  const prev = before(list, w), a = w.analysis, over = a.checks.filter((c) => c.status === "exceeded");
  const levels = ([["Fresh water", w.fresh_pct], ["Gray", w.gray_pct], ["Black", w.black_pct], ["Fuel", w.fuel_pct]] as const).filter(([, v]) => v !== null).map(([n, v]) => `${n} ${v}%`);
  const error = ticket.error ?? noTicket.error ?? remove.error;
  return (
    <article className={`tile eq-weighing ${over.length ? "over" : ""}`}>
      <div className="row eq-title">
        <div className="grow"><strong className="cc-mid">{day(w.weighed_on)}</strong><div className="muted small">{[w.location, w.kind === "hitched" ? "Truck and RV" : "Truck alone"].filter(Boolean).join(" · ")}</div></div>
        {over.length > 0 && <span className="badge lvl-critical">Over {over.length === 1 ? "a rating" : `${over.length} ratings`}</span>}
      </div>
      <Numbers w={w} prev={prev} units={units} />
      {prev && <p className="muted small">Changes since {day(prev.weighed_on)}.</p>}
      {over.map((c) => <p key={c.key} className="error small">{c.label}: {weight(-(c.remaining ?? 0), units)} over {weight(c.limit, units)}.</p>)}
      {w.kind === "hitched" && a.pin_problem && <p className="muted small">No pin weight. {a.pin_problem}</p>}
      {a.notes.map((n) => <p key={n} className="notice small">{n}</p>)}
      {levels.length > 0 && <p className="small">{levels.join(" · ")}</p>}
      {w.notes && <p className="ri-notes small">{w.notes}</p>}
      <div className="row">
        {w.ticket_id && member && <a className="button-link" href={`${url}/ticket?v=${w.ticket_id}`} target="_blank" rel="noreferrer">Scale ticket</a>}
        {edit && (
          <>
            <FileButton accept={PICTURES_AND_PDF} label={ticket.isPending ? "Uploading…" : w.ticket_id ? "Replace ticket" : "Attach ticket"} disabled={ticket.isPending} onPick={(f) => ticket.mutate(f)} />
            {w.ticket_id && <ConfirmButton label="Remove ticket" sure="Remove it" onConfirm={() => noTicket.mutate(undefined)} />}
            <span className="grow" />
            <button type="button" onClick={edit}>Edit</button>
            <ConfirmButton label="Delete" sure="Delete weighing" disabled={remove.isPending} onConfirm={() => remove.mutate(undefined)} />
          </>
        )}
      </div>
      {error && <p className="error small" role="alert">{errorMessage(error)}</p>}
    </article>
  );
}

function Compared({ list, units }: { list: Weighing[]; units: Units }) {
  return (
    <section className="tile">
      <h3>Compared</h3>
      <div className="aw-scroll">
        <table className="aw-table eq-table">
          <thead><tr><th>Weighing</th>{COLUMNS.map(([l]) => <th key={l}>{l}</th>)}</tr></thead>
          <tbody>
            {list.map((w) => (
              <tr key={w.id}>
                <td className="nowrap">{day(w.weighed_on)}<div className="muted small">{w.location || (w.kind === "hitched" ? "Truck and RV" : "Truck alone")}</div></td>
                {COLUMNS.map(([l, of, rating]) => {
                  const v = of(w);
                  return <td key={l} className={`nowrap ${isOver(w, rating) ? "error" : ""}`}>{v === null ? <span className="muted">—</span> : weight(v, units)}{isOver(w, rating) && <span className="small"> over</span>}</td>;
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="muted small">Compared with today's ratings. A dash means that it is not known.</p>
    </section>
  );
}

export function WeightsTab({ e, units }: { e: Equipment; units: Units }) {
  const adult = useCan("adult");
  const [editing, setEditing] = useState<Weighing | "new" | null>(null);
  const list = e.weighings;
  if (editing) return <WeighingForm e={e} weighing={editing === "new" ? null : editing} onDone={() => setEditing(null)} />;
  return (
    <>
      <div className="row eq-title">
        <p className="muted grow">Every scale ticket, newest first. For the pin weight, weigh once with the RV hitched and once with the truck alone, with the same fuel, passengers and cargo.</p>
        {adult && <button className="primary" onClick={() => setEditing("new")}>Add weighing</button>}
      </div>
      {list.length === 0 && <section className="tile"><p>No weighing is entered yet.</p></section>}
      {list.length > 1 && <Compared list={list} units={units} />}
      <div className="eq-weighings">{list.map((w) => <Card key={w.id} w={w} list={list} units={units} edit={adult ? () => setEditing(w) : null} />)}</div>
    </>
  );
}
