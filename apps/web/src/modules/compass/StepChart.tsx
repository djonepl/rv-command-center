/**
 * A stepped level chart: each reading holds until the next one (no smooth lines between stepped
 * readings). A null value is a gap (no data), never 0. Values are 0-100; switches use 0/1 x 100.
 */
export function StepChart({ points, start, end, color, height = 120, label, levels = [0, 33, 66, 100], levelNames }: {
  points: [string, number | null][]; start: string; end: string; color: string; height?: number; label: string;
  levels?: number[]; levelNames?: string[];
}) {
  const W = 360;
  const H = height;
  const padL = 36;
  const padB = 18;
  const t0 = Date.parse(start);
  const t1 = Date.parse(end);
  const x = (t: number) => padL + ((t - t0) / Math.max(1, t1 - t0)) * (W - padL - 4);
  const y = (v: number) => 4 + (1 - v / 100) * (H - padB - 8);
  const segs: string[] = [];
  let cur = "";
  points.forEach(([t, v], i) => {
    const ts = Math.max(t0, Date.parse(t));
    const next = i + 1 < points.length ? Math.max(t0, Date.parse(points[i + 1][0])) : t1;
    if (v === null) { if (cur) segs.push(cur); cur = ""; return; }
    cur += `${cur ? " L" : "M"} ${x(ts).toFixed(1)} ${y(v).toFixed(1)} L ${x(next).toFixed(1)} ${y(v).toFixed(1)}`;
  });
  if (cur) segs.push(cur);
  const days = (t1 - t0) / 86400000;
  const ticks = Array.from({ length: 5 }, (_, i) => t0 + ((t1 - t0) * i) / 4);
  const fmt = (t: number) => (days > 1.5 ? new Date(t).toLocaleDateString([], { month: "short", day: "numeric" }) : new Date(t).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }));
  return (
    <svg className="step-chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={label}>
      {levels.map((l, i) => (
        <g key={l}>
          <line x1={padL} x2={W - 4} y1={y(l)} y2={y(l)} className="sc-grid" />
          <text x={padL - 4} y={y(l) + 4} textAnchor="end" className="sc-label">{levelNames?.[i] ?? `${l}%`}</text>
        </g>
      ))}
      {ticks.map((t, i) => <text key={i} x={x(t)} y={H - 4} textAnchor={i === 0 ? "start" : i === 4 ? "end" : "middle"} className="sc-label">{fmt(t)}</text>)}
      {segs.map((d, i) => <path key={i} d={d} fill="none" stroke={color} strokeWidth="2.5" vectorEffect="non-scaling-stroke" strokeLinejoin="round" />)}
      {points.length === 0 && <text x={W / 2} y={H / 2} textAnchor="middle" className="sc-label">No history yet</text>}
    </svg>
  );
}
