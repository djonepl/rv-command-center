import { useId } from "react";
import type { TankType } from "./types";

// Inner body in viewBox units: the liquid is drawn between these two lines.
const TOP = 18;
const BOTTOM = 128;
const X0 = 10;
const W = 80;
const WAVE = 40; // one wavelength; the surface group slides by exactly this much and repeats

function wavePath(y: number): string {
  // Two tank-widths of gentle waves, closed down to below the tank bottom.
  let d = `M ${X0 - W} ${y}`;
  for (let x = X0 - W; x < X0 + W; x += WAVE) {
    d += ` q ${WAVE / 4} -2.2 ${WAVE / 2} 0 t ${WAVE / 2} 0`;
  }
  return `${d} V ${BOTTOM + 6} H ${X0 - W} Z`;
}

/**
 * A holding tank: rounded poly tank with a fill cap, level marks at empty, 1/3, 2/3 and full,
 * and liquid filled to the reported (stepped) level. The surface moves slowly using a CSS
 * transform only, and stops for people who prefer reduced motion. No reading = empty tank with a
 * dashed outline and a question mark, never a 0 % fill.
 */
export function TankGauge({ percent, type, severity, size = 1, label }: {
  percent: number | null | undefined; type: TankType | undefined; severity?: "warning" | "critical" | null; size?: number; label?: string;
}) {
  const id = useId().replace(/:/g, "");
  const known = percent !== null && percent !== undefined && Number.isFinite(percent);
  const p = known ? Math.max(0, Math.min(100, percent)) : 0;
  const y = BOTTOM - ((BOTTOM - TOP) * p) / 100;
  const marks = [0, 1 / 3, 2 / 3, 1].map((f) => BOTTOM - (BOTTOM - TOP) * f);
  return (
    <svg className={`tk tk-${type ?? "fresh"} ${known ? "" : "tk-unknown"} ${severity ? `tk-${severity}` : ""}`}
      width={92 * size} height={140 * size} viewBox="0 0 100 140" role="img"
      aria-label={label ?? (known ? `${Math.round(p)} percent` : "No reading")}>
      <defs>
        <clipPath id={`${id}-clip`}><rect x={X0} y={TOP - 4} width={W} height={BOTTOM - TOP + 8} rx="14" /></clipPath>
        <linearGradient id={`${id}-liquid`} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" className="tk-liquid-top" />
          <stop offset="1" className="tk-liquid-bottom" />
        </linearGradient>
        <linearGradient id={`${id}-sheen`} x1="0" y1="0" x2="1" y2="0">
          <stop offset="0" stopColor="#fff" stopOpacity="0" />
          <stop offset=".18" stopColor="#fff" stopOpacity=".16" />
          <stop offset=".32" stopColor="#fff" stopOpacity="0" />
        </linearGradient>
      </defs>
      {/* fill cap */}
      <rect x="40" y="4" width="20" height="12" rx="3" className="tk-cap" />
      <rect x={X0} y={TOP - 4} width={W} height={BOTTOM - TOP + 8} rx="14" className="tk-body" />
      {known && p > 0 && (
        <g clipPath={`url(#${id}-clip)`}>
          <g className={p < 100 ? "tk-wave" : undefined}>
            <path d={wavePath(y)} fill={`url(#${id}-liquid)`} />
          </g>
        </g>
      )}
      {/* level marks: E, 1/3, 2/3, F */}
      {marks.map((my, i) => (
        <g key={i} className="tk-mark">
          <line x1={X0 + W - 14} x2={X0 + W - 3} y1={my} y2={my} />
          <line x1={X0 + 3} x2={X0 + 9} y1={my} y2={my} />
        </g>
      ))}
      <rect x={X0} y={TOP - 4} width={W} height={BOTTOM - TOP + 8} rx="14" fill={`url(#${id}-sheen)`} pointerEvents="none" />
      <rect x={X0} y={TOP - 4} width={W} height={BOTTOM - TOP + 8} rx="14" className="tk-outline" />
      {!known && <text x="50" y="80" textAnchor="middle" className="tk-q">?</text>}
    </svg>
  );
}
