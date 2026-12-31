import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { errorMessage } from "../../core/api";
import { PageHeader } from "../../core/PageHeader";
import { useControlCenterLiveSync } from "../control_center/data";
import { LineChart } from "../propane/Charts";
import { Facts, useAwningClock } from "./Views";
import { amps, DIRECTION, loadText, secs, trendText, useAwnings, useLoads, when } from "./data";
import type { Direction, LoadRun, Loads, LoadSummary } from "./types";

const DIRECTIONS: Direction[] = ["extend", "retract"];
const NEVER = 1e9; // voltage comes when it comes, so its line has no gaps
const of = (n: number, all: number) => (all === 0 ? "None yet" : `${n} of ${all}`);

function Chart({ r, before, tz, now }: { r: LoadRun; before: LoadRun | undefined; tz: string; now: number }) {
  const line = (x: LoadRun) => x.amps.filter((p): p is [number, number] => p[1] !== null);
  const series = [{ key: "a", name: "This run", color: "var(--series-1)", points: line(r) },
    ...(before ? [{ key: "b", name: `The one before, ${when(before.at, tz, now)}`, color: "var(--series-2)", points: line(before) }] : [])];
  const end = Math.max(r.seconds, before?.seconds ?? 0, 1), top = Math.max(10, ...series.flatMap((s) => s.points.map((p) => p[1])));
  const during = r.volts.filter(([t]) => t !== null);  // the reading from before the start can belong to the run before
  const volts = (during.length ? during : r.volts).map(([t, v]): [number, number] => [t ?? 0, v]);
  const low = Math.floor(Math.min(12, ...volts.map((p) => p[1]))), high = Math.ceil(Math.max(15, ...volts.map((p) => p[1])));
  const time = { start: 0, end, gapMs: NEVER, axis: (x: number) => `${Math.round(x)} s`, tip: (x: number) => `${x.toFixed(1)} s after the start`, dots: true };
  return (
    <>
      <LineChart {...time} gapMs={6} label="Motor load (amps)" series={series} yMin={0} yMax={Math.ceil(top / 5) * 5} format={(v) => `${v.toFixed(v % 1 ? 1 : 0)} A`} />
      {volts.length > 0 && <LineChart {...time} label="RV voltage" height={130} series={[{ key: "v", name: "Voltage", color: "var(--series-1)", points: volts }]} yMin={low} yMax={high} format={(v) => `${v.toFixed(v % 1 ? 2 : 0)} V`} />}
      <p className="muted small">Each dot is a report. The line between them is only a guess, and a short peak can be missed.</p>
      <details>
        <summary>Show the readings</summary>
        <table className="aw-table">
          <thead><tr><th>After the start</th><th>Load</th></tr></thead>
          <tbody>{r.amps.map(([t, v]) => <tr key={t}><td>{t.toFixed(2)} s</td><td>{v === null ? "Not reported" : `${v.toFixed(2)} A`}</td></tr>)}</tbody>
        </table>
      </details>
    </>
  );
}

function Selected({ r, all, tz, now }: { r: LoadRun; all: LoadRun[]; tz: string; now: number }) {
  const before = all.slice(all.indexOf(r) + 1).find((x) => x.direction === r.direction);
  return (
    <section className="tile">
      <header className="cc-card-head"><h3>{DIRECTION[r.direction].toUpperCase()}</h3><span className="muted small">{when(r.at, tz, now)}</span></header>
      <Chart r={r} before={before} tz={tz} now={now} />
      <Facts rows={[
        ["Running time", secs(r.seconds, 1)], ["Usual load", amps(r.usual)], ["Highest report", amps(r.peak)],
        ["Last report before the stop", r.end === null ? "—" : `${amps(r.end)}, ${secs(r.end_before_s, 2)} before`],
        ["Voltage", r.volts_range === null ? "—" : r.volts_range[0] === r.volts_range[1] ? `${r.volts_range[0].toFixed(2)} V` : `${r.volts_range[0].toFixed(2)} to ${r.volts_range[1].toFixed(2)} V`],
        ["Longest time between two reports", r.gap_s === null ? "—" : secs(r.gap_s, 1)],
      ]} />
      <p className="small">{loadText(r)}.</p>
    </section>
  );
}

function Compared({ s }: { s: LoadSummary }) {
  return (
    <Facts rows={[
      ["Usual load lately", trendText(s)],
      ["Rose at the end", of(s.others_rise, s.others)],
      ["Rose where the switch was let go in between", of(s.interrupted_rise, s.interrupted)],
    ]} />
  );
}

function Content({ data, tz, now }: { data: Loads; tz: string; now: number }) {
  const [id, setId] = useState<string | null>(null);
  const items = data.items, r = items.find((x) => x.id === id) ?? items[0];
  if (!r) return <section className="tile"><p className="muted">No run yet. The motor load needs revision rvcc11 or later of the OneControl test copy on Argus. After that, every movement appears here by itself.</p></section>;
  return (
    <>
      <Selected key={r.id} r={r} all={items} tz={tz} now={now} />
      <div className="aw-cal">{DIRECTIONS.map((d) => (
        <section key={d} className="tile"><header className="cc-card-head"><h3>{DIRECTION[d].toUpperCase()}, ALL RUNS</h3></header><Compared s={data.summary[d]} /></section>
      ))}</div>
      <section className="tile">
        <header className="cc-card-head"><h3>RUNS</h3></header>
        <div className="aw-scroll">
          <table className="aw-table">
            <thead><tr><th>Run</th><th>Time</th><th>Usual</th><th>At the end</th><th>What it shows</th></tr></thead>
            <tbody>{items.map((x) => (
              <tr key={x.id} aria-selected={x.id === r.id}>
                <td><button type="button" className="link" aria-pressed={x.id === r.id} onClick={() => setId(x.id)}>{DIRECTION[x.direction]}</button><div className="muted small">{when(x.at, tz, now)}</div></td>
                <td className="nowrap">{secs(x.seconds, 1)}</td><td className="nowrap">{amps(x.usual)}</td><td className="nowrap">{amps(x.end)}</td><td className="small">{loadText(x)}</td>
              </tr>
            ))}</tbody>
          </table>
        </div>
      </section>
    </>
  );
}

/** Motor load of one awning, run by run. For looking at only: nothing here moves an awning or changes its position. */
export function LoadPage() {
  useControlCenterLiveSync();
  const [params, setParams] = useSearchParams();
  const q = useAwnings(), d = q.data, now = useAwningClock(false);
  const a = d?.awnings.find((x) => x.key === params.get("awning")) ?? d?.awnings[0];
  const load = useLoads(a?.key ?? null);
  return (
    <section className="aw-page">
      <p><Link to="/awnings">← Awnings</Link></p>
      <PageHeader title="Motor load">
        <div className="seg">{d?.awnings.map((x) => (
          <button key={x.key} type="button" className={x.key === a?.key ? "primary" : ""} aria-pressed={x.key === a?.key} onClick={() => setParams({ awning: x.key }, { replace: true })}>{x.name}</button>
        ))}</div>
      </PageHeader>
      {!d || !a || !load.data ? <p className="muted">{q.isError || load.isError ? errorMessage(q.error ?? load.error) : d && !a ? "No awning is set up yet." : "Loading…"}</p> : (
        <>
          <Content key={a.key} data={load.data} tz={d.timezone} now={now} />
          <p className="muted small">
            The figures come from the controller's own reports. They are very likely amps, but nobody has checked them with a meter.
            A load that rises at the end does not prove that the awning is in: an obstacle or wind can do the same. Only a look can tell, so nothing here changes the position.
          </p>
        </>
      )}
    </section>
  );
}
