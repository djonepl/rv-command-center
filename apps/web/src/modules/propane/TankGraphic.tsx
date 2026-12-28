import type { Level } from "./types";

/** A vertical propane cylinder (collar, domed top and bottom, foot ring) filled to `percent`. */
export function TankGraphic({ percent, status, stale, size = 1, label }: { percent: number | null; status: Level; stale?: boolean; size?: number; label?: string }) {
  const w = 64 * size;
  const h = 132 * size;
  // Body interior in viewBox units: from y=28 (top of dome) to y=118 (bottom of dome).
  const top = 30;
  const bottom = 116;
  const p = percent == null ? 0 : Math.max(0, Math.min(100, percent));
  const fillY = bottom - ((bottom - top) * p) / 100;
  const id = `tank-clip-${Math.random().toString(36).slice(2, 8)}`;
  return (
    <svg className={`pt-graphic pt-${status} ${stale ? "pt-stale" : ""}`} width={w} height={h} viewBox="0 0 64 132" role="img"
      aria-label={label ?? (percent == null ? "No reading" : `${Math.round(p)} percent full`)}>
      <defs>
        <clipPath id={id}><rect x="8" y="24" width="48" height="96" rx="22" ry="18" /></clipPath>
      </defs>
      {/* collar (valve guard) */}
      <path d="M20 24 V8 a4 4 0 0 1 4-4 h16 a4 4 0 0 1 4 4 V24" className="pt-collar" />
      <rect x="27" y="10" width="10" height="9" rx="2" className="pt-collar-hole" />
      {/* body */}
      <rect x="8" y="24" width="48" height="96" rx="22" ry="18" className="pt-body" />
      {percent != null && <rect x="8" y={fillY} width="48" height={124 - fillY} clipPath={`url(#${id})`} className="pt-fill" />}
      {percent != null && p > 0 && p < 100 && <line x1="8" x2="56" y1={fillY} y2={fillY} clipPath={`url(#${id})`} className="pt-surface" />}
      <rect x="8" y="24" width="48" height="96" rx="22" ry="18" className="pt-outline" />
      {/* weld seam and foot ring */}
      <line x1="9" x2="55" y1="72" y2="72" className="pt-seam" />
      <path d="M16 118 L14 128 H50 L48 118" className="pt-foot" />
    </svg>
  );
}
