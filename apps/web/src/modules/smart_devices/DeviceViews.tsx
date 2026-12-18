import { useEffect, useState, type ReactNode } from "react";
import { useMe } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { Icon } from "../../core/Icon";
import { LineChart } from "../propane/Charts";
import { BatteryGauge, SmartIcon } from "./SmartIcon";
import {
  AVAIL_LABEL, COMFORT_LABEL, RANGES, batteryClass, duration, fmt1, humText, isStale, tempText, useDeviceEvents,
  useDeviceHistory, useIdentify, when, type Range,
} from "./data";
import type { SmartDevice } from "./types";

/** A dialog over the page (a sheet on phones). Escape or the backdrop closes it. */
export function Modal({ title, onClose, children, wide = false }: { title: ReactNode; onClose: () => void; children: ReactNode; wide?: boolean }) {
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [onClose]);
  return (
    <div className="sd-backdrop" onClick={onClose}>
      <div className={`sd-modal tile ${wide ? "sd-modal-wide" : ""}`} role="dialog" aria-modal="true" aria-label={typeof title === "string" ? title : undefined}
        onClick={(e) => e.stopPropagation()}>
        <header className="row sd-modal-head">
          <h2 className="grow">{title}</h2>
          <button type="button" className="icon-button" aria-label="Close" onClick={onClose}><Icon name="close" size={20} /></button>
        </header>
        <div className="sd-modal-body">{children}</div>
      </div>
    </div>
  );
}

export function AvailabilityBadge({ d }: { d: SmartDevice }) {
  if (d.availability === "online") return null;
  return <span className="badge sd-badge-off">{AVAIL_LABEL[d.availability]}</span>;
}

export function BatteryText({ d }: { d: SmartDevice }) {
  const b = d.battery;
  if (!b) return null;
  return (
    <span className={`sd-battery ${batteryClass(b.status)}`} title={`Battery: ${b.label}${b.percent !== null ? ` (${Math.round(b.percent)}%)` : ""}`}>
      <BatteryGauge percent={b.percent} status={b.status} size={20} />
      {b.percent !== null ? `${Math.round(b.percent)}%` : "?"}
      {b.status !== "normal" && <span className="sd-batt-label">{b.label}</span>}
    </span>
  );
}

/** Temperature and humidity of one room sensor. */
export function ClimateTile({ d, onOpen }: { d: SmartDevice; onOpen: () => void }) {
  const c = d.climate!;
  const stale = isStale(d);
  return (
    <button type="button" className={`sd-tile sd-climate ${d.availability !== "online" ? "sd-tile-off" : ""}`} onClick={onOpen}
      aria-label={`${d.name}: ${tempText(d)}, ${humText(d)}. Open details.`}>
      <div className="row sd-tile-head">
        <SmartIcon name={d.icon} size={20} />
        <strong className="grow">{d.name}</strong>
        <AvailabilityBadge d={d} />
      </div>
      <div className={`sd-reading ${stale ? "sd-stale" : ""}`}>
        <span className="sd-big">{tempText(d)}</span>
        <span className="sd-mid">{humText(d)}</span>
      </div>
      {stale && <p className="small muted">Last known {when(c.last_known_temperature_at ?? c.last_known_humidity_at)}</p>}
      <div className="row small muted sd-tile-foot">
        {c.comfort && <span className={`sd-comfort sd-comfort-${c.comfort}`}>{COMFORT_LABEL[c.comfort]}</span>}
        <span className="grow" />
        <BatteryText d={d} />
      </div>
    </button>
  );
}

export function LeakTile({ d, onOpen }: { d: SmartDevice; onOpen: () => void }) {
  const l = d.leak!;
  const cls = l.active ? "sd-wet" : l.state === "offline" || l.state === "unknown" ? "sd-tile-off" : "";
  return (
    <button type="button" className={`sd-tile sd-leak ${cls}`} onClick={onOpen} aria-label={`${d.name}: ${l.active ? "water detected" : l.label}. Open details.`}>
      <div className="row sd-tile-head">
        <SmartIcon name={l.state === "offline" ? "warning" : "leak"} size={20} />
        <strong className="grow">{d.name}</strong>
        {d.room && <span className="small muted">{d.room}</span>}
      </div>
      <div className="sd-reading"><span className="sd-big">{l.active ? "WATER DETECTED" : l.label}</span></div>
      <p className="small">
        {l.active ? <>For {duration(l.duration_seconds)}{l.latched_offline ? " · sensor offline, last reading was wet" : ""}</>
          : l.state === "offline" || l.state === "unknown" ? "Unable to verify this spot is dry." : l.last_detected_at ? `Last leak ${when(l.last_detected_at)}` : "No leaks recorded."}
      </p>
      <div className="row small muted sd-tile-foot"><span className="grow">Reported {when(d.last_reported)}</span><BatteryText d={d} /></div>
    </button>
  );
}

export function ContactTile({ d, onOpen }: { d: SmartDevice; onOpen: () => void }) {
  const c = d.contact!;
  const cls = c.state === "open" ? "sd-open" : c.state === "offline" || c.state === "unknown" ? "sd-tile-off" : "";
  return (
    <button type="button" className={`sd-tile sd-contact ${cls}`} onClick={onOpen} aria-label={`${d.name}: ${c.label}. Open details.`}>
      <div className="row sd-tile-head">
        <SmartIcon name={c.state === "offline" ? "warning" : d.icon} open={c.state === "open"} size={20} />
        <strong className="grow">{d.name}</strong>
        {d.travel_readiness && <span className={`badge sd-ready-${c.readiness}`}>{c.readiness === "ok" ? "Ready" : c.readiness === "warning" ? "Open" : "Can't verify"}</span>}
      </div>
      <div className="sd-reading"><span className="sd-big">{c.label}</span></div>
      <p className="small">
        {c.state === "open" ? `Open for ${duration(c.open_seconds)}` : c.state === "closed" ? (c.last_opened_at ? `Last opened ${when(c.last_opened_at)}` : "Closed")
          : "Unable to verify whether it is closed."}
      </p>
      <div className="row small muted sd-tile-foot"><span className="grow">Reported {when(d.last_reported)}</span><BatteryText d={d} /></div>
    </button>
  );
}

export function DeviceTile({ d, onOpen }: { d: SmartDevice; onOpen: () => void }) {
  if (d.leak) return <LeakTile d={d} onOpen={onOpen} />;
  if (d.contact) return <ContactTile d={d} onOpen={onOpen} />;
  if (d.climate) return <ClimateTile d={d} onOpen={onOpen} />;
  return (
    <button type="button" className={`sd-tile ${d.availability !== "online" ? "sd-tile-off" : ""}`} onClick={onOpen}>
      <div className="row sd-tile-head"><SmartIcon name={d.icon} size={20} /><strong className="grow">{d.name}</strong><AvailabilityBadge d={d} /></div>
      <div className="row"><BatteryText d={d} /></div>
    </button>
  );
}

/** Temperature and humidity history with min, max and average for the chosen range. */
export function ClimateHistory({ d }: { d: SmartDevice }) {
  const [range, setRange] = useState<Range>("24h");
  const h = useDeviceHistory(d.key, range).data;
  const start = h ? new Date(h.start).getTime() : Date.now() - 86400_000;
  const end = h ? new Date(h.end).getTime() : Date.now();
  const charts: { key: "temperature" | "humidity"; label: string; color: string }[] = [
    { key: "temperature", label: "Temperature", color: "var(--accent-2)" },
    { key: "humidity", label: "Humidity", color: "#7aa7ff" },
  ];
  return (
    <div className="sd-history">
      <div className="row">
        <strong className="grow">History</strong>
        <div className="seg" role="group" aria-label="History range">
          {RANGES.map((r) => <button key={r} type="button" className={range === r ? "primary" : ""} onClick={() => setRange(r)}>{r}</button>)}
        </div>
      </div>
      {h?.recorded_since && new Date(h.recorded_since).getTime() > start && (
        <p className="small muted">Recorded since {when(h.recorded_since)}. Nothing before that is shown.</p>
      )}
      {charts.map(({ key, label, color }) => {
        const s = h?.series[key];
        if (!s) return null;
        const pts: [number, number][] = [
          ...(s.previous ? [[start, s.previous[1]] as [number, number]] : []),
          ...s.points.map(([t, v]) => [new Date(t).getTime(), v] as [number, number]),
        ];
        if (pts.length) pts.push([Math.min(end, Date.now()), pts[pts.length - 1][1]]);
        const vals = pts.map((p) => p[1]);
        const lo = vals.length ? Math.min(...vals) : 0;
        const hi = vals.length ? Math.max(...vals) : 1;
        const pad = Math.max(0.5, (hi - lo) * 0.15);
        return (
          <div key={key} className="sd-chart">
            <div className="row small">
              <span className="grow">{label}</span>
              <span className="muted">Min {fmt1(s.min)}{s.unit} · Max {fmt1(s.max)}{s.unit} · Avg {fmt1(s.avg)}{s.unit} · {s.count} readings</span>
            </div>
            {pts.length === 0 ? <p className="muted small">No readings in this range.</p> : (
              <LineChart label={`${d.name} ${label.toLowerCase()}`} series={[{ key, name: label, color, points: pts }]} start={start} end={end}
                yMin={Math.floor(lo - pad)} yMax={Math.ceil(hi + pad)} format={(v) => `${v.toFixed(1)}${s.unit === "%" ? "%" : s.unit}`}
                gapMs={6 * 3600_000} height={150} />
            )}
          </div>
        );
      })}
    </div>
  );
}

function EventsList({ d }: { d: SmartDevice }) {
  const q = useDeviceEvents(d.key);
  const ev = q.data?.events ?? [];
  return (
    <div>
      <strong>{d.leak ? "Leak history" : "Open/close history"}</strong>
      {ev.length === 0 ? <p className="small muted">{q.isLoading ? "Loading…" : "Nothing recorded yet."}</p> : (
        <table className="pt-table small">
          <thead><tr><th>{d.leak ? "Water detected" : "Opened"}</th><th>{d.leak ? "Dry again" : "Closed"}</th><th>Duration</th></tr></thead>
          <tbody>{ev.map((e) => (
            <tr key={e.id} className={e.ongoing ? (e.kind === "leak" ? "lvl-critical" : "lvl-warning") : ""}>
              <td>{when(e.started_at)}</td><td>{e.ongoing ? "Ongoing" : when(e.ended_at)}</td><td>{duration(e.duration_seconds)}</td>
            </tr>
          ))}</tbody>
        </table>
      )}
    </div>
  );
}

/** Everything about one device: reading, history, battery details, firmware, identify, events. */
export function DeviceDetail({ d, onClose, onEdit }: { d: SmartDevice; onClose: () => void; onEdit?: () => void }) {
  const me = useMe().data;
  const [msg, setMsg] = useState<string | null>(null);
  const identify = useIdentify(setMsg);
  const b = d.battery;
  return (
    <Modal title={d.name} onClose={onClose} wide>
      <p className="muted small">
        {d.type_label}{d.room ? ` · ${d.room}` : ""}{d.manufacturer || d.model ? ` · ${[d.manufacturer, d.model].filter(Boolean).join(" ")}` : ""}
        {d.integration ? ` · ${d.integration}` : ""}
      </p>
      <div className="sd-detail-grid">
        <div className="sd-kv"><span>Status</span><strong>{AVAIL_LABEL[d.availability]}</strong></div>
        <div className="sd-kv"><span>Last Home Assistant report</span><strong>{when(d.last_reported)}</strong></div>
        {d.climate && <div className="sd-kv"><span>Temperature</span><strong>{tempText(d)}{isStale(d) ? " (last known)" : ""}</strong></div>}
        {d.climate && <div className="sd-kv"><span>Humidity</span><strong>{humText(d)}</strong></div>}
        {d.climate?.comfort && <div className="sd-kv"><span>Comfort</span><strong>{COMFORT_LABEL[d.climate.comfort]}</strong></div>}
        {d.leak && <div className="sd-kv"><span>Leak</span><strong className={d.leak.active ? "sd-bad" : ""}>{d.leak.active ? "WATER DETECTED" : d.leak.label}</strong></div>}
        {d.leak?.active && <div className="sd-kv"><span>Active for</span><strong>{duration(d.leak.duration_seconds)}</strong></div>}
        {d.leak && <div className="sd-kv"><span>Last leak</span><strong>{when(d.leak.last_detected_at)}</strong></div>}
        {d.contact && <div className="sd-kv"><span>State</span><strong>{d.contact.label}{d.contact.state === "open" ? ` for ${duration(d.contact.open_seconds)}` : ""}</strong></div>}
        {d.contact && <div className="sd-kv"><span>Last opened</span><strong>{when(d.contact.last_opened_at)}</strong></div>}
        {d.contact && <div className="sd-kv"><span>Last closed</span><strong>{when(d.contact.last_closed_at)}</strong></div>}
        {b && <div className="sd-kv"><span>Battery</span><strong className={batteryClass(b.status)}>{b.percent !== null ? `${Math.round(b.percent)}%` : "—"} · {b.label}</strong></div>}
        {b?.voltage != null && <div className="sd-kv"><span>Battery voltage</span><strong>{b.voltage.toFixed(3)} V</strong></div>}
        {(b?.type || b?.quantity) && <div className="sd-kv"><span>Batteries</span><strong>{[b?.quantity ? `${b.quantity} ×` : "", b?.type ?? ""].join(" ").trim()}</strong></div>}
        {d.firmware && <div className="sd-kv"><span>Firmware</span><strong>{d.firmware.installed_version ?? "—"}</strong></div>}
        {d.firmware?.update_available && <div className="sd-kv"><span>Update available</span><strong className="sd-warn">{d.firmware.latest_version}</strong></div>}
      </div>
      {d.firmware?.update_available && <p className="small muted">Firmware updates are installed in Home Assistant. RV Central never installs them.</p>}
      {d.missing_entities.length > 0 && <p className="notice small">Not in Home Assistant: {d.missing_entities.join(", ")}</p>}
      {d.climate && <ClimateHistory d={d} />}
      {(d.leak || d.contact) && <EventsList d={d} />}
      <div className="row">
        {d.identify.length > 0 && me && atLeast(me.role, "member") && (
          <button type="button" disabled={identify.isPending} onClick={() => identify.mutate(d.key)}>Identify</button>
        )}
        {onEdit && <button type="button" onClick={onEdit}>Edit device</button>}
        <span className="grow" />
        {msg && <span className="small muted">{msg}</span>}
      </div>
      <p className="small muted">"Last Home Assistant report" is when Home Assistant last heard from it. Battery sensors may report only when something changes.</p>
    </Modal>
  );
}
