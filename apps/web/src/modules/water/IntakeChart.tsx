import { useEffect, useState } from "react";
import { fmt, niceMax, tick, title } from "./data";
import type { Fmt } from "./data";
import type { Unit, WaterPoint } from "./types";

export function useWidth(): [(el: HTMLDivElement | null) => void, number] {
  const [el, setEl] = useState<HTMLDivElement | null>(null);
  const [w, setW] = useState(640);
  useEffect(() => {
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(([e]) => setW(Math.max(200, Math.round(e.contentRect.width))));
    ro.observe(el);
    return () => ro.disconnect();
  }, [el]);
  return [setEl, w];
}

const PAD = { l: 44, r: 8, t: 10, b: 24 };

/**
 * Bars of gallons (or peak flow) per hour, day, week or month. Water recovered after an outage is hatched
 * on top, water the counter has not confirmed yet is pale; a period in which the meter was not read is marked, so that it does not look like zero use.
 */
export function IntakeChart({ points, unit, tz, label, f = fmt(), value = "gallons", height = 220 }: {
  points: WaterPoint[]; unit: Unit; tz: string; label: string; f?: Fmt; value?: "gallons" | "peak_gpm"; height?: number;
}) {
  const [box, W] = useWidth();
  const [hover, setHover] = useState<number | null>(null);
  const H = height;
  const id = `w-${value}`;
  const flow = value === "peak_gpm";
  const main = (p: WaterPoint) => (p[value] ?? 0) * f.k;
  const late = (p: WaterPoint) => (flow ? 0 : p.late_gallons * f.k);
  const est = (p: WaterPoint) => (flow ? 0 : p.estimated_gallons * f.k);
  const max = niceMax(Math.max(0, ...points.map((p) => main(p) + late(p) + est(p))));
  const bw = (W - PAD.l - PAD.r) / Math.max(1, points.length);
  const y = (v: number) => PAD.t + (1 - v / max) * (H - PAD.t - PAD.b);
  const base = H - PAD.b;
  const every = Math.ceil(points.length / Math.max(2, Math.floor((W - PAD.l) / 64)));
  const h = hover == null ? null : points[hover];
  const num = (v: number) => (max < 4 ? v.toFixed(1) : String(Math.round(v)));
  const missing = (p: WaterPoint) => p.gallons === null && !p.estimated_gallons && !p.before_tracking;
  return (
    <figure className="pt-chart">
      <figcaption className="row small">
        <strong className="grow">{label}</strong>
        {points.some((p) => late(p) > 0) && <span className="pt-legend"><i className="w-key-late" />Recovered after an outage</span>}
        {points.some((p) => est(p) >= 0.005) && <span className="pt-legend"><i className="w-key-est" />Estimated</span>}
        {points.some(missing) && <span className="pt-legend"><i className="w-key-missing" />Not monitored</span>}
      </figcaption>
      <div className="pt-chart-wrap" ref={box}>
        <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label} style={{ height: H }} onPointerLeave={() => setHover(null)}>
          <defs>
            <pattern id={id} width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="6" className="pt-hatch" strokeWidth="3" /></pattern>
          </defs>
          {[0, max / 2, max].map((v) => (
            <g key={v}><line x1={PAD.l} x2={W - PAD.r} y1={y(v)} y2={y(v)} className="pt-grid" /><text x={PAD.l - 6} y={y(v) + 4} textAnchor="end" className="pt-axis">{num(v)}</text></g>
          ))}
          {points.map((p, i) => {
            const width = Math.min(48, Math.max(1.5, bw - Math.max(1, Math.min(6, bw * 0.25))));
            const x = PAD.l + (i + 0.5) * bw - width / 2;
            const a = main(p), b = late(p), c = est(p), top = y(a), r = Math.min(4, width / 2, base - top);
            return (
              <g key={p.at} onPointerEnter={() => setHover(i)} onPointerDown={() => setHover(i)} className={hover === i ? "w-hover" : ""}>
                <rect x={PAD.l + i * bw} y={PAD.t} width={bw} height={base - PAD.t} fill="transparent" />
                {missing(p) && <line x1={x} x2={x + width} y1={base - 1} y2={base - 1} className="w-missing" />}
                {a > 0 && (b > 0 ? <rect x={x} y={top} width={width} height={base - top} className="pt-bar-day" />
                  : <path className="pt-bar-day" d={`M${x},${base} V${top + r} Q${x},${top} ${x + r},${top} H${x + width - r} Q${x + width},${top} ${x + width},${top + r} V${base} Z`} />)}
                {b > 0 && <rect x={x} y={y(a + b)} width={width} height={Math.max(1, top - y(a + b) - (a > 0 ? 2 : 0))} rx={Math.min(3, width / 2)} fill={`url(#${id})`} className="pt-bar-refill" />}
                {c > 0 && <rect x={x} y={y(a + b + c)} width={width} height={Math.max(1, y(a + b) - y(a + b + c) - (a + b > 0 ? 2 : 0))} rx={Math.min(3, width / 2)} className="w-bar-est" />}
                {i % every === 0 && <text x={PAD.l + (i + 0.5) * bw} y={H - 6} textAnchor="middle" className="pt-axis">{tick(p, unit, tz)}</text>}
              </g>
            );
          })}
        </svg>
        {h && (
          <div className="pt-tip small" style={{ left: `${Math.min(84, Math.max(16, ((PAD.l + (hover! + 0.5) * bw) / W) * 100))}%` }}>
            <div className="muted">{title(h, unit, tz)}</div>
            {missing(h) || (h.gallons === null && !h.estimated_gallons) ? <div>{h.before_tracking ? "Before tracking began" : "Not monitored"}</div> : flow ? <div><strong>{f.flow(h.peak_gpm ?? 0)}</strong> peak</div> : (
              <>
                <div><strong>{f.vol((h.gallons ?? 0) + h.late_gallons + h.estimated_gallons)}</strong>{(unit === "week" || unit === "month") && h.per_day != null && ` · ${f.vol(h.per_day)} a day`}</div>
                {h.late_gallons > 0 && <div>{f.vol(h.late_gallons)} of it recovered after an outage</div>}
                {h.estimated_gallons >= 0.005 && <div>{f.vol(h.estimated_gallons)} of it estimated</div>}
              </>
            )}
          </div>
        )}
      </div>
    </figure>
  );
}

/** The same numbers as a table, for screen readers and for reading exact values. */
export function IntakeTable({ points, unit, tz, f = fmt() }: { points: WaterPoint[]; unit: Unit; tz: string; f?: Fmt }) {
  return (
    <div className="w-table"><table className="pt-table small">
      <thead><tr><th>{unit[0].toUpperCase() + unit.slice(1)}</th><th>{f.volName}</th><th>Recovered</th><th>Estimated</th><th>Peak {f.flowUnit}</th></tr></thead>
      <tbody>{[...points].reverse().filter((p) => !p.before_tracking).map((p) => (
        <tr key={p.at}><td>{title(p, unit, tz)}</td><td>{p.gallons === null && !p.estimated_gallons ? "Not monitored" : f.vol((p.gallons ?? 0) + p.late_gallons + p.estimated_gallons, false)}</td><td>{p.late_gallons ? f.vol(p.late_gallons, false) : ""}</td><td>{p.estimated_gallons >= 0.005 ? f.vol(p.estimated_gallons, false) : ""}</td><td>{p.peak_gpm == null ? "" : f.flow(p.peak_gpm, false)}</td></tr>
      ))}</tbody>
    </table></div>
  );
}
