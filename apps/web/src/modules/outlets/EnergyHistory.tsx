import { useEffect, useState } from "react";
import { kwh } from "./data";
import type { EnergyHistory, EnergyPeriod } from "./types";

const H = 160;
const PAD = { l: 44, r: 12, t: 10, b: 22 };

function useWidth(): [(el: HTMLDivElement | null) => void, number] {
  const [el, setEl] = useState<HTMLDivElement | null>(null);
  const [w, setW] = useState(600);
  useEffect(() => {
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(([e]) => setW(Math.max(200, Math.round(e.contentRect.width))));
    ro.observe(el);
    return () => ro.disconnect();
  }, [el]);
  return [setEl, w];
}

/** kWh per day as bars, with a hover tooltip. Days without data are simply absent. */
export function EnergyBars({ days, label }: { days: { date: string; kwh: number }[]; label: string }) {
  const [hover, setHover] = useState<number | null>(null);
  const [box, W] = useWidth();
  if (days.length === 0) return <p className="muted small">No daily energy recorded yet.</p>;
  const top = Math.max(0.1, ...days.map((d) => d.kwh)) * 1.15;
  const bw = (W - PAD.l - PAD.r) / days.length;
  const y = (v: number) => PAD.t + (1 - v / top) * (H - PAD.t - PAD.b);
  const h = hover == null ? null : days[hover];
  return (
    <figure className="pt-chart">
      <figcaption className="small"><strong>{label}</strong></figcaption>
      <div className="pt-chart-wrap" ref={box}>
        <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label} onPointerLeave={() => setHover(null)}>
          {[0, 0.5, 1].map((f) => (
            <g key={f}>
              <line x1={PAD.l} x2={W - PAD.r} y1={y(top * f)} y2={y(top * f)} className="pt-grid" />
              <text x={PAD.l - 6} y={y(top * f) + 4} textAnchor="end" className="pt-axis">{(top * f).toFixed(top < 1 ? 2 : 1)}</text>
            </g>
          ))}
          {days.map((d, i) => {
            const width = Math.max(1, bw - Math.min(4, bw * 0.2));
            return (
              <g key={d.date} onPointerEnter={() => setHover(i)}>
                <rect x={PAD.l + i * bw} y={PAD.t} width={bw} height={H - PAD.t - PAD.b} fill="transparent" />
                <rect x={PAD.l + i * bw + Math.min(2, bw * 0.1)} y={y(d.kwh)} width={width} height={Math.max(0, H - PAD.b - y(d.kwh))}
                  rx={Math.min(3, width / 2)} className="pt-bar-day" />
              </g>
            );
          })}
          <text x={PAD.l} y={H - 5} className="pt-axis">{days[0].date.slice(5)}</text>
          <text x={W - PAD.r} y={H - 5} textAnchor="end" className="pt-axis">{days[days.length - 1].date.slice(5)}</text>
        </svg>
        {h && (
          <div className="pt-tip small" style={{ left: `${((PAD.l + (hover! + 0.5) * bw) / W) * 100}%` }}>
            <div className="muted">{h.date}</div>
            <div><strong>{kwh(h.kwh)}</strong></div>
          </div>
        )}
      </div>
    </figure>
  );
}

function periodLabel(p: EnergyPeriod, kind: "week" | "month"): string {
  const s = new Date(`${p.start}T12:00:00`);
  if (kind === "month") return s.toLocaleDateString([], { month: "long", year: "numeric" });
  return `Week of ${s.toLocaleDateString([], { month: "short", day: "numeric" })}`;
}

function Periods({ list, kind }: { list: EnergyPeriod[]; kind: "week" | "month" }) {
  // Only once there is a full week or month of history; partial periods are marked.
  const shown = list.filter((p) => p.complete).slice(-4).reverse();
  if (shown.length === 0) {
    return <p className="muted small">{kind === "week" ? "Weekly totals appear after a full week of history." : "Monthly totals appear after a full month of history."}</p>;
  }
  return (
    <ul className="ol-periods small">
      {shown.map((p) => (
        <li key={p.start}><span className="grow">{periodLabel(p, kind)}{p.current ? " (so far)" : ""}</span><strong>{kwh(p.kwh)}</strong></li>
      ))}
    </ul>
  );
}

export function EnergyHistoryView({ h }: { h: EnergyHistory }) {
  const last30 = h.daily.slice(-30);
  return (
    <div className="ol-hist">
      {h.source === "none" ? <p className="muted small">{h.note ?? "No energy history."}</p> : (
        <>
          <EnergyBars days={last30} label={`Daily energy, last ${last30.length} day${last30.length === 1 ? "" : "s"} (kWh)`} />
          <div className="ol-period-cols">
            <div><span className="muted small">Weekly</span><Periods list={h.weekly} kind="week" /></div>
            <div><span className="muted small">Monthly</span><Periods list={h.monthly} kind="month" /></div>
          </div>
          <p className="muted small">
            {h.source === "statistics" ? "From Home Assistant's long-term statistics." : h.note}
            {" "}Counter resets are not counted as negative use.
          </p>
        </>
      )}
    </div>
  );
}
