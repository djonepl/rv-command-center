import { useEffect } from "react";
import { ago } from "../control_center/format";
import { armedLabel, batteryLabel, captureLabel, captureTone, connectivityLabel, fullTime, imageAge, imageUrl, tempLabel, wifiLabel } from "./data";
import type { CameraNow, CamerasNow } from "./types";

/** The stored snapshot at its own aspect ratio (widescreen or square). Tap to enlarge. */
export function Snapshot({ c, onOpen, small = false }: { c: CameraNow; onOpen?: () => void; small?: boolean }) {
  const ratio = c.image.width && c.image.height ? `${c.image.width} / ${c.image.height}` : "16 / 9";
  const pending = c.capture.pending;
  return (
    <button type="button" className={`cam-shot ${small ? "cam-shot-small" : ""} ${c.image.width && c.image.height && c.image.width <= c.image.height * 1.1 ? "cam-square" : ""}`} style={{ aspectRatio: ratio }} onClick={onOpen}
      disabled={!c.image.available || !onOpen} aria-label={c.image.available ? `Enlarge ${c.name} snapshot` : `${c.name}: no image yet`}>
      {c.image.available ? <img src={imageUrl(c)} alt={`${c.name} snapshot`} loading="lazy" draggable={false} /> : <span className="muted small">No image yet</span>}
      {pending && <span className="cam-pending"><span className="spinner" aria-hidden="true" /> Capturing…</span>}
    </button>
  );
}

/** "Taken 12 min ago" from the camera's own thumbnail time, or "Received …" when only the arrival time is known.
 *  Never from a download or a Home Assistant update. */
export function ShotAge({ c, now }: { c: CameraNow; now: number }) {
  if (!c.image.available) return null;
  const at = c.image.taken_at;
  const title = !at ? "Blink did not report when this picture was taken."
    : c.image.time_source === "received" ? `New image received ${fullTime(at)}. Blink did not report a new capture time.`
      : `Taken ${fullTime(at)}`;
  return <span className="small muted" title={title}>{imageAge(c, ago, now)}</span>;
}

function Fact({ label, value, warn = false, title }: { label: string; value: string; warn?: boolean; title?: string }) {
  return (
    <div className={`cam-fact ${warn ? "cam-warn" : ""}`} title={title}>
      <span className="muted small">{label}</span>
      <strong>{value}</strong>
    </div>
  );
}

export function Details({ c }: { c: CameraNow }) {
  const d = c.diagnostics;
  const rows: [string, string][] = [
    [c.image.time_source === "received" ? "Picture received (no new thumbnail time)" : "Picture taken (thumbnail time)", fullTime(c.image.taken_at)],
    ["Thumbnail time reported with it", fullTime(c.image.thumbnail_at)],
    ["Newest thumbnail Blink reports", fullTime(c.thumbnail_at)],
    ["Image last downloaded", fullTime(c.image.retrieved_at)],
    ["Image last changed", fullTime(c.image.changed_at)],
    ["Home Assistant last updated", fullTime(c.metadata_updated_at)],
    ["Last snapshot request", c.capture.requested_at ? `${fullTime(c.capture.requested_at)}${c.capture.status ? ` · ${captureLabel(c)}` : ""}` : "—"],
    ["Request answer", c.capture.detail ?? "—"],
    ["Last confirmed capture", fullTime(c.capture.confirmed_at)],
    ["Image revision", c.image.version ?? "—"],
    ["Image size", c.image.width ? `${c.image.width} × ${c.image.height}` : "—"],
    ["Battery voltage (raw)", d.battery_voltage_raw === null ? "Unavailable" : `${d.battery_voltage_raw} (scale not verified)`],
    ["Battery level (raw)", d.battery_level_raw === null ? "Unavailable" : `${d.battery_level_raw} (not a percentage)`],
    ["Temperature calibrated (raw)", d.temperature_calibrated === null ? "Unavailable" : String(d.temperature_calibrated)],
    ["Firmware", d.firmware ?? "—"],
    ["Sync Module", d.sync_module ?? "—"],
    ["Last recording", d.last_record ?? "—"],
    ["Recent clips", d.recent_clips === null ? "—" : String(d.recent_clips)],
    ["Home Assistant entity", `${d.entity_id} (${d.ha_state ?? "missing"})`],
  ];
  if (c.image.last_error) rows.push(["Last image error", `${c.image.last_error} (${fullTime(c.image.last_error_at)})`]);
  return (
    <details className="cam-details">
      <summary>Advanced details</summary>
      <dl>{rows.map(([k, v]) => <div key={k}><dt className="muted small">{k}</dt><dd className="small">{v}</dd></div>)}</dl>
    </details>
  );
}

export function CameraTile({ c, imperial, now, onOpen, onCapture, capturing }: {
  c: CameraNow; imperial: boolean; now: number; onOpen: () => void; onCapture: () => void; capturing: boolean;
}) {
  const msg = captureLabel(c);
  const wait = c.capture.retry_after;
  return (
    <section id={`cam-${c.key}`} className={`tile cam-tile ${c.battery_low ? "cam-low" : ""} ${c.available ? "" : "cam-na"}`}>
      <header className="row cam-tile-head">
        <h2 className="grow">{c.name}</h2>
        {c.battery_low && <span className="badge cam-badge-low">Low battery</span>}
        {!c.available && <span className="badge ds-offline">{c.present ? "Unavailable" : "Not in Home Assistant"}</span>}
      </header>
      <Snapshot c={c} onOpen={onOpen} />
      <div className="row cam-age"><ShotAge c={c} now={now} /></div>
      <div className="cam-facts">
        <Fact label="Battery" value={batteryLabel(c)} warn={c.battery_low} title="Blink's own battery status. No percentage is calculated." />
        {c.wifi_strength !== null && <Fact label="Wi-Fi" value={wifiLabel(c.wifi_strength)} />}
        {c.sync_signal_strength !== null && <Fact label="Sync signal" value={String(c.sync_signal_strength)} title="Signal to the Sync Module, as Blink reports it." />}
        {c.wifi_strength === null && c.sync_signal_strength === null && <Fact label="Signal" value="Unavailable" />}
        <Fact label="Temperature" value={tempLabel(c, imperial)} />
        <Fact label="Motion detection" value={c.motion_enabled === null ? "Unavailable" : c.motion_enabled ? "On" : "Off"} />
        {c.motion_detected && <Fact label="Motion" value="Detected" warn />}
      </div>
      <div className="row cam-actions">
        <button type="button" className="primary" onClick={onCapture} disabled={!c.capture.can_capture || capturing || c.capture.pending}
          title={c.capture.blocked_reason ?? (wait ? `Wait ${wait} s` : "Ask the camera for a new picture. Uses some battery.")}>
          {c.capture.pending ? "Capturing…" : wait ? `Capture (${wait} s)` : "Capture"}
        </button>
        {msg && <span className={`small grow ${captureTone(c)}`} role="status">{msg}</span>}
      </div>
      <Details c={c} />
    </section>
  );
}

/** The enlarged snapshot. Escape or tapping outside closes it. */
export function Viewer({ c, now, onClose }: { c: CameraNow; now: number; onClose: () => void }) {
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [onClose]);
  return (
    <div className="cam-viewer" role="dialog" aria-modal="true" aria-label={`${c.name} snapshot`} onClick={onClose}>
      <figure onClick={(e) => e.stopPropagation()}>
        <img src={imageUrl(c)} alt={`${c.name} snapshot`} style={{ aspectRatio: c.image.width && c.image.height ? `${c.image.width} / ${c.image.height}` : undefined }} />
        <figcaption className="row">
          <strong>{c.name}</strong>
          <span className="grow small">{imageAge(c, ago, now)}{c.image.taken_at ? ` · ${fullTime(c.image.taken_at)}` : ""}</span>
          <button type="button" onClick={onClose} aria-label="Close">×</button>
        </figcaption>
      </figure>
    </div>
  );
}

/** Sync Module: connectivity and armed state shown apart. */
export function SyncHeader({ data }: { data: CamerasNow }) {
  const s = data.sync_module;
  if (!s.configured) return null;
  const online = s.connectivity === "online";
  return (
    <div className="tile cam-sync row">
      <div className="grow">
        <strong>{s.name ?? "Sync Module"}</strong>
        <div className="muted small">Blink Sync Module{s.firmware ? ` · firmware ${s.firmware}` : ""}{s.local_storage !== null ? ` · local storage ${s.local_storage ? "on" : "off"}` : ""}</div>
      </div>
      <span className={`badge ${online ? "ds-live" : s.connectivity === "unknown" ? "" : "ds-offline"}`} title="Sync Module connectivity">{connectivityLabel(s)}</span>
      <span className={`badge cam-armed ${s.armed ? "cam-is-armed" : ""}`} title="Security system state (read only here)">{armedLabel(s.armed)}</span>
    </div>
  );
}

