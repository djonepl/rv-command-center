import { useRef, useState, type ReactNode } from "react";
import { SOURCE, type Shown } from "./rig";

/** Says whether a figure was measured, calculated, read from a label or only published. */
export function SourceBadge({ source }: { source: Shown }) {
  return <span className={`badge eq-src eq-src-${source ?? "none"}`}>{source ? SOURCE[source] : "Source not noted"}</span>;
}

export type SpecRow = { label: string; value: string | null; source?: Shown; note?: string };

/** Every row is shown: what is missing says so instead of disappearing. */
export function SpecTile({ title, rows, children }: { title: string; rows: SpecRow[]; children?: ReactNode }) {
  return (
    <section className="tile">
      <h3>{title}</h3>
      <dl className="ri-specs eq-specs">
        {rows.map((r) => (
          <div key={r.label}>
            <dt>{r.label}{r.note && <small>{r.note}</small>}</dt>
            <dd>{r.value === null || r.value === "" ? <span className="eq-missing">Not entered</span> : <>{r.value}{r.source !== undefined && <SourceBadge source={r.source} />}</>}</dd>
          </div>
        ))}
      </dl>
      {children}
    </section>
  );
}

export function FileButton({ accept, label, onPick, disabled = false }: { accept: string; label: string; onPick: (f: File) => void; disabled?: boolean }) {
  const input = useRef<HTMLInputElement>(null);
  return (
    <>
      <button type="button" disabled={disabled} onClick={() => input.current?.click()}>{label}</button>
      <input ref={input} type="file" accept={accept} hidden onChange={(e) => {
        const f = e.target.files?.[0];
        e.target.value = "";
        if (f) onPick(f);
      }} />
    </>
  );
}

/** A delete button that asks once more in place. */
export function ConfirmButton({ label, sure, onConfirm, disabled = false }: { label: string; sure: string; onConfirm: () => void; disabled?: boolean }) {
  const [asking, setAsking] = useState(false);
  if (!asking) return <button type="button" disabled={disabled} onClick={() => setAsking(true)}>{label}</button>;
  return (
    <>
      <button type="button" className="danger" disabled={disabled} onClick={onConfirm}>{sure}</button>
      <button type="button" onClick={() => setAsking(false)}>Keep</button>
    </>
  );
}

/** Feet and inches for a size stored in inches. */
export function SizeInput({ label, value, onChange }: { label: string; value: [string, string]; onChange: (v: [string, string]) => void }) {
  return (
    <fieldset className="field ri-size">
      <legend>{label}</legend>
      <label><input type="number" min={0} step={1} inputMode="numeric" aria-label={`${label}, feet`} value={value[0]} onChange={(e) => onChange([e.target.value, value[1]])} /><span>ft</span></label>
      <label><input type="number" min={0} step="any" inputMode="decimal" aria-label={`${label}, inches`} value={value[1]} onChange={(e) => onChange([value[0], e.target.value])} /><span>in</span></label>
    </fieldset>
  );
}

export const numberOf = (s: string): number | null => (s.trim() === "" ? null : Number(s.replace(/,/g, "")));
export const textOf = (n: number | null) => (n === null ? "" : String(n));
