/** Line icons for smart devices, in the same style as core/Icon (24-unit grid, stroke = currentColor). */
const PATHS: Record<string, string> = {
  thermometer: "M10 4a2 2 0 0 1 4 0v9.3a4 4 0 1 1-4 0zM12 9v7",
  droplet: "M12 3.5c3 3.8 5.5 6.9 5.5 10a5.5 5.5 0 0 1-11 0c0-3.1 2.5-6.2 5.5-10z",
  leak: "M12 3.5c3 3.8 5.5 6.9 5.5 10a5.5 5.5 0 0 1-11 0c0-3.1 2.5-6.2 5.5-10zM9.5 14.5a2.5 2.5 0 0 0 2.5 2.5",
  door: "M6 3h10v18H6zM16 4l3 1.5v14L16 21M13 12h.01",
  door_open: "M6 3h7v18H6zM13 3l6 3v15l-6-2.5M10.5 12h.01",
  window: "M5 4h14v16H5zM12 4v16M5 12h14",
  window_open: "M5 4h14v16H5zM5 12h14M12 12V4l5 2v6",
  hatch: "M3 9h18v10H3zM3 9l3-4h12l3 4M10 14h4",
  hatch_open: "M3 12h18v7H3zM3 12 7 3h10l4 9M10 16h4",
  fridge: "M7 3h10v18H7zM7 10h10M10 6v2M10 13v3",
  battery: "M3 8h15v8H3zM18 11h2.5v2H18",
  sensor: "M12 12m-3 0a3 3 0 1 0 6 0 3 3 0 1 0-6 0M6.3 6.3a8 8 0 0 0 0 11.4M17.7 6.3a8 8 0 0 1 0 11.4",
  bulb: "M9 17.5h6M9.5 20h5M12 3a6 6 0 0 0-3.6 10.8c.7.6 1.1 1.4 1.1 2.2v1.5h5V16c0-.8.4-1.6 1.1-2.2A6 6 0 0 0 12 3z",
  warning: "M12 4 2.5 20h19zM12 10v4.5M12 17.5h.01",
};

export function SmartIcon({ name, size = 22, open = false }: { name: string; size?: number; open?: boolean }) {
  const key = open && PATHS[`${name}_open`] ? `${name}_open` : name;
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={PATHS[key] ?? PATHS.sensor} />
    </svg>
  );
}

/** A battery outline filled to the percent (amber when getting low, red when critical or flagged low). */
export function BatteryGauge({ percent, status, size = 22 }: { percent: number | null; status: string; size?: number }) {
  const p = percent === null ? 0 : Math.max(0, Math.min(100, percent));
  const color = status === "critical" || status === "low" ? "var(--bad)" : status === "warning" ? "var(--warn)" : status === "unknown" ? "var(--muted)" : "var(--good)";
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" className="sd-batt">
      <rect x="2.5" y="7.5" width="17" height="9" rx="1.6" fill="none" stroke="currentColor" strokeWidth="1.6" />
      <rect x="20" y="10.5" width="2" height="3" rx=".6" fill="currentColor" />
      {percent !== null && <rect x="4" y="9" width={(14 * p) / 100} height="6" rx=".8" fill={color} />}
      {percent === null && <path d="M8 12h6" stroke="currentColor" strokeWidth="1.6" />}
    </svg>
  );
}
