/** Outlet icons (outlined, 24 px grid). The name is set per outlet in settings. */
export const OUTLET_ICON_PATHS: Record<string, string> = {
  plug: "M9 3v5m6-5v5M6 8h12v3a6 6 0 0 1-12 0zm6 9v4",
  fan: "M12 12a2 2 0 1 0 0-.01M12 10c-.5-3 .5-6 3-7 2 2 0 5-3 7zm2 2c3-.5 6 .5 7 3-2 2-5 0-7-3zm-2 2c.5 3-.5 6-3 7-2-2 0-5 3-7zm-2-2c-3 .5-6-.5-7-3 2-2 5 0 7 3z",
  wind: "M3 8h10a3 3 0 1 0-3-3M3 12h15a3 3 0 1 1-3 3M3 16h7",
  string_lights: "M2 5c5 5 15 5 20 0M6 8.2v2m0 0a1.6 2.2 0 1 0 .01 0M12 9.6v2m0 0a1.6 2.2 0 1 0 .01 0M18 8.2v2m0 0a1.6 2.2 0 1 0 .01 0",
  bulb: "M9 17.5h6M9.5 20h5M12 3a6 6 0 0 0-3.6 10.8c.7.6 1.1 1.4 1.1 2.2v1.5h5V16c0-.8.4-1.6 1.1-2.2A6 6 0 0 0 12 3z",
  tree: "M12 2 6 10h3l-4 6h14l-4-6h3zm0 14v5",
  snowflake: "M12 2v20M4 6.5l16 11M20 6.5l-16 11M9 3.5l3 2 3-2M9 20.5l3-2 3 2",
  heater: "M5 5h14v12H5zm3 12v3m8-3v3M8.5 9c1 1 1 2 0 3m3.5-3c1 1 1 2 0 3m3.5-3c1 1 1 2 0 3",
  pump: "M4 14h4m8 0h4M12 8a6 6 0 1 0 0 12 6 6 0 0 0 0-12zm0-5v5m-2 6 2 2 2-2",
  tv: "M3 6h18v11H3zm5 14h8M12 17v3",
  coffee: "M5 9h11v5a5 5 0 0 1-5 5h-1a5 5 0 0 1-5-5zm11 1h2a2 2 0 0 1 0 4h-2M8 3c0 1.5 1 1.5 1 3m3-3c0 1.5 1 1.5 1 3",
  fridge: "M6 3h12v18H6zm0 7h12M9 6v2m0 5v3",
  speaker: "M7 3h10v18H7zm5 4a1 1 0 1 0 0 .01M12 11a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7z",
  router: "M3 14h18v5H3zm4 2.5h.01M11 16.5h6M8 14l-2-6m10 6 2-6",
};

export const ICON_LABELS: Record<string, string> = {
  plug: "Plug", fan: "Fan", wind: "Wind", string_lights: "Decorative lights", bulb: "Light bulb", tree: "Tree",
  snowflake: "Snowflake", heater: "Heater", pump: "Pump", tv: "TV", coffee: "Coffee", fridge: "Fridge", speaker: "Speaker", router: "Router",
};

export function OutletIcon({ name, size = 24, className = "" }: { name: string; size?: number; className?: string }) {
  return (
    <svg className={`ol-icon ${className}`} width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
      strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={OUTLET_ICON_PATHS[name] ?? OUTLET_ICON_PATHS.plug} />
    </svg>
  );
}

/** Four Wi-Fi bars, filled by signal level. */
export function SignalBars({ bars, size = 18 }: { bars: number; size?: number }) {
  return (
    <svg className="ol-bars" width={size} height={size} viewBox="0 0 20 20" aria-hidden="true">
      {[0, 1, 2, 3].map((i) => (
        <rect key={i} x={1 + i * 5} y={14 - i * 4} width="3.5" height={5 + i * 4} rx="1" className={i < bars ? "ol-bar-on" : "ol-bar-off"} />
      ))}
    </svg>
  );
}
