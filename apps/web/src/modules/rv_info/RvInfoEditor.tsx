import { useState, type FormEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { errorMessage, put } from "../../core/api";
import { fromFeet, RV_INFO_KEY, toFeet, useRvInfo, type RvInfo } from "./data";

type SizeKey = "height_in" | "length_in" | "width_in" | "interior_height_in";
type NumberKey = "dry_weight_lb" | "pin_weight_lb" | "gvwr_lb" | "axle_rating_lb" | "fresh_gal" | "gray_gal" | "black_gal" | "slideouts" | "sleeps";

const SIZES: [SizeKey, string][] = [
  ["height_in", "Exterior height"], ["length_in", "Exterior length"], ["width_in", "Exterior width"], ["interior_height_in", "Interior height"],
];
const NUMBERS: [NumberKey, string][] = [
  ["dry_weight_lb", "Dry weight, UVW (lb)"], ["pin_weight_lb", "Hitch / pin weight (lb)"], ["gvwr_lb", "GVWR (lb)"],
  ["axle_rating_lb", "Axle rating, all axles together (lb)"],
  ["fresh_gal", "Fresh water (gal)"], ["gray_gal", "Gray water (gal)"], ["black_gal", "Black water (gal)"],
  ["slideouts", "Slideouts"], ["sleeps", "Sleeps up to"],
];

/** Loads the specs, then shows the form. Used on the RV tab and under Modules. */
export function RvInfoSettings() {
  const info = useRvInfo().data;
  return info ? <RvInfoEditor info={info} /> : <p className="muted">Turn the module on to edit the specs.</p>;
}

export function RvInfoEditor({ info, onDone }: { info: RvInfo; onDone?: () => void }) {
  const qc = useQueryClient();
  const [form, setForm] = useState(info);
  const [sizes, setSizes] = useState(() => Object.fromEntries(SIZES.map(([k]) => {
    const v = info[k];
    return [k, v === null ? ["", ""] : toFeet(v).map(String)];
  })) as Record<SizeKey, string[]>);
  const [numbers, setNumbers] = useState(() => Object.fromEntries(NUMBERS.map(([k]) => [k, info[k] === null ? "" : String(info[k])])) as Record<NumberKey, string>);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ text: string; bad: boolean } | null>(null);

  const save = async (e: FormEvent) => {
    e.preventDefault();
    const body: RvInfo = { ...form };
    for (const [k, label] of SIZES) {
      const v = fromFeet(sizes[k][0], sizes[k][1]);
      if (v !== null && !(v > 0)) { setMessage({ text: `Check ${label.toLowerCase()}: use feet and inches.`, bad: true }); return; }
      body[k] = v;
    }
    for (const [k] of NUMBERS) body[k] = numbers[k].trim() === "" ? null : Number(numbers[k]);
    setBusy(true);
    try {
      await put("/api/modules/rv_info/settings", body);
      await qc.invalidateQueries({ queryKey: RV_INFO_KEY });
      setMessage({ text: "Saved.", bad: false });
      onDone?.();
    } catch (err) {
      setMessage({ text: errorMessage(err), bad: true });
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={save} className="ri-form">
      <label className="field"><span>RV</span><input value={form.name} maxLength={120} onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
      <div className="ri-fields">
        {SIZES.map(([k, label]) => (
          <fieldset key={k} className="field ri-size">
            <legend>{label}</legend>
            {["ft", "in"].map((unit, i) => (
              <label key={unit}>
                <input type="number" min={0} max={i === 1 ? 11.99 : undefined} step={i === 1 ? "any" : 1} inputMode="decimal" aria-label={`${label}, ${unit === "ft" ? "feet" : "inches"}`}
                  value={sizes[k][i]} onChange={(e) => setSizes({ ...sizes, [k]: i === 0 ? [e.target.value, sizes[k][1]] : [sizes[k][0], e.target.value] })} />
                <span>{unit}</span>
              </label>
            ))}
          </fieldset>
        ))}
      </div>
      <label className="check"><input type="checkbox" checked={form.height_measured} onChange={(e) => setForm({ ...form, height_measured: e.target.checked })} /> I measured this height on the RV, to its highest point</label>
      <div className="ri-fields">
        {NUMBERS.map(([k, label]) => (
          <label key={k} className="field"><span>{label}</span>
            <input type="number" min={0} step={k === "slideouts" || k === "sleeps" ? 1 : "any"} value={numbers[k]} onChange={(e) => setNumbers({ ...numbers, [k]: e.target.value })} />
          </label>
        ))}
        <label className="field"><span>Propane</span><input value={form.propane} maxLength={60} onChange={(e) => setForm({ ...form, propane: e.target.value })} /></label>
      </div>
      <label className="check"><input type="checkbox" checked={form.ratings_from_label} onChange={(e) => setForm({ ...form, ratings_from_label: e.target.checked })} /> I read the GVWR and axle rating from the RV's own label</label>
      <label className="field"><span>Notes</span><textarea rows={3} maxLength={2000} value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} /></label>
      <label className="check"><input type="checkbox" checked={form.show_on_dashboard} onChange={(e) => setForm({ ...form, show_on_dashboard: e.target.checked })} /> Show height and length on the dashboard and wall display</label>
      {message && <p className={message.bad ? "error" : "good"} role="status">{message.text}</p>}
      <div className="row">
        <button className="primary" disabled={busy}>Save</button>
        {onDone && <button type="button" onClick={onDone}>Cancel</button>}
      </div>
    </form>
  );
}
