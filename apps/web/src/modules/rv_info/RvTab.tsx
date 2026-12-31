import { useState } from "react";
import { useMe } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { useCCSettings } from "../control_center/data";
import type { Units } from "../control_center/format";
import { size, useRvInfo, volume, weight, type RvInfo } from "./data";
import { RvInfoEditor } from "./RvInfoEditor";

type Row = [string, string | null];

function Specs({ title, rows }: { title: string; rows: Row[] }) {
  const filled = rows.filter(([, v]) => v !== null && v !== "" && v !== "—");
  if (filled.length === 0) return null;
  return (
    <section className="tile">
      <h3>{title}</h3>
      <dl className="ri-specs">{filled.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
    </section>
  );
}

const psi = (v: number | null) => (v === null ? null : `${v} PSI`);

/** Every row shows, as on the Truck tab: what is missing says so. */
function Tires({ info: t, units }: { info: RvInfo; units: Units }) {
  const rows: Row[] = [
    ["Manufacturer", t.tire_make], ["Model", t.tire_model], ["Size", t.tire_size], ["Load range", t.tire_load_range], ["Load index", t.tire_load_index],
    ["Speed rating", t.tire_speed_rating], ["Maximum load per tire (single)", t.tire_max_load_lb === null ? null : weight(t.tire_max_load_lb, units)],
    ["Maximum cold pressure", psi(t.tire_max_psi)], ["Recommended cold pressure", psi(t.tire_psi)],
    ["Number of tires", t.tire_count === null ? null : String(t.tire_count)], ["Wheel diameter", t.tire_wheel_in === null ? null : `${t.tire_wheel_in} in`],
  ];
  return (
    <section className="tile ri-tires">
      <h3>Tires</h3>
      <dl className="ri-specs eq-specs">
        {rows.map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{v ? <>{v}{k === "Recommended cold pressure" && !t.tire_psi_verified && <span className="badge eq-src ri-pending">Pending verification</span>}</> : <span className="eq-missing">Not entered</span>}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

/** The RV's own figures, as before: size, weights, tanks and inside. */
export function RvTab() {
  const q = useRvInfo();
  const me = useMe().data;
  const units = useCCSettings().data?.units ?? "imperial";
  const [editing, setEditing] = useState(false);
  const admin = Boolean(me && atLeast(me.role, "admin"));
  const info = q.data;
  if (!info) return <p className={q.isError ? "error" : "muted"}>{q.isError ? "Couldn't load the RV's specs." : "Loading…"}</p>;
  return (
    <>
      {editing ? <div className="tile"><RvInfoEditor info={info} onDone={() => setEditing(false)} /></div> : (
        <>
          <section className="tile">
            <div className="row eq-title"><h2 className="ri-name grow">{info.name || "RV"}</h2>{admin && <button onClick={() => setEditing(true)}>Edit</button>}</div>
            <div className="ri-hero">
              <div><span>Height</span><strong>{size(info.height_in, units)}</strong></div>
              <div><span>Length</span><strong>{size(info.length_in, units)}</strong></div>
              <div><span>Width</span><strong>{size(info.width_in, units)}</strong></div>
            </div>
            {info.height_in !== null && (info.height_measured
              ? <p className="muted small">Height measured on the RV.</p>
              : <p className="notice small">This is the published height, not a measured one. Measure to the highest point on the roof before relying on it for low bridges: anything added on top, and how the RV sits on the truck, changes it.</p>)}
          </section>
          <div className="ri-grid">
            <Specs title="Weights" rows={[["GVWR (most it may weigh)", weight(info.gvwr_lb, units)], ["Axle rating, all axles", info.axle_rating_lb === null ? "Not entered" : weight(info.axle_rating_lb, units)], ["Dry weight (UVW)", weight(info.dry_weight_lb, units)], ["Hitch / pin weight", weight(info.pin_weight_lb, units)]]} />
            <Specs title="Tanks" rows={[["Fresh water", volume(info.fresh_gal, units)], ["Gray water", volume(info.gray_gal, units)], ["Black water", volume(info.black_gal, units)], ["Propane", info.propane]]} />
            <Specs title="Inside" rows={[["Interior height", size(info.interior_height_in, units)], ["Slideouts", info.slideouts === null ? null : String(info.slideouts)], ["Sleeps up to", info.sleeps === null ? null : String(info.sleeps)]]} />
          </div>
          <Tires info={info} units={units} />
          {info.notes && <section className="tile"><h3>Notes</h3><p className="ri-notes">{info.notes}</p></section>}
        </>
      )}
    </>
  );
}
