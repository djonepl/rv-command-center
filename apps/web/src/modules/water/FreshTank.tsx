import { ago } from "../control_center/format";
import { CONFIDENCE, fmt, when } from "./data";
import type { Breakdown, WaterNow } from "./types";
import { useWaterPlaces } from "./data";

/** What is left in the freshwater tank. An estimate, and it says how sure it is. */
export function FreshTank({ w, now }: { w: WaterNow; now: number }) {
  const t = w.fresh, f = fmt(w.display);
  if (!t) return null;
  const range = t.low_gallons !== null && t.high_gallons !== null && Math.abs(t.high_gallons - t.low_gallons) > 1;
  return (
    <div className="tile">
      <header className="cc-card-head"><h3>FRESHWATER LEFT</h3>{t.confidence && <span className={`badge w-badge w-${CONFIDENCE[t.confidence].tone}`}>{CONFIDENCE[t.confidence].label}</span>}</header>
      <div className="cc-stats">
        <div><span className="muted small">In the tank</span><strong>{t.gallons === null ? (t.pct === null ? "—" : `≈ ${Math.round(t.pct)}%`) : `≈ ${f.total(t.gallons)}`}</strong>
          <span className="muted small">{t.pct !== null && t.gallons !== null && `≈ ${Math.round(t.pct)}%`}{range && `, sensor allows ${f.total(t.low_gallons, false)} to ${f.total(t.high_gallons)}`}</span></div>
        <div><span className="muted small">Lasts about</span><strong>{t.days_left === null ? "—" : t.days_left >= 10 ? `${Math.round(t.days_left)} days` : `${t.days_left} day${t.days_left === 1 ? "" : "s"}`}</strong>
          <span className="muted small">{t.days_left !== null ? (t.on_city_water ? "when you use the pump" : "at your usual use") : w.fill ? "After the fill" : "Needs a day or more on the pump"}</span></div>
        <div><span className="muted small">Usual use on the pump</span><strong>{t.per_day === null ? "—" : `≈ ${f.total(t.per_day)}`}</strong><span className="muted small">{t.per_day === null ? "Not enough data yet" : `per day, from ${t.per_day_from_days} days`}</span></div>
        <div><span className="muted small">Last fill</span><strong>{t.last_fill ? `${t.last_fill.estimated ? "≈ " : ""}${f.vol(t.last_fill.gallons)}` : "—"}</strong><span className="muted small">{t.last_fill ? when(t.last_fill.ended_at, w.timezone) : "None recorded"}</span></div>
      </div>
      <p className="muted small">Worked out from the tank sensor's steps{t.since && ` (last known level ${ago(t.since, now)}${t.since_kind === "fill" ? ", at the end of a fill" : ""})`} and earlier use. The meter does not see water the pump takes from the tank.</p>
    </div>
  );
}

const PERIODS = [["today", "Today"], ["month", "This month"], ["year", "This year"], ["lifetime", "Since tracking began"]] as const;

/** Where the water went. The parts always add up to the total. */
export function Accounting({ w }: { w: WaterNow }) {
  const f = fmt(w.display), b = w.breakdown;
  if (!b) return null;
  const rows: [string, Breakdown][] = PERIODS.map(([k, label]) => [label, b[k]]);
  if (w.stay) rows.push(["This stay", w.stay]);
  const unknown = rows.some(([, x]) => (x.unclassified_gallons ?? 0) >= 0.005);
  return (
    <div className="tile">
      <header className="cc-card-head"><h3>WHERE IT WENT</h3><span className="muted small">{f.volName}</span></header>
      <table className="pt-table small">
        <thead><tr><th></th><th>All water in</th><th>Used directly</th><th>Into the tank</th>{unknown && <th>Unclassified</th>}<th className="w-wide">Of it estimated</th></tr></thead>
        <tbody>{rows.map(([label, x]) => (
          <tr key={label}><td>{label}</td><td><strong>{f.vol(x.gallons, false)}</strong></td><td>{f.vol(x.direct_gallons, false)}</td><td>{f.vol(x.fill_gallons, false)}</td>
            {unknown && <td>{f.vol(x.unclassified_gallons, false)}</td>}<td className="w-wide">{x.estimated >= 0.005 ? `≈ ${f.vol(x.estimated, false)}` : "none"}</td></tr>
        ))}</tbody>
      </table>
      {unknown && <p className="muted small">Unclassified came in while contact with the meter was lost, or in a session that looks like a fill and waits for your answer.</p>}
    </div>
  );
}

/** Water per place the RV stopped at. */
export function Places({ w }: { w: WaterNow }) {
  const list = useWaterPlaces().data?.places ?? [];
  const f = fmt(w.display);
  if (!list.length) return null;
  return (
    <>
      <h2 className="pt-h2">By place</h2>
      <div className="tile w-table"><table className="pt-table small">
        <thead><tr><th>Place</th><th>Since</th><th>All water in</th><th>Used directly</th><th>Into the tank</th><th className="w-wide">Per day</th></tr></thead>
        <tbody>{list.map((p) => (
          <tr key={p.id}><td>{p.name}{p.current && <span className="muted"> · now</span>}</td><td>{when(p.from, w.timezone)}</td><td>{p.estimated >= 0.005 && "≈ "}{f.vol(p.gallons)}</td><td>{f.vol(p.direct_gallons)}</td><td>{f.vol(p.fill_gallons)}</td><td className="w-wide">{f.vol(p.per_day)}</td></tr>
        ))}</tbody>
      </table></div>
    </>
  );
}
