import { Fragment, useState } from "react";
import { errorMessage } from "../../core/api";
import { AVERAGE, BASIS, CATEGORIES, categoryName, fmt, lasted, useEditSession, useWaterSessions, when } from "./data";
import type { Fmt } from "./data";
import type { WaterNow, WaterSession } from "./types";

/** Every run of water. A row opens to say what it was for, and how sure its numbers are. */
export function SessionList({ w, canEdit }: { w: WaterNow; canEdit: boolean }) {
  const [limit, setLimit] = useState(10);
  const [open, setOpen] = useState<string | null>(null);
  const q = useWaterSessions(limit).data;
  const f = fmt(w.display);
  if (!q?.sessions.length) return <div className="tile"><p className="muted">No sessions yet.</p></div>;
  return (
    <div className="tile">
      <table className="pt-table small w-sessions">
        <thead><tr><th>Started</th><th>Ran for</th><th>{f.volName}</th><th className="w-wide">Average</th><th className="w-wide">Peak</th><th>Used for</th></tr></thead>
        <tbody>{q.sessions.map((s) => (
          <Fragment key={s.id}>
            <tr>
              <td>{when(s.started_at, w.timezone)}{!s.start_known && <span className="muted"> or earlier</span>}</td>
              <td>{lasted(s.duration_seconds)}{!s.end_known && <span className="notice"> · contact lost</span>}</td>
              <td title={BASIS[s.basis].text}>{BASIS[s.basis].mark}{f.vol(s.gallons, false)}</td>
              <td className="w-wide" title={s.avg_note ? AVERAGE[s.avg_note] : undefined}>{s.avg_note === "approximate" && "≈ "}{f.flow(s.avg_gpm)}</td>
              <td className="w-wide">{f.flow(s.peak_gpm)}</td>
              <td><button type="button" className="w-cat" aria-expanded={open === s.id} onClick={() => setOpen(open === s.id ? null : s.id)}>
                <span className={s.classified ? "" : "muted"}>{categoryName(s.category)}</span>{s.note && " ✎"}
              </button></td>
            </tr>
            {open === s.id && <tr className="w-detail"><td colSpan={6}><Detail s={s} f={f} canEdit={canEdit} done={() => setOpen(null)} /></td></tr>}
          </Fragment>
        ))}</tbody>
      </table>
      {q.more && limit < 200 && <button type="button" onClick={() => setLimit(Math.min(200, limit + 20))}>Show more</button>}
      <p className="muted small">≈ marks an estimate. Everything else is confirmed by the meter's cumulative counter. Tap what a session was used for to change it or add a note.</p>
    </div>
  );
}

function Detail({ s, f, canEdit, done }: { s: WaterSession; f: Fmt; canEdit: boolean; done: () => void }) {
  const edit = useEditSession();
  const [category, setCategory] = useState(s.category);
  const [note, setNote] = useState(s.note);
  return (
    <div>
      <ul className="small">
        <li><strong>{BASIS[s.basis].label}:</strong> {BASIS[s.basis].text}</li>
        <li><strong>Average flow {f.flow(s.avg_gpm)}</strong>, peak {f.flow(s.peak_gpm)}. {s.avg_note && AVERAGE[s.avg_note]}</li>
        {s.check === "agrees" && <li>The meter's session reading agrees ({f.vol(s.meter_gallons)}).</li>}
        {s.check === "differs" && <li className="notice">The meter's session reading says {f.vol(s.meter_gallons)}. The counter is what counts.</li>}
      </ul>
      {canEdit ? (
        <form className="row" onSubmit={(e) => { e.preventDefault(); edit.mutate({ id: s.id, note, ...(category !== s.category || s.classified ? { category } : {}) }, { onSuccess: done }); }}>
          <label className="field"><span>Used for</span>
            <select value={category} onChange={(e) => setCategory(e.target.value)}>{CATEGORIES.map(([id, name]) => <option key={id} value={id}>{name}</option>)}</select></label>
          <label className="field grow"><span>Note</span><input value={note} maxLength={500} onChange={(e) => setNote(e.target.value)} /></label>
          <button className="primary" disabled={edit.isPending}>Save</button>
          {edit.isError && <p className="error small">{errorMessage(edit.error)}</p>}
        </form>
      ) : s.note && <p>{s.note}</p>}
    </div>
  );
}
