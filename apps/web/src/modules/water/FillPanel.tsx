import { useState } from "react";
import type { CSSProperties } from "react";
import { errorMessage } from "../../core/api";
import { useMe } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { useNow } from "../tbb_power/cards";
import { clockTime, CONFIDENCE, fillGoal, fillLeft, fillLevel, fmt, lasted, neededGallons, PHASE, planBody, PRESETS, useFillAction, useFills, usePlanFill, when } from "./data";
import type { Plan } from "./data";
import type { ActiveFill, WaterNow } from "./types";

const FROM: Record<string, string> = { rv_info: " (from Equipment)", tank: "", water: "" };

/** Filling the freshwater tank: plan, progress, controls, and a suggestion when it looks like somebody filled it. */
export function FillPanel({ w }: { w: WaterNow }) {
  const me = useMe().data;
  const can = !!me && atLeast(me.role, "member");
  const act = useFillAction();
  const f = fmt(w.display), x = w.fill, hint = w.suggested_fill;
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
      {x ? <Running w={w} x={x} can={can} act={act} /> : <StartForm w={w} act={act} />}
      {act.isError && <p className="error small">{errorMessage(act.error)}</p>}
    </div>
  );
}

type Act = ReturnType<typeof useFillAction>;

/** Presets, another level, or a number of gallons; and the level the tank starts from. */
function PlanFields({ w, plan, set, sensor }: { w: WaterNow; plan: Plan; set: (p: Plan) => void; sensor: number | null }) {
  const own = plan.mode === "pct" && !PRESETS.includes(Number(plan.pct));
  return (
    <>
      <div className="field"><span id="w-goal">Fill up to</span>
        <div className="seg w-goal" role="group" aria-labelledby="w-goal">
          {PRESETS.map((p) => <button key={p} type="button" aria-pressed={plan.mode === "pct" && Number(plan.pct) === p} className={plan.mode === "pct" && Number(plan.pct) === p ? "primary" : ""} onClick={() => set({ ...plan, mode: "pct", pct: String(p) })}>{p}%</button>)}
          <button type="button" aria-pressed={own} className={own ? "primary" : ""} onClick={() => set({ ...plan, mode: "pct", pct: "" })}>Other %</button>
          <button type="button" aria-pressed={plan.mode === "gal"} className={plan.mode === "gal" ? "primary" : ""} onClick={() => set({ ...plan, mode: "gal" })}>Gallons</button>
        </div>
      </div>
      {own && <label className="field w-num"><span>Level in %</span><input type="number" inputMode="numeric" min={1} max={100} value={plan.pct} onChange={(e) => set({ ...plan, pct: e.target.value })} /></label>}
      {plan.mode === "gal" && <label className="field w-num"><span>Gallons to add</span><input type="number" inputMode="decimal" min={0.5} max={1000} step="any" value={plan.gallons} onChange={(e) => set({ ...plan, gallons: e.target.value })} /></label>}
      <label className="field w-num"><span>Level at the start, in %</span>
        <input type="number" inputMode="numeric" min={0} max={100} value={plan.start} placeholder={sensor === null ? "unknown" : `sensor: ${Math.round(sensor)}`} onChange={(e) => set({ ...plan, start: e.target.value })} /></label>
      {w.tank.capacity_gal === null && plan.mode === "pct" && <p className="notice small">The tank's capacity is not known. Enter it under Equipment, or fill by gallons.</p>}
    </>
  );
}

function Needed({ w, plan, sensor }: { w: WaterNow; plan: Plan; sensor: number | null }) {
  const n = neededGallons(plan, sensor, w.tank.capacity_gal), f = fmt(w.display);
  const guessed = plan.mode === "pct" && plan.start === "" && sensor !== null && sensor < 100;
  return (
    <p className="small w-needed">
      <strong>{n === null ? "—" : `${plan.mode === "gal" ? "" : "≈ "}${f.vol(n)}`}</strong> <span className="muted">to add{w.tank.capacity_gal && plan.mode === "pct" ? ` (tank: ${f.total(w.tank.capacity_gal)}${FROM[w.tank.capacity_from ?? ""] ?? ""})` : ""}.
        {n === null && " Enter the level at the start, or fill by gallons."}
        {guessed && ` The sensor reports in steps, so ${Math.round(sensor)}% can also mean up to about ${Math.min(100, Math.round(sensor) + 33)}%: it may need less. Enter the level if you know it better.`}</span>
    </p>
  );
}

function StartForm({ w, act }: { w: WaterNow; act: Act }) {
  const [plan, setPlan] = useState<Plan>({ mode: "pct", pct: String(w.tank.target_pct), gallons: "", start: "" });
  const body = planBody(plan);
  return (
    <form className="w-fill-start" onSubmit={(e) => { e.preventDefault(); if (body) act.mutate({ path: "fill/start", body }); }}>
      <header className="cc-card-head"><h3>FILL THE FRESHWATER TANK</h3><span className="muted small">{w.tank.pct === null ? "Tank level unknown" : `Sensor: ${Math.round(w.tank.pct)}%`}</span></header>
      <div className="w-plan"><PlanFields w={w} plan={plan} set={setPlan} sensor={w.tank.pct} /></div>
      <Needed w={w} plan={plan} sensor={w.tank.pct} />
      <div className="row"><button className="primary" disabled={act.isPending || !w.tracking_since || !body}>Start freshwater fill</button>
        <span className="muted small grow">Press it, then open the water. RVCC only counts and warns: it cannot open or close the water, so stay near the tank.</span></div>
    </form>
  );
}

function Running({ w, x, can, act }: { w: WaterNow; x: ActiveFill; can: boolean; act: Act }) {
  const [editing, setEditing] = useState(false);
  const now = useNow(1000);
  const f = fmt(w.display), p = PHASE[x.phase], goal = fillGoal(x, f);
  const danger = x.phase === "over" || x.phase === "no_contact";
  return (
    <>
      <header className="cc-card-head"><h3>FILLING THE FRESHWATER TANK</h3><span className={`badge ${danger ? "w-bad" : x.phase === "running" ? "w-ok" : ""}`}>{x.paused_at ? "Paused" : p.label}</span></header>
      {(danger || x.phase === "stopped" || x.phase === "reached") && <p className={danger ? "w-watch bad" : "w-watch"} role="alert"><strong>{p.label}.</strong> {p.text}</p>}
      {x.may_be_full && !x.target_reached && <p className="w-watch" role="alert"><strong>The tank may be almost full.</strong> Watch it and be ready to close the water.</p>}
      {x.mismatch && <p className="notice small">{x.mismatch === "sensor_behind" ? "The meter counted more water than the tank sensor shows. Check the tank: the sensor may be stuck, or water is going somewhere else." : "The tank is fuller than the counted water explains. The level at the start was probably higher."}</p>}
      <FillBar x={x} />
      <div className="cc-stats w-fill-main">
        <div><span className="muted small">Added</span><strong>{x.estimated && "≈ "}{f.vol(x.gallons)}</strong><span className="muted small">{x.planned_gal === null ? "" : `of ${x.target_gallons ? "" : "≈ "}${f.vol(x.planned_gal)}`}</span></div>
        <div><span className="muted small">Still to add</span><strong>{fillLeft(x, f)}</strong><span className="muted small">to {goal}</span></div>
        <div><span className="muted small">Time left</span><strong>{x.eta_seconds === null ? "—" : `≈ ${lasted(Math.max(60, Math.round(x.eta_seconds / 60) * 60))}`}</strong>
          <span className="muted small">{x.done_at ? `Done about ${clockTime(x.done_at, w.timezone)}` : x.target_reached ? "Target reached" : x.remaining_gal === null ? "Needs level and capacity" : "Water is not running"}</span></div>
        <div><span className="muted small">Flow now</span><strong>{f.flow(x.flow_gpm)}</strong><span className="muted small">Average {f.flow(x.flow_avg_gpm ?? x.avg_gpm)}</span></div>
        <div><span className="muted small">Tank sensor</span><strong>{x.tank_pct === null ? "—" : `${Math.round(x.tank_pct)}%`}</strong><span className="muted small">{x.start_pct === null ? "Start unknown" : `Started at ${Math.round(x.start_pct)}%${x.start_from === "person" ? " (entered)" : ""}`}</span></div>
        <div><span className="muted small">Running for</span><strong>{lasted((now - Date.parse(x.started_at)) / 1000)}</strong><span className="muted small">since {clockTime(x.started_at, w.timezone)}</span></div>
      </div>
      <p className="muted small"><strong>{CONFIDENCE[x.confidence].label}.</strong> {x.target_gallons ? "Gallons are measured. The tank's level is not needed for this target." : x.confidence === "high" ? "The tank sensor stepped up during this fill, so the level is known well." : x.confidence === "medium" ? "Based on the level you entered." : "Based on a sensor that reports in steps of about a third. The tank can be fuller than shown."}
        {x.paused_at && " Paused: progress messages wait. The water is still counted, and you are still warned at the target."}</p>
      {can && <div className="row w-fill-keys">
        <button type="button" className="primary" disabled={act.isPending} onClick={() => act.mutate({ path: "fill/stop" })}>Finish fill</button>
        <button type="button" aria-expanded={editing} onClick={() => setEditing(!editing)}>Change target or level</button>
        <button type="button" disabled={act.isPending} onClick={() => act.mutate({ path: x.paused_at ? "fill/resume" : "fill/pause" })}>{x.paused_at ? "Resume monitoring" : "Pause monitoring"}</button>
        <button type="button" disabled={act.isPending} onClick={() => act.mutate({ path: "fill/cancel" })}>Cancel, this is no fill</button>
      </div>}
      {editing && can && <EditPlan w={w} x={x} done={() => setEditing(false)} />}
      <p className="small"><strong>Stay near the tank.</strong> RVCC cannot close the water or see an overflow, and the level is an estimate.</p>
      <p className="muted small">These buttons change what RVCC counts and says, never the water itself. All measured water stays in the totals. Water used in the RV meanwhile is counted as part of the fill.</p>
    </>
  );
}

function EditPlan({ w, x, done }: { w: WaterNow; x: ActiveFill; done: () => void }) {
  const [plan, setPlan] = useState<Plan>({ mode: x.target_gallons ? "gal" : "pct", pct: String(x.target_pct ?? 100), gallons: x.target_gallons ? String(x.target_gallons) : "", start: x.start_from === "person" && x.start_pct !== null ? String(x.start_pct) : "" });
  const save = usePlanFill();
  const body = planBody(plan), sensor = x.start_from === "sensor" ? x.start_pct : null;
  return (
    <form className="w-edit" onSubmit={(e) => { e.preventDefault(); if (body) save.mutate({ ...body, ...(plan.start === "" && x.start_from === "person" ? { start_pct: null } : {}) }, { onSuccess: done }); }}>
      <div className="w-plan"><PlanFields w={w} plan={plan} set={setPlan} sensor={sensor} /></div>
      <div className="row"><button className="primary" disabled={!body || save.isPending}>Save</button><button type="button" onClick={done}>Back</button>{save.isError && <span className="error small">{errorMessage(save.error)}</span>}</div>
    </form>
  );
}

/** The tank's level with its uncertainty, or for a target in gallons how much of them is in. */
function FillBar({ x }: { x: ActiveFill }) {
  const byGallons = x.target_gallons !== null || x.low_pct === null || x.high_pct === null;
  if (byGallons && x.progress_pct === null) return null;
  const [lo, hi, goal] = byGallons ? [x.progress_pct!, x.progress_pct!, 100] : [x.low_pct!, x.high_pct!, x.target_pct ?? 100];
  const text = byGallons ? `${Math.round(x.progress_pct!)}% added` : fillLevel(x);
  return (
    <div className="w-level" role="img" aria-label={byGallons ? text : `Estimated level: ${text}`}>
      <div className="w-level-bar" style={{ "--lo": `${lo}%`, "--hi": `${hi}%`, "--goal": `${goal}%` } as CSSProperties}><i className="lo" /><i className="hi" /><i className="goal" /></div>
      <span className="small">{text}</span>
    </div>
  );
}

/** Earlier fills. Nothing until there is one. */
export function FillHistory({ w, canEdit }: { w: WaterNow; canEdit: boolean }) {
  const list = useFills().data?.fills.filter((x) => x.status === "done");
  const act = useFillAction();
  const [ask, setAsk] = useState<string | null>(null);
  const f = fmt(w.display);
  if (!list?.length) return null;
  return (
    <>
      <h2 className="pt-h2">Freshwater fills</h2>
      <div className="tile"><table className="pt-table small">
        <thead><tr><th>Started</th><th>Added</th><th>Level</th><th className="w-wide">Water ran</th><th className="w-wide">Average</th>{canEdit && <th><span className="sr-only">Correct</span></th>}</tr></thead>
        <tbody>{list.map((x) => (
          <tr key={x.id}><td>{when(x.started_at, w.timezone)}</td><td>{x.estimated && "≈ "}{f.vol(x.gallons)}</td>
            <td>{x.start_pct === null ? "?" : Math.round(x.start_pct)} → {x.est_end_pct !== null ? `≈ ${Math.round(x.est_end_pct)}` : x.end_pct === null ? "?" : Math.round(x.end_pct)}%</td>
            <td className="w-wide">{lasted(x.flow_seconds)}</td><td className="w-wide">{f.flow(x.avg_gpm)}</td>
            {canEdit && <td>{ask === x.id ? <button type="button" className="w-cat" disabled={act.isPending} onClick={() => act.mutate({ path: `fills/${x.id}/release` }, { onSuccess: () => setAsk(null) })}>Yes, ordinary use</button> : <button type="button" className="w-cat" onClick={() => setAsk(x.id)}>Not a fill</button>}</td>}</tr>
        ))}</tbody>
      </table>{act.isError && <p className="error small">{errorMessage(act.error)}</p>}</div>
    </>
  );
}
