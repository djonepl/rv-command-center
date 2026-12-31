import { useEffect, useRef, useState, type PointerEvent } from "react";
import { pointIn, useRotation } from "../../core/rotation";

export interface Series { key: string; name: string; color: string; points: [number, number][] }

const H = 200;

/** The chart's real pixel width, so text and lines are drawn at true size (no stretching).
 * A callback ref, because the chart box only appears once there is data to draw. */
function useWidth(): [(el: HTMLDivElement | null) => void, number] {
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
const PAD = { l: 44, r: 12, t: 10, b: 24 };

function ticks(min: number, max: number, n = 4): number[] {
  const step = (max - min) / n;
  return Array.from({ length: n + 1 }, (_, i) => min + step * i);
}

function timeLabel(ms: number, spanMs: number): string {
  const d = new Date(ms);
  if (spanMs <= 6 * 3600_000) return d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  return spanMs <= 2 * 86400_000
    ? d.toLocaleTimeString([], { hour: "numeric" })
    : d.toLocaleDateString([], { month: "short", day: "numeric" });
}

/**
 * Small time-series line chart with one y axis, a recessive grid, a legend for 2+ series and a
 * crosshair tooltip. Gaps over `gapMs` break the line, so missing data is not drawn as a slope.
 */
export function LineChart({ series, start, end, yMin, yMax, format, gapMs = 3 * 3600_000, label, height = H, axis, tip, dots = false }: {
  series: Series[]; start: number; end: number; yMin: number; yMax: number; format: (v: number) => string; gapMs?: number; label: string;
  height?: number;
  /** For an axis that is not a clock: what stands below it, and what the tooltip starts with. */
  axis?: (x: number) => string; tip?: (x: number) => string;
  /** Mark every reading, where they are few and the line between them is only a guess. */
  dots?: boolean;
}) {
  const H = height;
  const ref = useRef<SVGSVGElement>(null);
  const [box, W] = useWidth();
  const [hover, setHover] = useState<number | null>(null);
  const turned = useRotation();
  const x = (t: number) => PAD.l + ((t - start) / Math.max(1, end - start)) * (W - PAD.l - PAD.r);
  const y = (v: number) => PAD.t + (1 - (v - yMin) / Math.max(1e-9, yMax - yMin)) * (H - PAD.t - PAD.b);
  const path = (pts: [number, number][]) => {
    let d = "";
    pts.forEach(([t, v], i) => {
      const jump = i === 0 || t - pts[i - 1][0] > gapMs;
      d += `${jump ? "M" : "L"}${x(t).toFixed(1)},${y(v).toFixed(1)}`;
    });
    return d;
  };
  const empty = series.every((s) => s.points.length === 0);
  const onMove = (e: PointerEvent<SVGSVGElement>) => {
    const at = pointIn(e, ref.current!, turned);
    const px = (at.x / at.width) * W;
    if (px < PAD.l || px > W - PAD.r) return setHover(null);
    setHover(start + ((px - PAD.l) / (W - PAD.l - PAD.r)) * (end - start));
  };
  const nearest = (s: Series) => {
    if (hover == null || s.points.length === 0) return null;
    let best = s.points[0];
    for (const p of s.points) if (Math.abs(p[0] - hover) < Math.abs(best[0] - hover)) best = p;
    return Math.abs(best[0] - hover) <= gapMs ? best : null;
  };
  const hits = series.map((s) => ({ s, p: nearest(s) })).filter((h) => h.p);
  const xTicks = ticks(start, end, 4);
  return (
    <figure className="pt-chart">
      <figcaption className="row small">
        <strong className="grow">{label}</strong>
        {series.length > 1 && series.map((s) => (
          <span key={s.key} className="pt-legend"><i style={{ background: s.color }} />{s.name}</span>
        ))}
      </figcaption>
      {empty ? <p className="muted small pt-chart-empty" style={{ height: H }}>No readings in this period.</p> : (
        <div className="pt-chart-wrap" ref={box}>
          <svg ref={ref} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label} style={{ height: H }}
            onPointerMove={onMove} onPointerLeave={() => setHover(null)}>
            {ticks(yMin, yMax).map((v) => (
              <g key={v}>
                <line x1={PAD.l} x2={W - PAD.r} y1={y(v)} y2={y(v)} className="pt-grid" />
                <text x={PAD.l - 6} y={y(v) + 4} textAnchor="end" className="pt-axis">{format(v)}</text>
              </g>
            ))}
            {xTicks.map((t, i) => (
              <text key={t} x={x(t)} y={H - 6} textAnchor={i === 0 ? "start" : i === xTicks.length - 1 ? "end" : "middle"} className="pt-axis">
                {axis ? axis(t) : timeLabel(t, end - start)}
              </text>
            ))}
            {series.map((s) => <path key={s.key} d={path(s.points)} fill="none" stroke={s.color} strokeWidth="2" vectorEffect="non-scaling-stroke" strokeLinejoin="round" />)}
            {dots && series.map((s) => s.points.map(([t, v]) => <circle key={`${s.key}-${t}`} cx={x(t)} cy={y(v)} r="4" fill={s.color} className="pt-dot" />))}
            {hover != null && hits.length > 0 && <line x1={x(hits[0].p![0])} x2={x(hits[0].p![0])} y1={PAD.t} y2={H - PAD.b} className="pt-cross" />}
          </svg>
          {hover != null && hits.length > 0 && (
            <div className="pt-tip small" style={{ left: `${(x(hits[0].p![0]) / W) * 100}%` }}>
              <div className="muted">{tip ? tip(hits[0].p![0]) : new Date(hits[0].p![0]).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}</div>
              {hits.map(({ s, p }) => (
                <div key={s.key}><i style={{ background: s.color }} />{s.name}: <strong>{format(p![1])}</strong></div>
              ))}
            </div>
          )}
        </div>
      )}
    </figure>
  );
}

/** Daily bars (estimated pounds used per day). Refill days are shown hatched and labelled in the tooltip. */
export function DailyBars({ days, label }: { days: { date: string; lb: number; refill: boolean }[]; label: string }) {
  const [hover, setHover] = useState<number | null>(null);
  const [box, W] = useWidth();
  if (days.length === 0) return (
    <figure className="pt-chart"><figcaption className="small"><strong>{label}</strong></figcaption><p className="muted small pt-chart-empty">No daily use yet.</p></figure>
  );
  const max = Math.max(1, ...days.map((d) => d.lb)) * 1.15;
  const bw = (W - PAD.l - PAD.r) / days.length;
  const y = (v: number) => PAD.t + (1 - v / max) * (H - PAD.t - PAD.b);
  const h = hover == null ? null : days[hover];
  return (
    <figure className="pt-chart">
      <figcaption className="small"><strong>{label}</strong></figcaption>
      <div className="pt-chart-wrap" ref={box}>
        <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label} onPointerLeave={() => setHover(null)}>
          <defs>
            <pattern id="pt-hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
              <line x1="0" y1="0" x2="0" y2="6" className="pt-hatch" strokeWidth="3" />
            </pattern>
          </defs>
          {ticks(0, max).map((v) => (
            <g key={v}>
              <line x1={PAD.l} x2={W - PAD.r} y1={y(v)} y2={y(v)} className="pt-grid" />
              <text x={PAD.l - 6} y={y(v) + 4} textAnchor="end" className="pt-axis">{v.toFixed(1)}</text>
            </g>
          ))}
          {days.map((d, i) => {
            const x0 = PAD.l + i * bw + Math.min(2, bw * 0.1);
            const width = Math.max(1, bw - Math.min(4, bw * 0.2));
            return (
              <g key={d.date} onPointerEnter={() => setHover(i)}>
                <rect x={PAD.l + i * bw} y={PAD.t} width={bw} height={H - PAD.t - PAD.b} fill="transparent" />
                <rect x={x0} y={y(d.lb)} width={width} height={Math.max(0, H - PAD.b - y(d.lb))} rx={Math.min(3, width / 2)}
                  className={d.refill ? "pt-bar-refill" : "pt-bar-day"} fill={d.refill ? "url(#pt-hatch)" : undefined} />
              </g>
            );
          })}
          <text x={PAD.l} y={H - 6} className="pt-axis">{days[0].date.slice(5)}</text>
          <text x={W - PAD.r} y={H - 6} textAnchor="end" className="pt-axis">{days[days.length - 1].date.slice(5)}</text>
        </svg>
        {h && (
          <div className="pt-tip small" style={{ left: `${((PAD.l + (hover! + 0.5) * bw) / W) * 100}%` }}>
            <div className="muted">{h.date}</div>
            <div><strong>{h.lb.toFixed(2)} lb</strong> used (est.){h.refill && " · refill day, refill excluded"}</div>
          </div>
        )}
      </div>
    </figure>
  );
}
