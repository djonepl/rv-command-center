import { useEffect, useState } from "react";
import { bytes } from "./tracking";

/** Provider colors (validated pair, see styles.css --net-starlink / --net-cellular). */
export const PROVIDER_COLOR = { starlink: "var(--net-starlink)", cellular: "var(--net-cellular)" } as const;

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

const PAD = { l: 52, r: 10, t: 10, b: 24 };

function niceMax(v: number): number {
  if (v <= 0) return 1e9;
  const p = 10 ** Math.floor(Math.log10(v));
  const n = v / p;
  return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * p;
}

const dayLabel = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString([], { month: "short", day: "numeric" });

export interface StackSeries { key: string; name: string; color: string }

/**
 * Stacked daily bars (one bar per day, one segment per series), with a 2px surface gap between
 * segments, a rounded top, and a hover tooltip. Values are bytes.
 */
export function StackedDays({ days, series, label, height = 200, tickLabel }: {
  days: { date: string; values: Record<string, number>; missing?: boolean; coverage?: number }[]; series: StackSeries[]; label: string;
  height?: number; tickLabel?: (date: string) => string;
}) {
  const fmt = tickLabel ?? dayLabel;
  const [box, W] = useWidth();
  const [hover, setHover] = useState<number | null>(null);
  const H = height;
  const totals = days.map((d) => series.reduce((a, s) => a + (d.values[s.key] ?? 0), 0));
  const max = niceMax(Math.max(0, ...totals));
  const bw = (W - PAD.l - PAD.r) / Math.max(1, days.length);
  const y = (v: number) => PAD.t + (1 - v / max) * (H - PAD.t - PAD.b);
  const h = hover == null ? null : days[hover];
  const ticks = [0, max / 2, max];
  const every = Math.ceil(days.length / Math.max(2, Math.floor((W - PAD.l) / 70)));
  return (
    <figure className="pt-chart">
      <figcaption className="row small">
        <strong className="grow">{label}</strong>
        {series.map((s) => <span key={s.key} className="pt-legend"><i style={{ background: s.color, height: 10, width: 10 }} />{s.name}</span>)}
      </figcaption>
      {totals.every((t) => t === 0) && !days.some((d) => d.missing) ? <p className="muted small pt-chart-empty" style={{ height: H }}>No usage in this period.</p> : (
        <div className="pt-chart-wrap" ref={box}>
          <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label} style={{ height: H }} onPointerLeave={() => setHover(null)}>
            <defs>
              <pattern id="net-hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
                <line x1="0" y1="0" x2="0" y2="6" className="net-hatch-line" />
              </pattern>
            </defs>
            {ticks.map((v) => (
              <g key={v}>
                <line x1={PAD.l} x2={W - PAD.r} y1={y(v)} y2={y(v)} className="pt-grid" />
                <text x={PAD.l - 6} y={y(v) + 4} textAnchor="end" className="pt-axis">{v === 0 ? "0" : bytes(v)}</text>
              </g>
            ))}
            {days.map((d, i) => {
              const width = Math.max(2, bw - Math.min(6, bw * 0.25));
              const x0 = PAD.l + i * bw + (bw - width) / 2;
              let acc = 0;
              const segs = series.filter((s) => (d.values[s.key] ?? 0) > 0);
              return (
                <g key={d.date} onPointerEnter={() => setHover(i)}>
                  <rect x={PAD.l + i * bw} y={PAD.t} width={bw} height={H - PAD.t - PAD.b} fill="transparent" />
                  {d.missing && totals[i] === 0 && (
                    <rect x={x0} y={PAD.t} width={width} height={H - PAD.t - PAD.b} className="net-missing" fill="url(#net-hatch)" />
                  )}
                  {segs.map((s, j) => {
                    const v = d.values[s.key];
                    const top = y(acc + v);
                    const bottom = y(acc);
                    acc += v;
                    const gap = j > 0 ? 2 : 0; // surface gap between stacked segments
                    const hgt = Math.max(1, bottom - top - gap);
                    const last = j === segs.length - 1;
                    const r = last ? Math.min(4, width / 2, hgt) : 0;
                    return last && r > 0
                      ? <path key={s.key} fill={s.color} d={`M${x0},${top + hgt} V${top + r} Q${x0},${top} ${x0 + r},${top} H${x0 + width - r} Q${x0 + width},${top} ${x0 + width},${top + r} V${top + hgt} Z`} />
                      : <rect key={s.key} x={x0} y={top} width={width} height={hgt} fill={s.color} />;
                  })}
                  {i % every === 0 && <text x={PAD.l + (i + 0.5) * bw} y={H - 6} textAnchor="middle" className="pt-axis">{fmt(d.date)}</text>}
                </g>
              );
            })}
          </svg>
          {h && (
            <div className="pt-tip small" style={{ left: `${((PAD.l + (hover! + 0.5) * bw) / W) * 100}%` }}>
              <div className="muted">{fmt(h.date)}</div>
              {h.missing && totals[hover!] === 0 ? <div>Not monitored</div> : <>
                {series.map((s) => <div key={s.key}><i style={{ background: s.color }} />{s.name}: <strong>{bytes(h.values[s.key] ?? 0)}</strong></div>)}
                <div>Total: <strong>{bytes(totals[hover!])}</strong></div>
                {h.coverage != null && h.coverage < 100 && <div className="muted">Monitored {h.coverage}%</div>}
              </>}
            </div>
          )}
        </div>
      )}
    </figure>
  );
}

/** Horizontal bars, one hue, value labels at the end. For "top consumers" and provider comparison. */
export function HBars({ rows, label, color = "var(--net-starlink)", onPick }: {
  rows: { key: string; name: string; value: number; color?: string; note?: string }[]; label: string; color?: string;
  onPick?: (key: string) => void;
}) {
  const max = Math.max(1, ...rows.map((r) => r.value));
  return (
    <figure className="pt-chart net-hbars" aria-label={label}>
      <figcaption className="small"><strong>{label}</strong></figcaption>
      {rows.length === 0 ? <p className="muted small">Nothing to show for this period.</p> : (
        <ul>
          {rows.map((r) => (
            <li key={r.key}>
              <button type="button" className="net-hbar-row" onClick={() => onPick?.(r.key)} disabled={!onPick}
                title={`${r.name}: ${bytes(r.value)}`}>
                <span className="net-hbar-name">{r.name}</span>
                <span className="net-hbar-track"><i style={{ width: `${(100 * r.value) / max}%`, background: r.color ?? color }} /></span>
                <span className="net-hbar-val">{bytes(r.value)}{r.note ? <span className="muted"> · {r.note}</span> : null}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </figure>
  );
}
