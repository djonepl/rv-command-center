import { useState } from "react";
import { Choice, Switch } from "../atlas/AtlasPage";
import { LEVELS, type Allow, type Category, type Level, type Preferences } from "./data";

const ALLOW: [Allow, string][] = [["urgent", "Urgent and critical"], ["critical", "Only critical"], ["none", "Nothing"]];

/** A time that is saved when the field is left, not on every digit. */
function Time({ label, value, onChange }: { label: string; value: string; onChange: (v: string) => void }) {
  const [draft, setDraft] = useState<string | null>(null);
  return <input type="time" aria-label={label} value={draft ?? value} onChange={(e) => setDraft(e.target.value)}
    onBlur={() => { if (draft && draft !== value) onChange(draft); setDraft(null); }} />;
}

export function QuietHours({ p, onChange }: { p: Pick<Preferences, "quiet_hours" | "quiet_start" | "quiet_end" | "quiet_allow">; onChange: (patch: Partial<Preferences>) => void }) {
  return (
    <>
      <Switch label="Quiet hours" hint="For phones. Speakers have their own quiet hours. What is held back stays in the history." checked={p.quiet_hours} onChange={(v) => onChange({ quiet_hours: v })} />
      {p.quiet_hours && (
        <>
          <div className="at-setting"><span className="grow">From and until</span>
            <span className="nt-times"><Time label="Quiet from" value={p.quiet_start} onChange={(v) => onChange({ quiet_start: v })} /> <Time label="Quiet until" value={p.quiet_end} onChange={(v) => onChange({ quiet_end: v })} /></span></div>
          <Choice label="Still comes through" value={p.quiet_allow} options={ALLOW} onChange={(v) => onChange({ quiet_allow: v })} />
        </>
      )}
    </>
  );
}

/** One lowest priority per category. inherit: "as the household" is a choice (for a person). */
export function CategoryLevels({ catalog, values, inherit = false, onChange }: { catalog: Category[]; values: Partial<Record<string, Level>>; inherit?: boolean; onChange: (v: Partial<Record<string, Level>>) => void }) {
  return (
    <>
      {catalog.map((c) => (
        <Choice key={c.id} label={c.label} hint={c.future ? "Nothing in RVCC reports this yet." : undefined} value={values[c.id] ?? (inherit ? "" : c.default)}
          options={[...(inherit ? [["", "As the household"] as [string, string]] : []), ...LEVELS]}
          onChange={(v) => {
            const next = { ...values };
            if (v === "") delete next[c.id]; else next[c.id] = v as Level;
            onChange(next);
          }} />
      ))}
    </>
  );
}
