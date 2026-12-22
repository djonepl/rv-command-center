import type { ReactNode, SVGProps } from "react";
import { weatherKind } from "../modules/control_center/WeatherIcon";

/** Shared gradients. Rendered once by the TV shell; every large icon uses a 100-unit tall drawing. */
export function IconDefs() {
  const g = (id: string, a: string, b: string) => (
    <linearGradient id={id} gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="0" y2="100"><stop offset="0" stopColor={a} /><stop offset="1" stopColor={b} /></linearGradient>
  );
  return (
    <svg width="0" height="0" style={{ position: "absolute" }} aria-hidden="true">
      <defs>
        {g("tvi-gold", "#ffeab4", "#e8b04e")}
        {g("tvi-cream", "#fff5e1", "#ecd3a0")}
        {g("tvi-sage", "#dff3d6", "#a8c99c")}
        {g("tvi-amber", "#ffd45c", "#ff9f0a")}
        {g("tvi-copper", "#f6bc94", "#a9582c")}
        {g("tvi-red", "#ff9a8c", "#ff4040")}
        {g("tvi-gray", "#fffaf2", "#8f8b87")}
        {g("tvi-dim", "#a9a298", "#6d6862")}
        {g("tvi-blue", "#cfe6f7", "#7fb2d6")}
        <radialGradient id="tvi-lpfill" cx=".5" cy=".35" r=".75"><stop offset="0" stopColor="#8a4700" /><stop offset="1" stopColor="#2e1500" /></radialGradient>
      </defs>
    </svg>
  );
}

export type Hue = "gold" | "cream" | "sage" | "amber" | "copper" | "red" | "gray" | "dim";
const paint = (h: Hue) => `url(#tvi-${h})`;

function Big({ w, hue, children, className = "", ...rest }: { w: number; hue: Hue; children: ReactNode } & SVGProps<SVGSVGElement>) {
  return (
    <svg className={`tv-big tv-glow-${hue} ${className}`} viewBox={`0 0 ${w} 100`} fill="none" stroke={paint(hue)} strokeWidth="4" strokeLinecap="round" strokeLinejoin="round"
      style={{ aspectRatio: `${w} / 100` }} aria-hidden="true" {...rest}>{children}</svg>
  );
}

export function Logo() {
  return (
    <svg className="tv-logo tv-glow-gold" viewBox="14 18 272 136" fill="none" stroke="#f0c878" strokeWidth="5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M90 130H30c-6 0-8-3-7-9l7-46c1-7 4-10 11-12 45-16 105-29 175-33 20-1 31 3 39 15l15 26c4 7 5 14 5 20 0 4-2 5-6 5h-46c-16 0-26 4-28 14l-2 14c-1 5-3 6-8 6h-47" />
      <path d="M52 60C100 52 150 50 205 50M214 32v62M148 66v44h34M178 132v9M243 98l5 12h14M64 48l4-7 17-3 3 6" />
      <rect x="46" y="79" width="25" height="17" rx="3" /><rect x="84" y="70" width="31" height="17" rx="3" />
      <circle cx="104" cy="131" r="13" /><circle cx="125" cy="131" r="13" />
    </svg>
  );
}

// ---- weather -----------------------------------------------------------------------------------
const BACK = "M36 82a19 19 0 0 1-1-38c4 0 7 1 9 2A31 31 0 0 1 104 44l0 38z";
const FRONT = "M66 92a16 16 0 0 1 0-32c3 0 5 0 7 1a24 24 0 0 1 46-3 17 17 0 0 1 3 34z";

export function WeatherArt({ condition, night = false, outline = false }: { condition: string | null | undefined; night?: boolean; outline?: boolean }) {
  const kind = weatherKind(condition);
  const cloud = (d: string, k: number) => <path key={k} d={d} fill={outline ? "#4a3d28" : paint("gray")} stroke={outline ? paint("gold") : "#fffaf0"} strokeWidth={outline ? 4 : 2} />;
  const sun = (x: number, y: number, r: number) => (
    <g stroke={paint("amber")} strokeWidth="4.5">
      <circle cx={x} cy={y} r={r} fill={outline ? "none" : "url(#tvi-amber)"} />
      {Array.from({ length: 8 }, (_, i) => { const a = (i * Math.PI) / 4, c = Math.cos(a), s = Math.sin(a); return <path key={i} d={`M${x + c * (r + 8)} ${y + s * (r + 8)}L${x + c * (r + 16)} ${y + s * (r + 16)}`} />; })}
    </g>
  );
  const moon = (x: number, y: number, s: number) => <path transform={`translate(${x} ${y}) scale(${s})`} d="M10-26A27 27 0 1 0 27 10 22 22 0 0 1 10-26z" stroke={paint("gold")} strokeWidth={4 / s} fill={outline ? "none" : "url(#tvi-gold)"} />;
  const drops = (long: boolean) => <g stroke="url(#tvi-blue)" strokeWidth="5">{[46, 66, 86, 106].map((x, i) => <path key={x} d={`M${x} ${76 + (i % 2) * 4}l${long ? "-6 16" : "-3 8"}`} />)}</g>;
  let body: ReactNode;
  switch (kind) {
    case "clear": body = night ? moon(70, 50, 1.4) : sun(75, 50, 24); break;
    case "mostly_clear": case "partly": body = <>{night ? moon(98, 34, 0.9) : sun(100, 36, 17)}{cloud("M34 90a19 19 0 0 1-1-38c4 0 7 1 9 2a28 28 0 0 1 54-3 20 20 0 0 1 4 39z", 1)}</>; break;
    case "rain": case "heavy_rain": case "drizzle": case "freezing": body = <g><g transform="translate(6 -18)">{cloud("M34 82a19 19 0 0 1-1-38c4 0 7 1 9 2a31 31 0 0 1 60-3 20 20 0 0 1 4 39z", 1)}</g>{drops(kind !== "drizzle")}</g>; break;
    case "snow": body = <g><g transform="translate(6 -18)">{cloud("M34 82a19 19 0 0 1-1-38c4 0 7 1 9 2a31 31 0 0 1 60-3 20 20 0 0 1 4 39z", 1)}</g><g stroke="#fff5e1" strokeWidth="4">{[48, 76, 104].map((x, i) => <path key={x} d={`M${x - 6} ${84 + (i % 2) * 4}h12M${x} ${78 + (i % 2) * 4}v12`} />)}</g></g>; break;
    case "thunder": body = <g><g transform="translate(6 -18)">{cloud("M34 82a19 19 0 0 1-1-38c4 0 7 1 9 2a31 31 0 0 1 60-3 20 20 0 0 1 4 39z", 1)}</g><path d="M80 56 62 80h14l-6 18 22-26H78z" fill="url(#tvi-amber)" stroke="none" /></g>; break;
    case "fog": case "wind": body = <g strokeWidth="6" stroke={paint("gray")}><path d="M30 30h70M20 50h100M40 70h70M28 88h50" /></g>; break;
    case "unknown": body = cloud(FRONT.replace("M66", "M50"), 1); break;
    default: body = <>{cloud(BACK, 0)}{cloud(FRONT, 1)}</>;
  }
  return <Big w={136} hue={outline ? "gold" : "gray"} viewBox="7 4 136 100" className="tv-weather">{body}</Big>;
}

// ---- tiles -------------------------------------------------------------------------------------
export const Thermometer = ({ hue = "cream" as Hue }) => (
  <Big w={60} hue={hue}><path d="M12 61V14a11 11 0 0 1 22 0v47a21 21 0 1 1-22 0z" /><path d="M23 22v52" strokeWidth="4.5" /><circle cx="23" cy="78" r="11.5" fill={paint(hue)} stroke="none" /><path d="M44 18h11M44 30h10M44 42h11M44 54h10" strokeWidth="3.4" /></Big>
);

export const Battery = ({ hue = "sage" as Hue }) => (
  <Big w={132} hue={hue}><rect x="4" y="20" width="124" height="76" rx="17" strokeWidth="5" /><path d="M46 19V9c0-3 2-5 5-5h30c3 0 5 2 5 5v10" strokeWidth="5" /><path d="M74 33 49 63h14l-5 23 25-32H69z" fill={paint(hue)} stroke="none" /></Big>
);

export function Bottles({ hues = ["amber", "amber"] as Hue[] }) {
  const one = (x: number, hue: Hue, i: number) => (
    <g key={i} transform={`translate(${x} 0)`} stroke={paint(hue)}>
      <path d="M14 17c0-5-3-6-3-10 0-3 1-4 4-4h26c3 0 4 1 4 4 0 4-3 5-3 10M28 17v-7M23 10h10" strokeWidth="3.4" />
      <rect x="3" y="18" width="50" height="67" rx="13" fill="url(#tvi-lpfill)" />
      <path d="M13 87v4c0 3 1 5 4 5h22c3 0 4-2 4-5v-4" strokeWidth="3.4" />
      <path d="M28 36c2 8 10 12 10 22 0 6-4 9-7 10 1-5-1-8-3-10-2 2-4 5-3 10-4-1-7-4-7-10 0-9 8-13 10-22z" fill={paint(hue)} stroke="none" />
    </g>
  );
  return <Big w={hues.length * 60 - 4} hue={hues[0] ?? "amber"}>{hues.map((h, i) => one(i * 60, h, i))}</Big>;
}

export function Shield({ mark = "alert", hue = "amber" as Hue }: { mark?: "alert" | "check" | "unknown"; hue?: Hue }) {
  return (
    <Big w={90} hue={hue}>
      <path d="M45 4C34 12 20 16 6 17c-3 40 12 66 39 79 27-13 42-39 39-79C70 16 56 12 45 4z" strokeWidth="4.5" />
      {mark === "check" ? <path d="M27 50l13 14 24-29" strokeWidth="6" />
        : mark === "unknown" ? <><path d="M34 40a11 11 0 1 1 16 10c-4 2-5 4-5 9" strokeWidth="6" /><circle cx="45" cy="72" r="4.5" fill={paint(hue)} stroke="none" /></>
        : <><path d="M40 29c0-6 10-6 10 0l-2 26c-1 4-5 4-6 0z" fill={paint(hue)} stroke="none" /><circle cx="45" cy="71" r="6" fill={paint(hue)} stroke="none" /></>}
    </Big>
  );
}

export function Bulb({ on, color, missing = false }: { on: boolean; color?: string | null; missing?: boolean }) {
  const hue: Hue = on ? "gold" : missing ? "dim" : "cream";
  return (
    <Big w={90} hue={hue} className={on ? "tv-bulb-on" : "tv-bulb-off"} style={{ aspectRatio: "90 / 100", ...(on && color ? { ["--bulb" as string]: color } : {}) }}>
      <path d="M35 78v-7c0-7-12-13-12-29a22 22 0 0 1 44 0c0 16-12 22-12 29v7z" strokeWidth="4.6" stroke={on && color ? color : undefined} />
      <path d="M36 86h18M41 94h8" stroke={on && color ? color : undefined} />
      {on && <path d="M45 10V2M22 19l-6-6M68 19l6-6M12 42H3M78 42h9" />}
      {missing && <path d="M14 14l62 76" strokeWidth="5" />}
    </Big>
  );
}

/** Signal bars: filled up to the modem's reading; all filled when it gives none. */
export function Bars({ bars, hue = "gray" as Hue }: { bars: number | null; hue?: Hue }) {
  const lit = bars === null ? 4 : Math.round((Math.max(0, Math.min(5, bars)) / 5) * 4);
  return (
    <Big w={128} hue={hue}>{[26, 46, 68, 94].map((h, i) => (
      <rect key={h} x={3 + i * 33} y={98 - h} width="22" height={h - 1} rx="5" fill={i < lit ? paint(hue) : "none"} stroke={i < lit ? "#fff5e1" : paint("dim")} strokeWidth="2" />
    ))}</Big>
  );
}

export const Dish = ({ hue = "gray" as Hue }) => (
  <Big w={110} hue={hue}><path d="M16 22a46 46 0 0 0 62 62z" fill="#ffffff14" /><path d="M47 53l20-20M36 84l-8 12h42l-10-12" /><circle cx="70" cy="30" r="5" fill={paint(hue)} /><path d="M72 12a18 18 0 0 1 17 17M74 2a28 28 0 0 1 26 26" /></Big>
);
export const Wifi = ({ hue = "gray" as Hue }) => (
  <Big w={124} hue={hue}><path d="M8 40a78 78 0 0 1 108 0M26 58a52 52 0 0 1 72 0M44 75a27 27 0 0 1 36 0" strokeWidth="7" /><circle cx="62" cy="91" r="6" fill={paint(hue)} stroke="none" /></Big>
);

export const Wave = ({ hue = "copper" as Hue }) => (
  <Big w={132} hue={hue} strokeWidth="7">{[8, 26, 46, 30, 66, 96, 66, 30, 46, 26, 8].map((h, i) => <path key={i} d={`M${6 + i * 12} ${50 - Math.max(0.5, (h - 7) / 2)}v${Math.max(1, h - 7)}`} />)}</Big>
);

export const Power = () => <Big w={100} hue="gold" strokeWidth="6.5"><path d="M50 7v40M31 18a42 42 0 1 0 38 0" /></Big>;
export const Movie = () => <Big w={100} hue="gold"><rect x="8" y="42" width="84" height="54" rx="6" /><path d="M42 58l20 11-20 11z" fill="url(#tvi-gold)" /><path d="M8 34 6 27c-1-3 0-5 3-6L82 3c3-1 5 0 6 3l2 8c1 2 0 4-3 5L14 37c-3 1-5 0-6-3zM24 17l10 15M46 11l10 15M67 6l10 15" /></Big>;
export const Moon = () => <Big w={108} hue="gold"><path d="M45 14a42 42 0 1 0 46 58A42 42 0 0 1 45 14z" /><path d="M80 8c1 9 4 12 13 13-9 1-12 4-13 13-1-9-4-12-13-13 9-1 12-4 13-13zM98 40c1 5 2 6 7 7-5 1-6 2-7 7-1-5-2-6-7-7 5-1 6-2 7-7z" fill="url(#tvi-gold)" stroke="none" /></Big>;
export const Sunrise = () => <Big w={140} hue="gold"><path d="M35 72a35 35 0 0 1 70 0M70 22V6M36 34 24 22M104 34l12-12M19 64H4M121 64h15M4 92c44-16 88-16 132 0" strokeWidth="4.5" /></Big>;
export const SceneArt = () => <Big w={100} hue="gold"><path d="M42 16c3 24 10 31 34 34-24 3-31 10-34 34-3-24-10-31-34-34 24-3 31-10 34-34zM80 10c1 9 4 12 13 13-9 1-12 4-13 13-1-9-4-12-13-13 9-1 12-4 13-13zM82 70c1 8 3 10 11 11-8 1-10 3-11 11-1-8-3-10-11-11 8-1 10-3 11-11z" /></Big>;
export const Drop = ({ hue = "cream" as Hue }) => <Big w={76} hue={hue} strokeWidth="5"><path d="M38 5C54 28 68 44 68 64a30 30 0 0 1-60 0C8 44 22 28 38 5z" /><path d="M22 66a16 16 0 0 0 14 16" /></Big>;
export const Flame = ({ hue = "amber" as Hue }) => <Big w={76} hue={hue} strokeWidth="5"><path d="M38 5c5 22 30 34 30 60a30 30 0 0 1-60 0c0-15 9-23 14-32 2 9 5 13 11 15 3-17 1-30 5-43z" /></Big>;
export const Door = ({ open, hue = "cream" as Hue }: { open: boolean; hue?: Hue }) => (
  <Big w={90} hue={hue} strokeWidth="5">{open ? <><path d="M14 94V8h46v18M60 78v16H14M14 8l32 14v78L14 94" /><circle cx="37" cy="58" r="3" fill={paint(hue)} /></> : <><path d="M18 94V8h54v86M6 94h78" /><circle cx="61" cy="52" r="3.5" fill={paint(hue)} /></>}</Big>
);
export const Speaker = ({ hue = "copper" as Hue }) => <Big w={70} hue={hue}><rect x="6" y="4" width="58" height="92" rx="12" /><circle cx="35" cy="62" r="19" /><circle cx="35" cy="62" r="6" fill={paint(hue)} /><circle cx="35" cy="24" r="7" /></Big>;
export const Camera = ({ hue = "cream" as Hue }) => <Big w={120} hue={hue}><rect x="5" y="22" width="76" height="56" rx="12" /><path d="M81 46l32-18v44L81 56" /></Big>;
export const Outlet = ({ hue = "cream" as Hue }) => <Big w={90} hue={hue}><path d="M28 6v24M62 6v24M12 30h66v14a33 33 0 0 1-66 0zM45 78v18" strokeWidth="6" /></Big>;
export const Bell = ({ hue = "amber" as Hue }) => <Big w={90} hue={hue} strokeWidth="5"><path d="M18 74V46a27 27 0 0 1 54 0v28l9 10H9zM36 92a9 9 0 0 0 18 0M45 19V8" /></Big>;
export const PumpArt = Drop;

// ---- small line icons (navigation, buttons) ------------------------------------------------------
const SMALL: Record<string, string> = {
  home: "M4 11.2 12 3.6l8 7.6V20a1 1 0 0 1-1 1h-3.6v-5.4a1 1 0 0 0-1-1H9.6a1 1 0 0 0-1 1V21H5a1 1 0 0 1-1-1z",
  floorplan: "M4.5 4h15A1.5 1.5 0 0 1 21 5.5v13a1.5 1.5 0 0 1-1.5 1.5h-15A1.5 1.5 0 0 1 3 18.5v-13A1.5 1.5 0 0 1 4.5 4zM10 4v16M3 11h7",
  lights: "M9.3 17.4h5.4c0-2.6 3.3-4 3.3-8a6 6 0 0 0-12 0c0 4 3.3 5.4 3.3 8zM9.6 19.6c.4 1.3 1.2 1.8 2.4 1.8s2-.5 2.4-1.8",
  climate: "M9.5 13.7V5a2.5 2.5 0 0 1 5 0v8.7a4.5 4.5 0 1 1-5 0zM12 8v9",
  utilities: "M8.7 3v5M15.3 3v5M5 8h14v3.5a7 7 0 0 1-14 0zM12 18.5V22",
  media: "M4.5 4h15A2.5 2.5 0 0 1 22 6.5v10a2.5 2.5 0 0 1-2.5 2.5h-15A2.5 2.5 0 0 1 2 16.5v-10A2.5 2.5 0 0 1 4.5 4zM10 8.2v6.6l5.5-3.3z",
  settings: "M10.3 2.5h3.4l.6 2.7 1.9.8 2.4-1.5 2.4 2.4-1.5 2.4.8 1.9 2.7.6v3.4l-2.7.6-.8 1.9 1.5 2.4-2.4 2.4-2.4-1.5-1.9.8-.6 2.7h-3.4l-.6-2.7-1.9-.8-2.4 1.5L3 20.1l1.5-2.4-.8-1.9-2.7-.6v-3.4l2.7-.6.8-1.9L3 6.9l2.4-2.4L7.8 6l1.9-.8zM12 10a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7z",
  left: "M15 5l-7 7 7 7", right: "M9 5l7 7-7 7", check: "M5 12.5l4.5 4.5L19 7", list: "M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01",
  lock: "M6 11h12v9H6zM8.5 11V8a3.5 3.5 0 0 1 7 0v3", warn: "M12 4 2.5 20h19zM12 10v4.5M12 17.3v.01",
  shuffle: "M3 7h3.5c2 0 3.2 1 4.3 2.7l2.4 4.6C14.3 16 15.5 17 17.5 17H21m0 0-2.5-2.5M21 17l-2.5 2.5M3 17h3.5c1.4 0 2.4-.5 3.2-1.4M14.3 8.4C15.1 7.5 16.1 7 17.5 7H21m0 0-2.5-2.5M21 7l-2.5 2.5",
  repeat: "M17 3l3 3-3 3M4 11V9a3 3 0 0 1 3-3h13M7 21l-3-3 3-3M20 13v2a3 3 0 0 1-3 3H4",
  volume: "M4 9h4l5-4v14l-5-4H4zm12.5-.5a5 5 0 0 1 0 7M19 6a8.5 8.5 0 0 1 0 12", muted: "M4 9h4l5-4v14l-5-4H4zm12 0 5 6m0-6-5 6",
  music: "M9 18V5l11-2v13M9 18a3 3 0 1 1-6 0 3 3 0 0 1 6 0zm11-2a3 3 0 1 1-6 0 3 3 0 0 1 6 0z",
};
const SOLID: Record<string, string> = {
  play: "M8 5.5v13l11-6.5z", pause: "M7 5h3.5v14H7zm6.5 0H17v14h-3.5z", next: "M6 6v12l8.5-6zM16 6h2v12h-2z", previous: "M18 6v12l-8.5-6zM6 6h2v12H6z",
};

export function Small({ name, className = "" }: { name: string; className?: string }) {
  const solid = SOLID[name];
  return (
    <svg className={`tv-small ${className}`} viewBox="0 0 24 24" fill={solid ? "currentColor" : "none"} stroke={solid ? "none" : "currentColor"} strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={solid ?? SMALL[name] ?? SMALL.list} />
    </svg>
  );
}
