import { useState } from "react";
import type { CSSProperties } from "react";
import { errorMessage } from "../../core/api";
import { useMe } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { useNow } from "../tbb_power/cards";
import { fillLevel, fillLeft, fmt, lasted, useFillAction, useFills, when } from "./data";
import type { WaterNow } from "./types";

const FROM: Record<string, string> = { rv_info: " (from RV info)", tank: "", water: "" };

/** Filling the freshwater tank: start, progress, stop, and a suggestion when it looks like somebody filled it. */
export function FillPanel({ w }: { w: WaterNow }) {
  const me = useMe().data;
  const can = !!me && atLeast(me.role, "member");
  const act = useFillAction();
  const now = useNow(w.fill ? 1000 : 60_000);
  const [target, setTarget] = useState<string | null>(null);
  const f = fmt(w.display), x = w.fill, hint = w.suggested_fill, t = w.tank;
  const goal = Number(target ?? t.target_pct);
  if (!x && !can) return null;
  return (
    <div className={`tile w-fill ${x ? "on" : ""}`}>
      {hint && !x && (
        <div className="w-hint">
          <p className="grow"><strong>Was this a freshwater fill?</strong> {f.vol(hint.gallons)} came in {when(hint.started_at, w.timezone)}, and the tank went from {hint.start_pct}% to {hint.end_pct}%.</p>
          {can && <div className="row">
            <button type="button" className="primary" disabled={act.isPending} onClick={() => act.mutate({ path: `fills/${hint.id}/confirm` })}>Yes, a fill</button>
            <button type="button" disabled={act.isPending} onClick={() => act.mutate({ path: `fills/${hint.id}/dismiss` })}>No</button>
          </div>}
        </div>
      )}
      {x ? (
        <>
          <header className="cc-card-head"><h3>FILLING THE FRESHWATER TANK</h3><span className="muted small">{lasted((now - Date.parse(x.started_at)) / 1000)}</span></header>
          <FillBar w={w} />
          {(x.may_be_full || x.target_reached) && (
            <p className="w-watch" role="alert"><strong>{x.target_reached ? `The target of ${x.target_pct}% is reached.` : "The tank may be almost full."}</strong> Watch the tank and be ready to close the water. RVCC cannot stop it.</p>
          )}
          <div className="cc-stats">
            <div><span className="muted small">Added</span><strong>{x.estimated && "≈ "}{f.vol(x.gallons)}</strong></div>
            <div><span className="muted small">Tank sensor</span><strong>{x.tank_pct === null ? "—" : `${Math.round(x.tank_pct)}%`}</strong><span className="muted small">{x.start_pct === null ? "Start unknown" : `Started at ${Math.round(x.start_pct)}%`}</span></div>
            <div><span className="muted small">Flow now</span><strong>{f.flow(x.flow_gpm)}</strong><span className="muted small">Average {f.flow(x.avg_gpm)}</span></div>
            <div><span className="muted small">Still to add</span><strong>{fillLeft(x, f)}</strong><span className="muted small">to {x.target_pct}%{x.capacity_gal ? ` of ${f.total(x.capacity_gal)}${FROM[x.capacity_from ?? ""] ?? ""}` : ""}</span></div>
            <div><span className="muted small">Done in about</span><strong>{x.eta_seconds === null ? "—" : lasted(Math.round(x.eta_seconds / 60) * 60)}</strong>
              <span className="muted small">{x.eta_seconds !== null ? "at this flow" : x.target_reached ? "Target reached" : !x.capacity_gal ? "Needs the tank's capacity" : !x.precise ? "Known after the sensor's next step" : "Water is not running"}</span></div>
          </div>
          {can && <div className="row">
            <button type="button" className="primary" disabled={act.isPending} onClick={() => act.mutate({ path: "fill/stop" })}>Finish fill</button>
            <button type="button" disabled={act.isPending} onClick={() => act.mutate({ path: "fill/cancel" })}>Cancel, this is no fill</button>
          </div>}
          <p className="muted small">The tank sensor reports in steps of about a third, so the level between steps is an estimate. Water used in the RV meanwhile is counted as part of the fill.</p>
        </>
      ) : (
        <form className="row w-fill-start" onSubmit={(e) => { e.preventDefault(); act.mutate({ path: "fill/start", body: { target_pct: goal } }); }}>
          <button className="primary" disabled={act.isPending || !w.tracking_since || !(goal >= 10 && goal <= 100)}>Start freshwater fill</button>
          <label className="row"><span className="muted small">up to</span><input type="number" min={10} max={100} value={target ?? t.target_pct} onChange={(e) => setTarget(e.target.value)} aria-label="Target in percent" /><span className="muted small">%</span></label>
          <span className="muted small grow">{t.pct === null ? "Tank level unknown." : `The tank reads ${Math.round(t.pct)}%.`} Press it, then open the water. Water from then on counts as the fill.</span>
        </form>
      )}
      {act.isError && <p className="error small">{errorMessage(act.error)}</p>}
    </div>
  );
}

function FillBar({ w }: { w: WaterNow }) {
  const x = w.fill!;
  if (x.low_pct === null || x.high_pct === null) return null;
  return (
    <div className="w-level" role="img" aria-label={`Estimated level: ${fillLevel(x)}`}>
      <div className="w-level-bar" style={{ "--lo": `${x.low_pct}%`, "--hi": `${x.high_pct}%`, "--goal": `${x.target_pct ?? 100}%` } as CSSProperties}><i className="lo" /><i className="hi" /><i className="goal" /></div>
      <span className="small">{fillLevel(x)}</span>
    </div>
  );
}

/** Earlier fills. Nothing until there is one. */
export function FillHistory({ w }: { w: WaterNow }) {
  const list = useFills().data?.fills.filter((x) => x.status === "done");
  const f = fmt(w.display);
  if (!list?.length) return null;
  return (
    <>
      <h2 className="pt-h2">Freshwater fills</h2>
      <div className="tile"><table className="pt-table small">
        <thead><tr><th>Started</th><th>Added</th><th>Level</th><th className="w-wide">Water ran</th><th className="w-wide">Average</th></tr></thead>
        <tbody>{list.map((x) => (
          <tr key={x.id}><td>{when(x.started_at, w.timezone)}</td><td>{x.estimated && "≈ "}{f.vol(x.gallons)}</td>
            <td>{x.start_pct === null ? "?" : Math.round(x.start_pct)} → {x.end_pct === null ? "?" : Math.round(x.end_pct)}%</td>
            <td className="w-wide">{lasted(x.flow_seconds)}</td><td className="w-wide">{f.flow(x.avg_gpm)}</td></tr>
        ))}</tbody>
      </table></div>
    </>
  );
}
