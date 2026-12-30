import { useState, type FormEvent, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { errorMessage, put } from "../../core/api";
import type { Units } from "../control_center/format";
import { fromFeet, size, toFeet, weight } from "./data";
import { SizeInput, SourceBadge, textOf } from "./parts";
import { day, today, useCan, useSave, verdict, type Check, type Equipment, type Shown, type Weight } from "./rig";

function Figure({ label, value, source, children }: { label: string; value: string | null; source?: Shown; children?: ReactNode }) {
  return (
    <div className="eq-figure">
      <span>{label}</span>
      {value === null ? <strong className="eq-none">Not known</strong> : <strong>{value}</strong>}
      {value !== null && source !== undefined && <SourceBadge source={source} />}
      {children && <small>{children}</small>}
    </div>
  );
}

const STATUS: Record<Check["status"], string> = { exceeded: "Over", close: "Nearly full", ok: "Under", unknown: "Can't tell" };

export function CheckRow({ c, units }: { c: Check; units: Units }) {
  const w = (n: number | null) => weight(n, units);
  return (
    <li className={`eq-check is-${c.status}`}>
      <div className="eq-check-head"><strong>{c.label}</strong><span className="badge">{STATUS[c.status]}</span></div>
      {c.remaining !== null && c.actual ? (
        <>
          <div className="eq-bar" aria-hidden="true"><i style={{ width: `${Math.min(100, c.percent ?? 0)}%` }} /></div>
          <div className="eq-check-foot">
            <b>{w(Math.abs(c.remaining))} {c.remaining < 0 ? "over" : "left"}</b>
            <span className="muted small">{w(c.actual.lb)} {c.actual.source} of {w(c.limit)} · {c.limit_source ? <>rating {c.limit_source === "label" ? "from the label" : c.limit_source}</> : "rating's source not noted"}</span>
          </div>
        </>
      ) : <p className="muted small">Missing: {c.missing.join(", ")}.{c.limit !== null && ` The rating is ${w(c.limit)}.`}</p>}
      {c.note && <p className="small">{c.note}</p>}
    </li>
  );
}

/** Truck and RV hitched together: measured size, the weights of one weighing, and what is left of each rating. */
export function RigTab({ e, units }: { e: Equipment; units: Units }) {
  const admin = useCan("admin");
  const [editing, setEditing] = useState(false), [picked, setPicked] = useState<string | null>(null);
  const hitched = e.weighings.filter((w) => w.kind === "hitched");
  const w = hitched.find((x) => x.id === picked) ?? hitched[0];
  const a = w?.analysis, r = e.rig.specs;
  const lb = (v: Weight | null | undefined) => (v ? weight(v.lb, units) : null);
  const v = a && verdict(a);
  const alone = e.weighings.find((x) => x.analysis.truck_only);
  return (
    <>
      <section className="tile">
        <div className="row eq-title"><h3 className="grow">Size when hitched</h3>{admin && !editing && <button onClick={() => setEditing(true)}>{r.length_in === null && r.height_in === null ? "Enter measurements" : "Edit"}</button>}</div>
        {editing ? <RigEditor rig={e.rig} onDone={() => setEditing(false)} /> : (
          <>
            <div className="eq-figures">
              <Figure label="Combined length" value={r.length_in === null ? null : size(r.length_in, units)} source="measured">
                {r.length_in === null ? "Measure from the truck's front bumper to the RV's rear. Adding the two lengths would be wrong, because the RV overlaps the truck's bed." : r.length_on && `on ${day(r.length_on)}`}
              </Figure>
              <Figure label="Highest point" value={r.height_in === null ? null : size(r.height_in, units)} source="measured">
                {r.height_in === null ? <>Measure to the highest point while hitched. The RV alone is {size(e.rv.height_in, units)}, {e.rv.height_measured ? "measured" : "published"}.</> : r.height_on && `on ${day(r.height_on)}`}
              </Figure>
            </div>
            {r.notes && <p className="ri-notes small">{r.notes}</p>}
          </>
        )}
      </section>

      {!w || !a || !v ? (
        <section className="tile">
          <h3>Weights</h3>
          <p>No weighing with the RV hitched is entered yet, so nothing can be said about the remaining capacity.</p>
          {alone && <p className="muted">The truck alone weighed {lb(alone.analysis.truck_only)} on {day(alone.weighed_on)}.</p>}
          <Link className="button-link" to="/equipment?tab=weights">Weight Records</Link>
        </section>
      ) : (
        <>
          <section className={`tile eq-verdict eq-${v.tone}`} role="status">
            <strong>{v.title}</strong>
            <p>{v.text}</p>
          </section>
          <section className="tile">
            <div className="row eq-title">
              <h3 className="grow">Weights</h3>
              {hitched.length > 1 ? (
                <select aria-label="Weighing" value={w.id} onChange={(ev) => setPicked(ev.target.value)}>
                  {hitched.map((x, n) => <option key={x.id} value={x.id}>{day(x.weighed_on)}{x.location && `, ${x.location}`}{n === 0 ? " (latest)" : ""}</option>)}
                </select>
              ) : <span className="muted small">{day(w.weighed_on)}{w.location && `, ${w.location}`}</span>}
            </div>
            <div className="eq-figures">
              <Figure label="Combined weight" value={lb(a.total)} source={a.total?.source} />
              <Figure label="Truck, hitched" value={lb(a.truck)} source={a.truck?.source}>{a.truck ? "steer and drive axles" : "Needs the steer and drive axle weights."}</Figure>
              <Figure label="Truck alone" value={lb(a.truck_only)} source={a.truck_only?.source} />
              <Figure label="Trailer" value={lb(a.trailer)} source={a.trailer?.source}>
                {a.trailer ? "axles and pin weight" : w.trailer_lb !== null ? `Its axles carried ${weight(w.trailer_lb, units)}. The pin weight comes on top.` : "Needs a truck-only weight."}
              </Figure>
              <Figure label="Pin weight" value={lb(a.pin)} source={a.pin?.source}>{a.pin ? a.pin_pct !== null && `${a.pin_pct}% of the trailer` : a.pin_problem}</Figure>
            </div>
            {a.notes.map((n) => <p key={n} className="notice small">{n}</p>)}
          </section>
          <section className="tile">
            <h3>Remaining capacity</h3>
            <ul className="eq-checks">{a.checks.map((c) => <CheckRow key={c.key} c={c} units={units} />)}</ul>
            <p className="muted small">Published figures come from the manufacturer, calculated ones from scale weights, measured ones from a scale or tape. Ratings are edited on the RV and Truck tabs.</p>
          </section>
        </>
      )}
    </>
  );
}

function RigEditor({ rig, onDone }: { rig: Equipment["rig"]; onDone: () => void }) {
  const s = rig.specs, feet = (n: number | null): [string, string] => (n === null ? ["", ""] : (toFeet(n).map((x) => textOf(x)) as [string, string]));
  const [version] = useState(rig.version);
  const [length, setLength] = useState(feet(s.length_in)), [height, setHeight] = useState(feet(s.height_in));
  const [lengthOn, setLengthOn] = useState(s.length_on ?? today()), [heightOn, setHeightOn] = useState(s.height_on ?? today());
  const [notes, setNotes] = useState(s.notes), [bad, setBad] = useState(false);
  const save = useSave((body: unknown) => put("/api/equipment/rig", body), onDone);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const l = fromFeet(...length), h = fromFeet(...height);
    if ([l, h].some((x) => x !== null && !(x > 0))) { setBad(true); return; }
    setBad(false);
    save.mutate({ version, specs: { length_in: l, length_on: l === null ? null : lengthOn || null, height_in: h, height_on: h === null ? null : heightOn || null, notes } });
  };
  return (
    <form onSubmit={submit} className="ri-form">
      <p className="muted small">Only enter what you measured on the hitched rig, ready to travel.</p>
      <div className="ri-fields">
        <SizeInput label="Combined length" value={length} onChange={setLength} />
        <label className="field"><span>Length measured on</span><input type="date" value={lengthOn} onChange={(e) => setLengthOn(e.target.value)} /></label>
        <SizeInput label="Highest point" value={height} onChange={setHeight} />
        <label className="field"><span>Height measured on</span><input type="date" value={heightOn} onChange={(e) => setHeightOn(e.target.value)} /></label>
      </div>
      <label className="field"><span>Notes</span><textarea rows={2} maxLength={2000} value={notes} placeholder="Tire pressure, hitch height, what the highest point is…" onChange={(e) => setNotes(e.target.value)} /></label>
      {(bad || save.error) && <p className="error" role="alert">{bad ? "Use feet and inches above 0, or leave both empty." : errorMessage(save.error)}</p>}
      <div className="row"><button className="primary" disabled={save.isPending}>Save</button><button type="button" onClick={onDone}>Cancel</button></div>
    </form>
  );
}
