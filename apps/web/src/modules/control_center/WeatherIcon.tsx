/**
 * Weather icons drawn inline (no icon font, no network): one picture per kind of condition. The
 * kind comes from the condition text the weather module sends (Open-Meteo WMO names, demo names).
 */

export type WeatherKind =
  | "clear" | "mostly_clear" | "partly" | "cloudy" | "fog" | "drizzle" | "rain" | "heavy_rain"
  | "freezing" | "snow" | "thunder" | "wind" | "unknown";

export function weatherKind(condition: string | null | undefined): WeatherKind {
  const c = (condition ?? "").toLowerCase();
  if (!c) return "unknown";
  if (c.includes("thunder")) return "thunder";
  if (c.includes("freezing")) return c.includes("fog") ? "fog" : "freezing";
  if (c.includes("snow")) return "snow";
  if (c.includes("heavy") && (c.includes("rain") || c.includes("shower"))) return "heavy_rain";
  if (c.includes("drizzle")) return "drizzle";
  if (c.includes("rain") || c.includes("shower")) return "rain";
  if (c.includes("fog") || c.includes("mist") || c.includes("haze")) return "fog";
  if (c.includes("wind")) return "wind";
  if (c.includes("mostly clear")) return "mostly_clear";
  if (c.includes("partly")) return "partly";
  if (c.includes("cloud") || c.includes("overcast")) return "cloudy";
  if (c.includes("clear") || c.includes("sun")) return "clear";
  return "unknown";
}

const SUN = "var(--wx-sun)";
const MOON = "var(--wx-moon)";
const CLOUD = "var(--wx-cloud)";
const CLOUD_DARK = "var(--wx-cloud-dark)";
const RAIN = "var(--wx-rain)";
const SNOW = "var(--wx-snow)";
const BOLT = "var(--wx-bolt)";

function Sun({ cx = 32, cy = 32, r = 11 }: { cx?: number; cy?: number; r?: number }) {
  const rays = Array.from({ length: 8 }, (_, i) => {
    const a = (i * Math.PI) / 4;
    return <line key={i} x1={cx + Math.cos(a) * (r + 5)} y1={cy + Math.sin(a) * (r + 5)} x2={cx + Math.cos(a) * (r + 10)} y2={cy + Math.sin(a) * (r + 10)} />;
  });
  return (
    <g className="wx-sun">
      <g stroke={SUN} strokeWidth={3.5} strokeLinecap="round">{rays}</g>
      <circle cx={cx} cy={cy} r={r} fill={SUN} />
    </g>
  );
}

function Moon({ cx = 32, cy = 30, r = 13 }: { cx?: number; cy?: number; r?: number }) {
  return <path d={`M ${cx + r * 0.3} ${cy - r} A ${r} ${r} 0 1 0 ${cx + r} ${cy + r * 0.45} A ${r * 0.85} ${r * 0.85} 0 0 1 ${cx + r * 0.3} ${cy - r} Z`} fill={MOON} />;
}

function Cloud({ x = 0, y = 0, s = 1, fill = CLOUD }: { x?: number; y?: number; s?: number; fill?: string }) {
  return (
    <path transform={`translate(${x} ${y}) scale(${s})`} fill={fill}
      d="M18 50 h30 a10 10 0 0 0 1-20 a14 14 0 0 0-27-3 a10 10 0 0 0-4 23 z" />
  );
}

function Drops({ n = 3, color = RAIN, long = false }: { n?: number; color?: string; long?: boolean }) {
  const xs = n === 2 ? [26, 38] : n === 4 ? [20, 29, 38, 47] : [22, 33, 44];
  return (
    <g stroke={color} strokeWidth={3} strokeLinecap="round">
      {xs.map((x) => <line key={x} x1={x} y1={long ? 52 : 54} x2={x - 3} y2={long ? 62 : 60} />)}
    </g>
  );
}

function Flakes() {
  return (
    <g fill={SNOW}>
      {[22, 33, 44].map((x, i) => <circle key={x} cx={x - 1} cy={i % 2 ? 60 : 56} r={2.6} />)}
    </g>
  );
}

export function WeatherIcon({ condition, night = false, size = 32, title }: {
  condition: string | null | undefined; night?: boolean; size?: number; title?: string;
}) {
  const kind = weatherKind(condition);
  const body = (() => {
    switch (kind) {
      case "clear": return night ? <Moon /> : <Sun />;
      case "mostly_clear":
        return <>{night ? <Moon cx={28} cy={26} r={12} /> : <Sun cx={28} cy={26} r={10} />}<Cloud x={20} y={14} s={0.62} /></>;
      case "partly":
        return <>{night ? <Moon cx={24} cy={22} r={11} /> : <Sun cx={24} cy={22} r={9} />}<Cloud x={6} y={4} s={0.95} /></>;
      case "cloudy": return <><Cloud x={14} y={-6} s={0.7} fill={CLOUD_DARK} /><Cloud x={0} y={2} /></>;
      case "fog":
        return (
          <>
            <Cloud x={0} y={-6} />
            <g stroke={CLOUD} strokeWidth={3.5} strokeLinecap="round"><line x1={12} y1={52} x2={52} y2={52} /><line x1={18} y1={59} x2={46} y2={59} /></g>
          </>
        );
      case "drizzle": return <><Cloud x={0} y={-6} /><Drops n={2} /></>;
      case "rain": return <><Cloud x={0} y={-6} /><Drops /></>;
      case "heavy_rain": return <><Cloud x={0} y={-6} fill={CLOUD_DARK} /><Drops n={4} long /></>;
      case "freezing": return <><Cloud x={0} y={-6} /><Drops n={2} /><g fill={SNOW}><circle cx={44} cy={58} r={2.6} /></g></>;
      case "snow": return <><Cloud x={0} y={-6} /><Flakes /></>;
      case "thunder":
        return <><Cloud x={0} y={-8} fill={CLOUD_DARK} /><path d="M34 40 l-8 13 h7 l-4 11 l12-15 h-7 l4-9 z" fill={BOLT} /></>;
      case "wind":
        return (
          <g stroke={CLOUD} strokeWidth={4} strokeLinecap="round" fill="none">
            <path d="M8 24 h30 a7 7 0 1 0-7-7" />
            <path d="M8 34 h42 a7 7 0 1 1-7 7" />
            <path d="M8 44 h22" />
          </g>
        );
      default:
        return <Cloud x={0} y={2} fill={CLOUD_DARK} />;
    }
  })();
  const label = title ?? condition ?? "Unknown";
  return (
    <svg className={`wx-icon wx-${kind}`} width={size} height={size} viewBox="0 0 64 64" role="img" aria-label={label}>
      <title>{label}</title>
      {body}
    </svg>
  );
}

/** Small line icons for the weather details row. */
export function WxGlyph({ kind }: { kind: "wind" | "drop" | "thermo" | "umbrella" }) {
  const p = { fill: "none", stroke: "currentColor", strokeWidth: 2, strokeLinecap: "round" as const, strokeLinejoin: "round" as const };
  return (
    <svg className="wx-glyph" width="16" height="16" viewBox="0 0 24 24" aria-hidden="true">
      {kind === "wind" && <g {...p}><path d="M3 9h11a3 3 0 1 0-3-3" /><path d="M3 15h15a3 3 0 1 1-3 3" /></g>}
      {kind === "drop" && <path {...p} d="M12 3c3 4.5 6 7.6 6 11a6 6 0 0 1-12 0c0-3.4 3-6.5 6-11z" />}
      {kind === "thermo" && <g {...p}><path d="M10 14V5a2 2 0 0 1 4 0v9a4 4 0 1 1-4 0z" /></g>}
      {kind === "umbrella" && <g {...p}><path d="M3 12a9 9 0 0 1 18 0z" /><path d="M12 12v6a2 2 0 0 0 4 0" /></g>}
    </svg>
  );
}
