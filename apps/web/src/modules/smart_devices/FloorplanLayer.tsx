import { useEffect, useRef, type CSSProperties } from "react";
import { BatteryText } from "./DeviceViews";
import { SmartIcon } from "./SmartIcon";
import { AVAIL_LABEL, duration, fmt1, humText, tempText, when } from "./data";
import type { SmartDevice } from "./types";

const ICON_SIZE = { s: 16, m: 20, l: 28 } as const;

/** The marker's reading, one line each: temperature above humidity, or "Dry", "Open 4 min". */
export function markerLines(d: SmartDevice): string[] {
  if (d.climate) {
    const lines = [];
    if (d.capabilities.includes("temperature")) lines.push(tempText(d));
    if (d.capabilities.includes("humidity")) lines.push(humText(d));
    if (lines.length) return lines;
  }
  return [markerValue(d)];
}

/** Short reading in one line (titles, screen readers): "74.6°F / 39.5% RH", "Dry", "Open 4 min". */
export function markerValue(d: SmartDevice): string {
  if (d.leak) return d.leak.active ? "WATER" : d.leak.label;
  if (d.contact) return d.contact.state === "open" ? `Open${d.contact.open_seconds ? ` ${duration(d.contact.open_seconds)}` : ""}` : d.contact.label;
  if (d.climate) {
    const parts = [];
    if (d.capabilities.includes("temperature")) parts.push(tempText(d));
    if (d.capabilities.includes("humidity")) parts.push(humText(d));
    return parts.join(" / ") || "—";
  }
  if (d.battery) return d.battery.percent !== null ? `${Math.round(d.battery.percent)}%` : "?";
  return AVAIL_LABEL[d.availability];
}

/** State class: leak dry subdued / wet red; door/hatch closed normal / open amber; offline gray. */
export function markerState(d: SmartDevice): string {
  if (d.leak) return d.leak.active ? "sdm-wet" : d.leak.state === "dry" ? "sdm-dry" : "sdm-off";
  if (d.contact) return d.contact.state === "open" ? "sdm-open" : d.contact.state === "closed" ? "" : "sdm-off";
  if (d.availability !== "online") return "sdm-off";
  if (d.battery && (d.battery.status === "critical" || d.battery.status === "low")) return "sdm-low";
  return "";
}

/** One marker per physical device. Tapping only opens details; nothing on a sensor can be switched from here. */
export function SmartMarker({ d, editing = false, onClick }: { d: SmartDevice; editing?: boolean; onClick?: () => void }) {
  const disp = d.display;
  const size = ICON_SIZE[disp.size] ?? 20;
  const open = d.contact?.state === "open";
  const value = markerValue(d);
  const label = `${d.name}: ${value}${d.availability !== "online" && !d.leak?.active ? ` (${AVAIL_LABEL[d.availability]})` : ""}`;
  const style = { "--sdm-scale": disp.text_scale } as CSSProperties;
  const body = (
    <>
      <span className="sdm-icon"><SmartIcon name={d.leak?.active ? "leak" : d.icon} open={open} size={size} /></span>
      {(disp.show_label || disp.show_value) && (
        <span className="sdm-text">
          {disp.show_label && (disp.mode === "expanded" || !disp.show_value) && <span className="sdm-name">{d.name}</span>}
          {disp.show_value && markerLines(d).map((line, i) => <span key={i} className="sdm-value">{line}</span>)}
        </span>
      )}
    </>
  );
  if (editing) return <span className={`sdm sdm-${disp.mode} ${markerState(d)}`} style={style} title={`${d.name}: drag to move`}>{body}</span>;
  return (
    <button type="button" className={`sdm sdm-${disp.mode} ${markerState(d)}`} style={style} title={label} aria-label={`${label}. Open details.`} onClick={onClick}>
      {body}
    </button>
  );
}

/** Small details popover on the plan, with a link to the full device view. */
export function SmartPopover({ d, pos, onClose, onOpenFull }: { d: SmartDevice; pos: { x: number; y: number }; onClose: () => void; onOpenFull: () => void }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const away = (e: PointerEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) onClose(); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("pointerdown", away); document.removeEventListener("keydown", esc); };
  }, [onClose]);
  const style = { left: `${Math.min(Math.max(pos.x, 18), 82)}%`, top: `${pos.y}%`, transform: `translate(-50%, ${pos.y > 50 ? "calc(-100% - 22px)" : "22px"})` };
  const c = d.climate;
  return (
    <div ref={ref} className="fp-pop tile sd-pop" style={style} role="dialog" aria-label={`${d.name} details`}>
      <div className="row">
        <strong className="grow">{d.name}</strong>
        <button type="button" aria-label="Close" onClick={onClose}>×</button>
      </div>
      <p className="small muted">{[d.room, d.type_label].filter(Boolean).join(" · ")}</p>
      {d.leak && <p className={d.leak.active ? "sd-pop-alert" : ""}><strong>{d.leak.active ? "WATER DETECTED" : d.leak.label}</strong>{d.leak.active && ` · ${duration(d.leak.duration_seconds)}`}</p>}
      {d.contact && <p><strong>{d.contact.label}</strong>{d.contact.state === "open" ? ` · ${duration(d.contact.open_seconds)}` : d.contact.last_opened_at ? ` · last opened ${when(d.contact.last_opened_at)}` : ""}</p>}
      {c && <p><strong>{c.temperature !== null ? `${fmt1(c.temperature)}${c.unit}` : "—"}</strong>{d.capabilities.includes("humidity") && ` · ${humText(d)}`}</p>}
      <div className="row small muted">
        <span className="grow">{d.availability === "online" ? `Last HA report ${when(d.last_reported)}` : AVAIL_LABEL[d.availability]}</span>
        <BatteryText d={d} />
      </div>
      <button type="button" className="small" onClick={onOpenFull}>Open full details</button>
    </div>
  );
}
