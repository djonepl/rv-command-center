import { useState, type CSSProperties } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { errorMessage } from "../../core/api";
import { PageHeader } from "../../core/PageHeader";
import { useControlCenterLiveSync } from "../control_center/data";
import { Facts, useAdult, useAwningClock } from "./Views";
import { basisText, consistencyText, cycleNote, DIRECTION, QUALITY, restText, scaleOf, secs, sessionsOf, figuresText, signed, speedText, travelText, useAccuracy, useApply, useAwnings, useCalibrations, useChoice, when } from "./data";
import type { Accuracy, Awning, Calibrations, Cycle, Direction } from "./types";

const place = (p: number) => ({ "--p": `${p}%` }) as CSSProperties;
const DIRECTIONS: Direction[] = ["extend", "retract"];

/** One measurement: whether it counts, its time, and where that is compared with the others. */
function Run({ c, middle, at, session, tz, now, choose }: {
  c: Cycle; middle: number | null; at: (s: number) => number; session: number; tz: string; now: number; choose: ((choice: Cycle["choice"]) => void) | null;
}) {
  const note = cycleNote(c), rest = restText(c);
  return (
    <li className={`aw-run ${c.used ? "" : "off"} ${note?.review ? "review" : ""}`}>
      <label><input type="checkbox" checked={c.used} disabled={!choose} aria-label={`Count ${secs(c.seconds, 2)} from session ${session}`} onChange={() => choose?.(c.used ? "exclude" : "use")} /></label>
      <strong>{secs(c.seconds, 2)}</strong>
      <div className="aw-track" aria-hidden="true">{middle !== null && <i style={place(at(middle))} />}<b style={place(at(c.seconds))} /></div>
      <div className="aw-run-text small">
        <span>{c.continuous ? "Continuous" : `Interrupted, ${c.parts} movements`}{rest && ` · ${rest}`}</span>
        <span className="muted">Session {session} · {when(c.at, tz, now)}{c.by && ` · ${c.by}`}</span>
        {note && <span className={note.review ? "notice" : "muted"}>{note.review && "⚠ "}{note.text}</span>}
        {choose && c.choice !== "auto" && <button type="button" className="link" onClick={() => choose("auto")}>Let RVCC decide</button>}
      </div>
    </li>
  );
}

function DirectionTile({ d, a, data, tz, now }: { d: Direction; a: Awning; data: Calibrations; tz: string; now: number }) {
  const adult = useAdult(), pick = useChoice(a.key), apply = useApply(a.key);
  const c = data.combined[d], runs = data.cycles.filter((x) => x.direction === d), numbers = new Map(sessionsOf(data.cycles).map((s) => [s.id, s.n]));
  const scale = scaleOf([...runs.map((r) => r.seconds), ...(c.seconds === null ? [] : [c.seconds])]);
  const error = pick.error ?? apply.error;
  return (
    <section className="tile">
      <header className="cc-card-head"><h3>{DIRECTION[d].toUpperCase()}</h3>{c.review > 0 && <span className="badge aw-c-warn">{c.review} to review</span>}</header>
      {runs.length === 0 ? <p className="muted">Not measured yet.</p> : (
        <>
          <div className="aw-cal-now"><strong>{secs(c.seconds, 2)}</strong><span className="muted">{basisText(c)}</span></div>
          <Facts rows={[
            ["Calibration confidence", <span className={`badge aw-c-${QUALITY[c.quality].tone}`}>{QUALITY[c.quality].label}</span>],
            ["Consistency", consistencyText(c)],
            ...(c.first_pct !== null ? [["First run after a rest", `${signed(c.first_pct)}% against the repeated ones`] as [string, string]] : []),
            ["In use now", c.in_use ? `${secs(c.in_use.seconds, 2)}. ${basisText(c.in_use)}` : "Nothing yet"],
          ]} />
          {adult && c.differs && c.seconds !== null && (
            <button type="button" className="primary" disabled={apply.isPending || pick.isPending || a.status === "moving"} onClick={() => apply.mutate({ [`${d}_seconds`]: c.seconds! })}>
              Use {secs(c.seconds, 2)} for the estimate
            </button>
          )}
          {error && <p className="error small" role="alert">{errorMessage(error)}</p>}
          <ul className="aw-runs-list">
            {runs.map((r) => (
              <Run key={r.id} c={r} middle={c.seconds} at={scale.at} session={numbers.get(r.session) ?? 0} tz={tz} now={now}
                choose={adult && !pick.isPending ? (choice) => pick.mutate({ ids: [r.id], choice }) : null} />
            ))}
          </ul>
          <div className="aw-axis small muted" aria-hidden="true"><span>{scale.from} s</span><span>{scale.to} s</span></div>
        </>
      )}
    </section>
  );
}

/** Each session's own times side by side. */
function Sessions({ a, data, tz, now }: { a: Awning; data: Calibrations; tz: string; now: number }) {
  const adult = useAdult(), pick = useChoice(a.key), list = sessionsOf(data.cycles);
  const cell = (x: Cycle[]) => x.length === 0 ? <span className="muted">—</span> : x.map((c) => (
    <div key={c.id} className={c.used ? "" : "muted"}>{secs(c.seconds, 2)}{!c.continuous && <span className="small"> ({c.parts} parts)</span>}{c.diff_pct ? <span className="muted small"> {c.diff_pct > 0 ? "+" : ""}{c.diff_pct}%</span> : null}</div>
  ));
  return (
    <section className="tile">
      <header className="cc-card-head"><h3>SESSIONS COMPARED</h3></header>
      <div className="aw-scroll">
        <table className="aw-table">
          <thead><tr><th>Session</th><th>Extension</th><th>Retraction</th>{adult && <th><span className="sr-only">Choose</span></th>}</tr></thead>
          <tbody>
            {list.map((s) => {
              const out = s.cycles.every((c) => c.choice === "exclude");
              return (
                <tr key={s.id}>
                  <td>{s.n}<div className="muted small">{when(s.at, tz, now)}</div></td>
                  {DIRECTIONS.map((d) => <td key={d}>{cell(s.cycles.filter((c) => c.direction === d))}</td>)}
                  {adult && <td><button type="button" disabled={pick.isPending} onClick={() => pick.mutate({ ids: s.cycles.map((c) => c.id), choice: out ? "auto" : "exclude" })}>{out ? "Count again" : "Leave out"}</button></td>}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      <p className="muted small">Percentages compare with the combined time. Leaving something out never deletes it.</p>
    </section>
  );
}

function Used({ data, tz, now }: { data: Calibrations; tz: string; now: number }) {
  return (
    <section className="tile">
      <header className="cc-card-head"><h3>TRAVEL TIMES USED SO FAR</h3></header>
      {data.profiles.length === 0 && <p className="muted">None yet.</p>}
      <ul className="aw-history">
        {data.profiles.map((p) => (
          <li key={p.id}>
            <span className="aw-e-main"><strong>{DIRECTION[p.direction]} {secs(p.seconds, 2)}</strong> {basisText(p)}{p.change_pct ? <span className="muted">, {signed(p.change_pct)}% against the one before</span> : null}{p.replaced && <span className="muted"> · took the place of the earlier measurements</span>}{p.active && <span className="good"> · in use</span>}{p.by && <span className="muted"> · {p.by}</span>}</span>
            <span className="muted small nowrap">{when(p.at, tz, now)}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Every movement over the whole travel, also outside a calibration, against the time in use. */
function MotorSpeed({ data, tz, now }: { data: Calibrations; tz: string; now: number }) {
  const s = data.speed, text = speedText(s);
  return (
    <section className="tile" id="speed">
      <header className="cc-card-head"><h3>MOTOR SPEED</h3>{s.change_pct !== null && <span className="badge aw-c-warn">{s.change_pct > 0 ? "Slower" : "Faster"} than calibrated</span>}</header>
      {text ? <p className="notice">{text}</p> : <p className="muted">{s.runs.length ? "The latest full runs match the calibrated times." : "No full run has been seen with these travel times yet."}</p>}
      {s.widened_pct !== null && <p className="small">Because of this, the stated error of the estimate is larger. A calibration with two alike cycles can take the place of the earlier measurements.</p>}
      {s.runs.length > 0 && (
        <div className="aw-scroll">
          <table className="aw-table">
            <thead><tr><th>Full run</th><th>Time</th><th>Against the time in use</th></tr></thead>
            <tbody>
              {s.runs.map((r) => (
                <tr key={r.at}>
                  <td>{DIRECTION[r.direction]}<div className="muted small">{when(r.at, tz, now)}</div></td>
                  <td>{secs(r.seconds, 2)}</td>
                  <td><strong>{signed(r.change_pct)}%</strong><div className="muted small">{r.confirmed ? "Both ends seen" : "Ends not confirmed"}</div></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="muted small">When nobody confirmed the ends, a longer run can also mean that the switch was held after the awning had stopped. RVCC never changes a travel time by itself.</p>
    </section>
  );
}

const motorTime = (x: Accuracy["items"][number]) =>
  `${[x.seconds.extend > 0 && `${secs(x.seconds.extend)} out`, x.seconds.retract > 0 && `${secs(x.seconds.retract)} in`].filter(Boolean).join(", ")}${x.movements > 1 ? `, ${x.movements} movements` : ""}`;

/** How good the estimate was each time somebody looked. */
function AccuracyReport({ a, tz, now }: { a: Awning; tz: string; now: number }) {
  const q = useAccuracy(a.key), r = q.data, [all, setAll] = useState(false);
  const p = (v: number | null) => (v === null ? "—" : `${v.toFixed(1)}%`);
  const note = { calibration: "Part of a calibration", at_end: "Ran to the end of its travel" };
  return (
    <section className="tile" id="accuracy">
      <header className="cc-card-head"><h3>HOW GOOD THE ESTIMATE IS</h3></header>
      {!r ? <p className="muted">{q.isError ? errorMessage(q.error) : "Loading…"}</p> : (
        <>
          <p className="muted small">Each time somebody confirms the position, RVCC compares it with its estimate. Points are percent of the full travel. Above zero, the awning was further in than estimated.</p>
          <Facts rows={[
            ["All comparisons", figuresText(r.all)],
            ...(r.all.count ? [["Within the stated error", `${r.all.within} of ${r.all.count}`] as [string, string]] : []),
            ["Only extended", figuresText(r.extend)], ["Only retracted", figuresText(r.retract)], ["Both ways", figuresText(r.both)],
            ["Speed while extending", travelText(r.travel.extend)], ["Speed while retracting", travelText(r.travel.retract)],
            ...(r.scale > 1 ? [["Stated error", `Widened ${r.scale.toFixed(1)} times, because of these comparisons`] as [string, string]] : []),
          ]} />
          {r.items.length > 0 && (
            <div className="aw-scroll">
              <table className="aw-table">
                <thead><tr><th>Seen</th><th>Position</th><th>Estimate</th><th>Off by</th></tr></thead>
                <tbody>
                  {(all ? r.items : r.items.slice(0, 8)).map((x) => (
                    <tr key={x.at} className={x.note ? "muted" : ""}>
                      <td>{when(x.at, tz, now)}<div className="muted small">{motorTime(x)}{x.by && ` · ${x.by}`}</div></td>
                      <td>{x.exact ? "" : "≈ "}{p(x.seen)}</td>
                      <td>{p(x.estimate)}{x.said !== null && Math.abs(x.said - x.estimate) >= 0.1 && <div className="muted small">said {p(x.said)}</div>}</td>
                      <td><strong>{signed(x.error)}</strong> <span className="muted small nowrap">± {x.margin.toFixed(1)} stated</span>{x.note && <div className="small">{note[x.note]}, not counted</div>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {r.items.length > 8 && <button type="button" onClick={() => setAll(!all)}>{all ? "Show fewer" : `Show all ${r.items.length}`}</button>}
          {r.not_seen > 0 && <p className="muted small">{r.not_seen} more could not be compared, because the motor status was missing in between.</p>}
          <p className="muted small">
            To check for uneven speed, extend from fully retracted in one push, stop on the way, and confirm what you see. Do the same from fully extended.
            This report never changes a position or a travel time.
          </p>
        </>
      )}
    </section>
  );
}

/** Every calibration measurement of one awning, which of them count, and what they say together. Nothing here moves an awning. */
export function CalibrationPage() {
  useControlCenterLiveSync();
  const [params, setParams] = useSearchParams();
  const q = useAwnings(), d = q.data, now = useAwningClock(false);
  const a = d?.awnings.find((x) => x.key === params.get("awning")) ?? d?.awnings[0];
  const cal = useCalibrations(a?.key ?? null), data = cal.data;
  return (
    <section className="aw-page">
      <p><Link to="/awnings">← Awnings</Link></p>
      <PageHeader title="Awning calibration">
        <div className="seg">{d?.awnings.map((x) => (
          <button key={x.key} type="button" className={x.key === a?.key ? "primary" : ""} aria-pressed={x.key === a?.key} onClick={() => setParams({ awning: x.key }, { replace: true })}>{x.name}</button>
        ))}</div>
      </PageHeader>
      {!d || !a || !data ? <p className="muted">{q.isError || cal.isError ? errorMessage(q.error ?? cal.error) : d && !a ? "No awning is set up yet." : "Loading…"}</p> : (
        <>
          <p className="muted">Tick the measurements that should count, from any session. By default RVCC uses the ones without a pause and leaves out those far from the rest.</p>
          <div className="aw-cal">{DIRECTIONS.map((x) => <DirectionTile key={`${a.key}-${x}`} d={x} a={a} data={data} tz={d.timezone} now={now} />)}</div>
          {data.cycles.length > 0 && <Sessions a={a} data={data} tz={d.timezone} now={now} />}
          <MotorSpeed data={data} tz={d.timezone} now={now} />
          <AccuracyReport key={a.key} a={a} tz={d.timezone} now={now} />
          <Used data={data} tz={d.timezone} now={now} />
          <p className="muted small">
            These times only turn the motor's running time into an estimated position. They do not show that an awning has reached its end, and they never stop a motor.
            How sure the position is, is shown on the Awnings page and is separate from the calibration.
          </p>
        </>
      )}
    </section>
  );
}
