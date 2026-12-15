import { useState } from "react";
import { LineChart } from "../propane/Charts";
import { DataBadge } from "./DataBadge";
import { useStarlink, useStarlinkHistory } from "./data";
import { countdown } from "./format";
import type { CardProps } from "./cards";

const STATE: Record<string, string> = {
  CONNECTED: "Connected", SEARCHING: "Searching", BOOTING: "Starting up", STOWED: "Stowed", OBSTRUCTED: "Obstructed",
  THERMAL_SHUTDOWN: "Too hot", NO_DOWNLINK: "No signal", NO_PINGS: "No connection",
};
const RANGES = [{ h: 1, label: "1 h" }, { h: 24, label: "24 h" }, { h: 168, label: "7 d" }];

const mbps = (v: number | null | undefined) => (v === null || v === undefined ? "—" : v >= 100 ? Math.round(v).toString() : v.toFixed(1));
const gb = (v: number | undefined) => (v === undefined ? "—" : v >= 10 ? `${Math.round(v)} GB` : `${v.toFixed(1)} GB`);

function nice(max: number): number {
  const steps = [5, 10, 20, 25, 50, 100, 150, 200, 250, 300, 400, 500, 750, 1000];
  return steps.find((s) => s >= max) ?? Math.ceil(max / 500) * 500;
}

/** Starlink: now, a download/upload chart with numbers, and the extra data the dish reports. */
export function StarlinkCard({ kiosk }: CardProps) {
  const q = useStarlink();
  const d = q.data;
  const [hours, setHours] = useState(24);
  const [more, setMore] = useState(false);
  const h = useStarlinkHistory(hours, !!d && d.status !== "unconfigured").data;
  const ok = d && (d.status === "live" || d.status === "demo" || d.status === "stale");
  const pts = h?.points ?? [];
  const end = Date.now();
  const start = end - hours * 3600_000;
  const top = nice(Math.max(10, ...pts.map((p) => Math.max(p.down_mbps ?? 0, p.up_mbps ?? 0))) * 1.1);
  const obstructed = d?.obstructed_pct ?? null;
  return (
    <section className="tile cc-card sl-card">
      <header className="cc-card-head">
        <h3>STARLINK</h3>
        {d && <DataBadge status={d.status} observedAt={d.observed_at} />}
      </header>
      {!ok ? <p className="muted cc-empty">No dish data.</p> : (
        <>
          <div className="sl-now">
            <div className={`sl-state ${d.connected ? "lvl-ok" : "lvl-warning"}`}>
              <span className="dot" aria-hidden="true" />{STATE[d.state ?? ""] ?? d.state ?? "Unknown"}
            </div>
            <div className="sl-speed"><span className="sl-sw down" aria-hidden="true" /><span className="muted small">Down</span>
              <strong>{mbps(d.down_mbps)}</strong><span className="muted small">Mbps</span></div>
            <div className="sl-speed"><span className="sl-sw up" aria-hidden="true" /><span className="muted small">Up</span>
              <strong>{mbps(d.up_mbps)}</strong><span className="muted small">Mbps</span></div>
            <div className="sl-speed"><span className="muted small">Latency</span>
              <strong>{d.latency_ms ?? "—"}</strong><span className="muted small">ms</span></div>
          </div>
          <div className="row sl-range" role="group" aria-label="Chart period">
            <span className="muted small grow">Traffic through the dish</span>
            {RANGES.map((r) => (
              <button key={r.h} className={`chip ${hours === r.h ? "on" : ""}`} aria-pressed={hours === r.h} onClick={() => setHours(r.h)}>{r.label}</button>
            ))}
          </div>
          <LineChart label="" height={kiosk ? 130 : 150} start={start} end={end} yMin={0} yMax={top}
            gapMs={Math.max(5 * 60_000, (h?.bucket_seconds ?? 60) * 3000)}
            format={(v) => `${Math.round(v)}`}
            series={[
              { key: "down", name: "Down Mbps", color: "var(--series-1)", points: pts.filter((p) => p.down_mbps !== undefined).map((p) => [Date.parse(p.t), p.down_mbps!]) },
              { key: "up", name: "Up Mbps", color: "var(--series-2)", points: pts.filter((p) => p.up_mbps !== undefined).map((p) => [Date.parse(p.t), p.up_mbps!]) },
            ]} />
          <div className="sl-stats">
            <div><span className="muted small">Avg down</span><strong>{mbps(h?.summary.down?.avg)}<small> Mbps</small></strong></div>
            <div><span className="muted small">Peak down</span><strong>{mbps(h?.summary.peak_down)}<small> Mbps</small></strong></div>
            <div><span className="muted small">Avg latency</span><strong>{h?.summary.latency ? Math.round(h.summary.latency.avg) : "—"}<small> ms</small></strong></div>
            <div><span className="muted small">Data today</span><strong>{gb(h?.usage?.download && h.usage.download.day_gb + (h.usage.upload?.day_gb ?? 0))}</strong></div>
            <div><span className="muted small">Obstructed</span><strong className={(obstructed ?? 0) >= 5 ? "lvl-warning" : ""}>{obstructed ?? "—"}%</strong></div>
            <div><span className="muted small">Power draw</span><strong>{d.power_w ?? "—"}<small> W</small></strong></div>
          </div>
          {(d.alerts ?? []).length > 0 && (
            <div className="cc-alert sev-warning small">{(d.alerts ?? []).map((a) => a.replace(/_/g, " ")).join(", ")}</div>
          )}
          {d.update_pending && <p className="muted small">Firmware update waiting for a reboot.</p>}
          {!kiosk && (
            <>
              <button className="linkish small" aria-expanded={more} onClick={() => setMore(!more)}>{more ? "Less" : "More dish details"}</button>
              {more && (
                <dl className="sl-more small">
                  <dt>Uptime</dt><dd>{d.uptime_s ? countdown(d.uptime_s) : "—"}</dd>
                  <dt>Ping drop</dt><dd>{d.drop_rate === null || d.drop_rate === undefined ? "—" : `${(d.drop_rate * 100).toFixed(1)}%`}</dd>
                  <dt>Data last 7 days</dt><dd>{gb(h?.usage?.download && h.usage.download.week_gb + (h.usage.upload?.week_gb ?? 0))}</dd>
                  <dt>Pointing</dt><dd>{d.azimuth_deg != null ? `${d.azimuth_deg}° azimuth, ${d.elevation_deg}° up` : "—"}</dd>
                  <dt>Signal</dt><dd>{d.snr_ok === false ? "Below noise floor" : d.snr_ok ? "Good" : "—"}</dd>
                  <dt>Obstructed now</dt><dd>{d.currently_obstructed ? "Yes" : "No"}</dd>
                  <dt>GPS</dt><dd>{d.gps_ready ? `Ready, ${d.gps_sats ?? "?"} satellites` : d.gps_sats != null ? `${d.gps_sats} satellites` : "—"}</dd>
                  <dt>Hardware</dt><dd>{d.hardware_version ?? "—"}</dd>
                  <dt>Firmware</dt><dd className="sl-fw">{d.software_version ?? "—"}</dd>
                </dl>
              )}
            </>
          )}
        </>
      )}
    </section>
  );
}
