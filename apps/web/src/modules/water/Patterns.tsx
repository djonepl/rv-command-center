import { useState } from "react";
import { useWidth } from "./IntakeChart";
import { categoryName, change, clockHour, fmt, lasted, niceMax, useWaterAnalytics, WEEKDAYS } from "./data";
import type { Fmt } from "./data";
import type { WaterAnalytics } from "./types";

const PERIODS = [30, 90, 365];
const UNIT = { day: ["Today", "yesterday"], week: ["This week", "last week"], month: ["This month", "last month"] } as const;
const date = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric" });
const name = (c: string) => (c === "unknown" ? "Without a session" : categoryName(c));

/** When water is used, for what, and compared with before. */
export function Patterns() {
  const [days, setDays] = useState(30);
  const [fills, setFills] = useState(false);
  const [table, setTable] = useState(false);
  const a = useWaterAnalytics(days, fills).data;
  if (!a?.tracking_since) return null;
  const f = fmt(a.display), s = a.sessions;
  const most = Math.max(1e-9, ...a.categories.map((c) => c.gallons)), all = a.categories.reduce((n, c) => n + c.gallons, 0);
  return (
    <>
      <div className="row pt-filters" role="toolbar" aria-label="Patterns">
        <h2 className="grow pt-h2">Patterns</h2>
        <label className="check"><input type="checkbox" checked={fills} onChange={(e) => setFills(e.target.checked)} /> Include tank fills</label>
        <button type="button" aria-pressed={table} onClick={() => setTable(!table)}>{table ? "Show graphs" : "Show table"}</button>
        <div className="seg">{PERIODS.map((d) => <button key={d} type="button" className={days === d ? "primary" : ""} onClick={() => setDays(d)}>{d === 365 ? "1 year" : `${d} days`}</button>)}</div>
      </div>
      <div className="tile w-pat-top"><div className="cc-stats">
        <Stat label="A usual day" value={f.vol(a.per_day.gallons)} note={a.per_day.days ? `From ${a.per_day.days} full day${a.per_day.days === 1 ? "" : "s"}${a.per_day.left_out ? `, ${a.per_day.left_out} with gaps left out` : ""}` : "After a full day"} />
        <Stat label="Per person and day" value={f.vol(a.per_person)} note={!a.people ? "Set the number of people in the settings" : `${a.people} ${a.people === 1 ? "person" : "people"}${a.people_from === "family" ? ", from the family list" : ""}`} />
        <Stat label="Highest day" value={f.vol(a.highest_day?.gallons)} note={a.highest_day && date(a.highest_day.day)} />
        <Stat label="Average session" value={f.vol(s.avg_gallons)} note={s.count ? `${lasted(s.avg_seconds)}, ${s.count} sessions` : "No sessions yet"} />
      </div></div>
      <div className="w-pat">
        <div className="tile">
          <h3>COMPARED WITH BEFORE</h3>
          <table className="pt-table small">
            <thead><tr><th>So far</th><th /><th>Same time before</th><th>In total</th></tr></thead>
            <tbody>{a.compare.map((c) => (
              <tr key={c.unit}><td>{UNIT[c.unit][0]}</td><td><strong>{f.vol(c.current)}</strong></td>
                <td>{c.before_same === null ? <span className="muted">Not recorded</span> : <>{f.vol(c.before_same)}{change(c.current, c.before_same) && <div className="muted">{change(c.current, c.before_same)}</div>}</>}</td>
                <td>{c.before === null ? "—" : <>{f.vol(c.before)}<div className="muted">{UNIT[c.unit][1]}</div></>}</td></tr>
            ))}</tbody>
          </table>
        </div>
        <div className="tile">
          <h3>WHAT IT WAS USED FOR</h3>
          {a.categories.length === 0 ? <p className="muted">Nothing recorded in this period.</p> : (
            <ul className="w-cats small">{a.categories.map((c) => (
              <li key={c.category}><span>{name(c.category)}</span><span>{f.vol(c.gallons)} <span className="muted">{Math.round((c.gallons / all) * 100)}%</span></span><b style={{ "--v": `${(c.gallons / most) * 100}%` } as React.CSSProperties} /></li>
            ))}</ul>
          )}
          <p className="muted small">Sessions count as general usage until somebody chooses what they were for.</p>
        </div>
      </div>
      <div className="w-pat">
        <div className="tile"><h3>HOUR OF THE WEEK</h3>{table ? <HeatTable a={a} f={f} /> : <Heatmap a={a} f={f} />}</div>
        <div className="tile">{table ? <><h3>ROLLING AVERAGES</h3><AverageTable a={a} f={f} /></> : <Averages a={a} f={f} />}</div>
      </div>
      <div className="row w-export small"><span className="muted">Download everything recorded:</span>
        <a href="/api/water/export/sessions.csv" download>Sessions (CSV)</a><a href="/api/water/export/days.csv" download>Days (CSV)</a></div>
    </>
  );
}

const Stat = ({ label, value, note }: { label: string; value: string; note?: string | null }) => (
  <div><span className="muted small">{label}</span><strong>{value}</strong>{note && <span className="muted small">{note}</span>}</div>
);

/** Average gallons in each hour of the week. A dashed cell was never read: it is not zero. */
function Heatmap({ a, f }: { a: WaterAnalytics; f: Fmt }) {
  const [on, setOn] = useState<[number, number] | null>(null);
  const cells = new Map(a.heatmap.map((c) => [`${c.weekday}-${c.hour}`, c]));
  const max = Math.max(0, ...a.heatmap.map((c) => c.gallons));
  const h = on && cells.get(`${on[0]}-${on[1]}`);
  return (
    <>
      <div className="w-heat" role="img" aria-label="Average water use by weekday and hour. The table has the numbers." onPointerLeave={() => setOn(null)}>
        <span />{Array.from({ length: 24 }, (_, x) => <span key={x} className="h">{x % 6 === 0 ? clockHour(x) : ""}</span>)}
        {WEEKDAYS.map((d, w) => [<span key={d} className="d">{d}</span>, ...Array.from({ length: 24 }, (_, x) => {
          const c = cells.get(`${w}-${x}`);
          return <i key={`${w}-${x}`} className={`${c ? "" : "none"} ${on?.[0] === w && on[1] === x ? "on" : ""}`} style={{ "--v": `${c && max ? Math.sqrt(c.gallons / max) * 100 : 0}%` } as React.CSSProperties}
            onPointerEnter={() => setOn([w, x])} onPointerDown={() => setOn([w, x])} />;
        })])}
      </div>
      <div className="w-heat-foot small">
        {on ? <span><strong>{WEEKDAYS[on[0]]}, {clockHour(on[1])} to {clockHour((on[1] + 1) % 24)}:</strong> {h ? <>{f.vol(h.gallons)} on average <span className="muted">({h.samples} time{h.samples === 1 ? "" : "s"})</span></> : "not monitored yet"}</span>
          : <span className="muted">{f.vol(0)}<span className="w-heat-key" />{f.vol(max)} an hour on average. Touch a field for its number.</span>}
      </div>
    </>
  );
}

function HeatTable({ a, f }: { a: WaterAnalytics; f: Fmt }) {
  const cells = new Map(a.heatmap.map((c) => [`${c.weekday}-${c.hour}`, c]));
  return (
    <div className="w-table"><table className="pt-table small">
      <thead><tr><th>{f.volName}</th>{WEEKDAYS.map((d) => <th key={d}>{d}</th>)}</tr></thead>
      <tbody>{Array.from({ length: 24 }, (_, h) => <tr key={h}><td>{clockHour(h)}</td>{WEEKDAYS.map((d, w) => <td key={d}>{f.vol(cells.get(`${w}-${h}`)?.gallons, false)}</td>)}</tr>)}</tbody>
    </table></div>
  );
}

const PAD = { l: 40, r: 10, t: 10, b: 24 };

/** The 7- and 30-day averages as they moved. Both only use days that were read all day. */
function Averages({ a, f }: { a: WaterAnalytics; f: Fmt }) {
  const [box, W] = useWidth();
  const [at, setAt] = useState<number | null>(null);
  const H = 220, d = a.daily, n = d.length;
  const max = niceMax(Math.max(0, ...d.flatMap((p) => [p.avg_7d ?? 0, p.avg_30d ?? 0])) * f.k);
  const x = (i: number) => PAD.l + (n < 2 ? 0.5 : i / (n - 1)) * (W - PAD.l - PAD.r);
  const y = (v: number) => PAD.t + (1 - v / max) * (H - PAD.t - PAD.b);
  const path = (key: "avg_7d" | "avg_30d") => d.map((p, i) => (p[key] === null ? "" : `${i && d[i - 1][key] !== null ? "L" : "M"}${x(i).toFixed(1)},${y(p[key]! * f.k).toFixed(1)}`)).join("");
  const every = Math.ceil(n / Math.max(2, Math.floor((W - PAD.l) / 70)));
  const p = at === null ? null : d[at];
  return (
    <figure className="pt-chart">
      <figcaption className="row small"><strong className="grow">Average {f.volName.toLowerCase()} per day</strong><span className="pt-legend"><i className="w-key-a" />Last 7 days</span><span className="pt-legend"><i className="w-key-b" />Last 30 days</span></figcaption>
      <div className="pt-chart-wrap" ref={box}>
        <svg className="w-lines" viewBox={`0 0 ${W} ${H}`} style={{ height: H }} role="img" aria-label="7- and 30-day averages per day" onPointerLeave={() => setAt(null)}
          onPointerMove={(e) => { const r = e.currentTarget.getBoundingClientRect(); setAt(Math.max(0, Math.min(n - 1, Math.round(((e.clientX - r.left) / r.width * W - PAD.l) / (W - PAD.l - PAD.r) * (n - 1))))); }}>
          {[0, max / 2, max].map((v) => <g key={v}><line x1={PAD.l} x2={W - PAD.r} y1={y(v)} y2={y(v)} className="pt-grid" /><text x={PAD.l - 6} y={y(v) + 4} textAnchor="end" className="pt-axis">{max < 4 ? v.toFixed(1) : Math.round(v)}</text></g>)}
          {d.map((q, i) => i % every === 0 && i < n - every / 3 && <text key={q.day} x={x(i)} y={H - 6} textAnchor={i ? "middle" : "start"} className="pt-axis">{date(q.day).split(", ")[1]}</text>)}
          <path className="b" d={path("avg_30d")} /><path className="a" d={path("avg_7d")} />
          {at !== null && <line className="cross" x1={x(at)} x2={x(at)} y1={PAD.t} y2={H - PAD.b} />}
        </svg>
        {p && <div className="pt-tip small" style={{ left: `${Math.min(82, Math.max(18, (x(at!) / W) * 100))}%` }}><div className="muted">Up to {date(p.day)}</div><div>7 days: <strong>{f.vol(p.avg_7d)}</strong></div><div>30 days: <strong>{f.vol(p.avg_30d)}</strong></div></div>}
      </div>
    </figure>
  );
}

function AverageTable({ a, f }: { a: WaterAnalytics; f: Fmt }) {
  return (
    <div className="w-table"><table className="pt-table small">
      <thead><tr><th>Day</th><th>{f.volName}</th><th>7 days</th><th>30 days</th></tr></thead>
      <tbody>{[...a.daily].reverse().map((p) => <tr key={p.day}><td>{date(p.day)}{!p.full && p.day !== a.to && <span className="muted"> (gap)</span>}</td><td>{f.vol(p.gallons, false)}</td><td>{f.vol(p.avg_7d, false)}</td><td>{f.vol(p.avg_30d, false)}</td></tr>)}</tbody>
    </table></div>
  );
}
