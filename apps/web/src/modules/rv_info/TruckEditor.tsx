import { useState, type FormEvent } from "react";
import { errorMessage, put } from "../../core/api";
import { fromFeet, toFeet } from "./data";
import { numberOf, SizeInput, textOf } from "./parts";
import { SOURCE, useSave, type Equipment, type Source, type TruckSpecs } from "./rig";

type Key = keyof TruckSpecs;
type Kind = "text" | "size" | "number" | "date";
const GROUPS: [string, [Key, string, Kind][]][] = [
  ["Vehicle", [["year", "Year", "number"], ["manufacturer", "Manufacturer", "text"], ["model", "Model", "text"], ["trim", "Trim", "text"], ["vin", "VIN", "text"],
    ["plate", "License plate", "text"], ["plate_state", "Registration state", "text"], ["purchased_on", "Purchase date", "date"]]],
  ["Weight and towing ratings (lb)", [["gvwr_lb", "GVWR", "number"], ["gcwr_lb", "GCWR", "number"], ["gawr_front_lb", "Front GAWR", "number"], ["gawr_rear_lb", "Rear GAWR", "number"],
    ["payload_lb", "Payload on the sticker", "number"], ["curb_lb", "Curb weight", "number"], ["max_fifth_wheel_lb", "Fifth-wheel towing capacity", "number"]]],
  ["Hitch", [["hitch_make", "Manufacturer", "text"], ["hitch_model", "Model", "text"], ["hitch_rating_lb", "Weight rating (lb)", "number"],
    ["hitch_vertical_lb", "Maximum vertical load (lb)", "number"], ["hitch_weight_lb", "Installed weight (lb)", "number"]]],
  ["Dimensions", [["height_in", "Height", "size"], ["length_in", "Length", "size"], ["width_in", "Width", "size"], ["width_mirrors_in", "Width with mirrors", "size"],
    ["wheelbase_in", "Wheelbase", "size"], ["bed_length_in", "Bed length", "size"]]],
  ["Powertrain", [["engine", "Engine", "text"], ["transmission", "Transmission", "text"], ["drivetrain", "Drivetrain", "text"], ["axle_ratio", "Axle ratio", "text"],
    ["fuel_gal", "Fuel capacity (gal)", "number"], ["def_gal", "DEF capacity (gal)", "number"]]],
  ["Tires", [["tire_front", "Front size", "text"], ["tire_rear", "Rear size", "text"], ["tire_front_psi", "Front pressure, recommended (psi)", "number"], ["tire_rear_psi", "Rear pressure, recommended (psi)", "number"]]],
];
const FIELDS = GROUPS.flatMap(([, f]) => f);

export function TruckEditor({ truck, onDone }: { truck: Equipment["truck"]; onDone: () => void }) {
  const s = truck.specs;
  const [version] = useState(truck.version); // what this form was opened with, so another person's change is noticed
  const [text, setText] = useState(() => Object.fromEntries(FIELDS.filter(([, , k]) => k !== "size").map(([k]) => [k, String(s[k] ?? "")])) as Record<string, string>);
  const [sizes, setSizes] = useState(() => Object.fromEntries(FIELDS.filter(([, , k]) => k === "size").map(([k]) => {
    const v = s[k] as number | null;
    return [k, v === null ? ["", ""] : toFeet(v).map((n) => textOf(n))];
  })) as Record<string, [string, string]>);
  const [sources, setSources] = useState<Record<string, Source | "">>({ ...truck.sources });
  const [wheels, setWheels] = useState(s.rear_wheels ?? "");
  const [notes, setNotes] = useState(s.notes);
  const [bad, setBad] = useState<string | null>(null);
  const save = useSave((body: unknown) => put("/api/equipment/truck", body), onDone);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const specs: Record<string, unknown> = { rear_wheels: wheels || null, notes };
    for (const [k, label, kind] of FIELDS) {
      const v = kind === "size" ? fromFeet(...sizes[k]) : kind === "number" ? numberOf(text[k]) : kind === "date" ? text[k] || null : text[k].trim();
      if (typeof v === "number" && !(v > 0)) { setBad(`Check ${label}: it has to be a number above 0. Leave it empty if you don't know it.`); return; }
      specs[k] = v;
    }
    setBad(null);
    save.mutate({ version, specs, sources: Object.fromEntries(Object.entries(sources).filter(([, v]) => v)) });
  };
  const source = (k: Key, label: string) => (
    <select className="eq-source" aria-label={`Where ${label} comes from`} value={sources[k] ?? ""} onChange={(e) => setSources({ ...sources, [k]: e.target.value as Source | "" })}>
      <option value="">Source not noted</option>
      {(["label", "measured", "published"] as const).map((v) => <option key={v} value={v}>{SOURCE[v]}</option>)}
    </select>
  );
  return (
    <form onSubmit={submit} className="ri-form eq-form">
      <p className="muted">Fill in what you know and leave the rest empty. For ratings, use the label on the driver's door frame, and say so next to the number: Atlas mentions it when a rating is not confirmed.</p>
      {GROUPS.map(([title, fields]) => (
        <fieldset key={title} className="plain">
          <h3>{title}</h3>
          <div className="ri-fields">
            {fields.map(([k, label, kind]) => (
              <div key={k} className="eq-field">
                {kind === "size" ? <SizeInput label={label} value={sizes[k]} onChange={(v) => setSizes({ ...sizes, [k]: v })} /> : (
                  <label className="field"><span>{label}</span>
                    <input type={kind === "date" ? "date" : "text"} inputMode={kind === "number" ? "decimal" : undefined} autoComplete="off" value={text[k]} onChange={(e) => setText({ ...text, [k]: e.target.value })} />
                  </label>
                )}
                {k !== "year" && (kind === "size" ? sizes[k].some((x) => x) : kind === "number" && text[k]) && source(k, label)}
              </div>
            ))}
            {title === "Powertrain" && (
              <label className="field"><span>Rear wheels</span>
                <select value={wheels} onChange={(e) => setWheels(e.target.value as typeof wheels)}><option value="">Not entered</option><option value="single">Single</option><option value="dual">Dual</option></select>
              </label>
            )}
          </div>
        </fieldset>
      ))}
      <label className="field"><span>Notes</span><textarea rows={3} maxLength={4000} value={notes} onChange={(e) => setNotes(e.target.value)} /></label>
      {(bad || save.error) && <p className="error" role="alert">{bad ?? errorMessage(save.error)}</p>}
      <div className="row">
        <button className="primary" disabled={save.isPending}>Save</button>
        <button type="button" onClick={onDone}>Cancel</button>
      </div>
    </form>
  );
}
