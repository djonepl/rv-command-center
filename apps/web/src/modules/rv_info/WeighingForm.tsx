import { useState, type FormEvent } from "react";
import { api, errorMessage, post, put } from "../../core/api";
import { PICTURES_AND_PDF, upload } from "../../core/upload";
import { FileButton, numberOf, textOf } from "./parts";
import { day, today, useSave, type Equipment, type Weighing, type WeighingInput } from "./rig";

const POUNDS = ["steer_lb", "drive_lb", "trailer_lb", "gross_lb", "truck_only_lb"] as const;
const LEVELS = ["fresh_pct", "gray_pct", "black_pct", "fuel_pct"] as const;
type Field = (typeof POUNDS)[number] | (typeof LEVELS)[number];
const LABEL: Record<Field, string> = {
  steer_lb: "Steer axle", drive_lb: "Drive axle", trailer_lb: "Trailer axles", gross_lb: "Gross weight", truck_only_lb: "Truck alone, same visit",
  fresh_pct: "Fresh water", gray_pct: "Gray tanks", black_pct: "Black tank", fuel_pct: "Truck's fuel",
};

export function WeighingForm({ e, weighing, onDone }: { e: Equipment; weighing: Weighing | null; onDone: () => void }) {
  const w = weighing;
  const [kind, setKind] = useState(w?.kind ?? "hitched"), [on, setOn] = useState(w?.weighed_on ?? today()), [location, setLocation] = useState(w?.location ?? "");
  const [f, setF] = useState(() => Object.fromEntries([...POUNDS, ...LEVELS].map((k) => [k, textOf(w?.[k] ?? null)])) as Record<Field, string>);
  const [compare, setCompare] = useState(w?.compare_id ?? ""), [same, setSame] = useState(w?.same_load ?? false);
  const [notes, setNotes] = useState(w?.notes ?? ""), [file, setFile] = useState<File | null>(null), [bad, setBad] = useState<string | null>(null);
  // Once it is saved, a ticket that failed to upload is tried again on the same record.
  const [saved, setSaved] = useState<string | null>(w?.id ?? null);
  const save = useSave(async (body: WeighingInput) => {
    let id = saved;
    if (id) await put(`/api/equipment/weighings/${id}`, body);
    else setSaved(id = (await post<{ id: string }>("/api/equipment/weighings", body)).id);
    if (file) await upload(`/api/equipment/weighings/${id}/ticket?name=${encodeURIComponent(file.name)}`, file);
  }, onDone);
  const levels = useSave(async () => {
    const now = await api<Record<string, number | null>>("/api/equipment/levels");
    const known = Object.entries(now).filter(([, v]) => v !== null);
    if (known.length === 0) throw new Error("The tank sensors are not reporting right now.");
    setF((x) => ({ ...x, ...Object.fromEntries(known.map(([k, v]) => [k, String(v)])) }));
  });
  const hitched = kind === "hitched";
  const others = e.weighings.filter((x) => x.kind === "truck_only" && x.id !== w?.id);
  const alone = hitched && (f.truck_only_lb.trim() !== "" || compare !== "");
  const axles = (hitched ? POUNDS.slice(0, 3) : POUNDS.slice(0, 2)).map((k) => numberOf(f[k]));
  const sum = axles.every((n) => n !== null && n > 0) ? axles.reduce<number>((t, n) => t + (n ?? 0), 0) : null;
  const gross = numberOf(f.gross_lb);

  const submit = (ev: FormEvent) => {
    ev.preventDefault();
    const n = Object.fromEntries([...POUNDS, ...LEVELS].map((k) => [k, numberOf(f[k])])) as Record<Field, number | null>;
    const wrong = POUNDS.find((k) => n[k] !== null && !(Number.isInteger(n[k]) && n[k]! > 0)) ?? LEVELS.find((k) => n[k] !== null && !(n[k]! >= 0 && n[k]! <= 100));
    if (wrong) { setBad(`Check ${LABEL[wrong].toLowerCase()}. Leave it empty if you don't know it.`); return; }
    setBad(null);
    save.mutate({
      ...n, kind, weighed_on: on, location, notes, trailer_lb: hitched ? n.trailer_lb : null, truck_only_lb: hitched ? n.truck_only_lb : null,
      compare_id: hitched && n.truck_only_lb === null ? compare || null : null, same_load: alone && same,
    });
  };
  const input = (k: Field, unit: string) => (
    <label key={k} className="field"><span>{LABEL[k]} ({unit})</span><input inputMode="decimal" autoComplete="off" value={f[k]} onChange={(ev) => setF({ ...f, [k]: ev.target.value })} /></label>
  );
  return (
    <form className="tile ri-form eq-form" onSubmit={submit}>
      <h2 className="ri-name">{w ? "Edit weighing" : "Add weighing"}</h2>
      <div className="seg" role="group" aria-label="What was weighed">
        {([["hitched", "Truck and RV"], ["truck_only", "Truck alone"]] as const).map(([k, l]) => <button key={k} type="button" className={kind === k ? "primary" : ""} aria-pressed={kind === k} onClick={() => setKind(k)}>{l}</button>)}
      </div>
      <div className="ri-fields">
        <label className="field"><span>Date</span><input type="date" required value={on} onChange={(ev) => setOn(ev.target.value)} /></label>
        <label className="field"><span>Location</span><input maxLength={160} value={location} placeholder="Scale, truck stop, town" onChange={(ev) => setLocation(ev.target.value)} /></label>
      </div>
      <h3>From the ticket</h3>
      <div className="ri-fields">{(hitched ? POUNDS.slice(0, 4) : (["steer_lb", "drive_lb", "gross_lb"] as const)).map((k) => input(k, "lb"))}</div>
      {sum !== null && (gross === null ? <p className="muted small">The axles add up to {sum.toLocaleString()} lb.</p>
        : Math.abs(sum - gross) > 60 && <p className="notice small">The axles add up to {sum.toLocaleString()} lb, not {gross.toLocaleString()} lb. Check the ticket.</p>)}
      {hitched && (
        <>
          <h3>Truck alone, for the pin weight</h3>
          <div className="ri-fields">
            {input("truck_only_lb", "lb")}
            {others.length > 0 && !f.truck_only_lb.trim() && (
              <label className="field"><span>Or compare with an earlier weighing</span>
                <select value={compare} onChange={(ev) => { setCompare(ev.target.value); setSame(false); }}>
                  <option value="">None</option>
                  {others.map((x) => <option key={x.id} value={x.id}>{day(x.weighed_on)}{x.analysis.truck_only && `, ${x.analysis.truck_only.lb.toLocaleString()} lb`}{x.fuel_pct !== null && `, fuel ${x.fuel_pct}%`}</option>)}
                </select>
              </label>
            )}
          </div>
          {alone && <label className="check"><input type="checkbox" checked={same} onChange={(ev) => setSame(ev.target.checked)} /> Same fuel, passengers and cargo in the truck both times. Without this, no pin weight is calculated.</label>}
        </>
      )}
      <h3>Load</h3>
      <div className="ri-fields">{LEVELS.map((k) => input(k, "%"))}</div>
      {on === today() && <button type="button" disabled={levels.isPending} onClick={() => levels.mutate(undefined)}>Fill in the tank levels from now</button>}
      <label className="field"><span>Passengers and cargo</span><textarea rows={2} maxLength={4000} value={notes} placeholder="Who was in the truck, what was in the bed…" onChange={(ev) => setNotes(ev.target.value)} /></label>
      {!w && <div className="row"><FileButton accept={PICTURES_AND_PDF} label={file ? "Change the ticket" : "Attach the ticket (photo or PDF)"} onPick={setFile} />{file && <span className="small">{file.name}</span>}</div>}
      {(bad || save.error || levels.error) && <p className="error" role="alert">{bad ?? errorMessage(save.error ?? levels.error)}{!w && saved && " The weighing itself is saved."}</p>}
      <div className="row"><button className="primary" disabled={save.isPending}>{save.isPending ? "Saving…" : "Save"}</button><button type="button" onClick={onDone}>Cancel</button></div>
    </form>
  );
}
