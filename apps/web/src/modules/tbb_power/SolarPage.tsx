import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { errorMessage, post } from "../../core/api";
import { useMe } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { useControlCenterLiveSync } from "../control_center/data";
import { LineChart } from "../propane/Charts";
import { SolarCard, Stat, Value, useNow } from "./SolarCard";
import { CONNECTION_LABEL, DEVICE_LABEL, MEASURE_LABEL, badgeClass, fmt, since, useTBB, useTBBHistory, yBounds } from "./data";
import type { Range } from "./types";

const RANGES: Range[] = ["6h", "24h", "7d", "30d"];
const RANGE_MS: Record<Range, number> = { "6h": 6 * 3600_000, "24h": 86400_000, "7d": 7 * 86400_000, "30d": 30 * 86400_000 };
const CHARTS: { key: string; title: string; color: string; fromZero: boolean }[] = [
  { key: "output_power", title: "Solar production", color: "var(--series-4)", fromZero: true },
  { key: "pv_voltage", title: "PV voltage", color: "var(--series-2)", fromZero: false },
  { key: "battery_voltage", title: "Battery voltage", color: "var(--series-1)", fromZero: false },
  { key: "charging_current", title: "Charging current", color: "var(--series-3)", fromZero: true },
];

export function SolarPage() {
  useControlCenterLiveSync();
  const me = useMe().data!;
  const now = useNow(1000);
  const [params, setParams] = useSearchParams();
  const [range, setRange] = useState<Range>("24h");
  const cur = useTBB();
  const devices = cur.data?.devices ?? [];
  const d = devices.find((x) => x.key === params.get("device")) ?? devices[0];
  const hist = useTBBHistory(d?.key, range);
  const qc = useQueryClient();
  const [msg, setMsg] = useState<string | null>(null);
  const conn = cur.data?.connection;

  const importHistory = async () => {
    setMsg(null);
    try {
      const r = await post<{ imported: Record<string, number> }>("/api/tbb/import-history?days=10");
      const n = Object.values(r.imported).reduce((a, b) => a + b, 0);
      setMsg(n ? `Imported ${n} samples from Home Assistant's history.` : "Nothing new to import (history was already imported).");
      qc.invalidateQueries({ queryKey: ["tbb"] });
    } catch (err) {
      setMsg(errorMessage(err));
    }
  };

  const h = hist.data;
  const start = h ? Date.parse(h.start) : now - RANGE_MS[range];
  const end = h ? Date.parse(h.end) : now;
  // Break lines over gaps: a few samples or buckets without data is "no data", not a slope.
  const gap = Math.max(RANGE_MS[range] / 240 * 2.5, (h?.sample_seconds ?? 60) * 3000);

  return (
    <section className="pt-page tbb-page">
      <div className="row">
        <h1 className="grow">Solar</h1>
        {atLeast(me.role, "admin") && <Link to="/settings/modules#tbb_power">Settings</Link>}
      </div>
      {devices.length > 1 && (
        <div className="seg" role="tablist" aria-label="Device">
          {devices.map((x) => (
            <button key={x.key} className={x.key === d?.key ? "primary" : ""} onClick={() => setParams({ device: x.key })}>{x.name}</button>
          ))}
        </div>
      )}
      <div className="pt-top">
        <SolarCard units="imperial" />
        <div className="tile">
          <h3>CONNECTION</h3>
          {conn && (
            <div className="cc-stats">
              <div><span className="muted small">Home Assistant</span><strong className={conn.state === "connected" ? "good" : "notice"}>{CONNECTION_LABEL[conn.state]}</strong></div>
              <div><span className="muted small">Last successful update</span><strong title={conn.last_success_at ? new Date(conn.last_success_at).toLocaleString() : undefined}>{since(conn.last_success_at, now)}</strong></div>
              {d && <div><span className="muted small">Device</span><strong className={`tbb-${d.status}`}>{DEVICE_LABEL[d.status]}</strong></div>}
              {d && <div><span className="muted small">Newest reading</span><strong>{since(d.last_update, now)}</strong></div>}
            </div>
          )}
          {conn?.last_error && conn.state !== "connected" && <p className="small error">{conn.last_error}</p>}
          <p className="muted small">Read from Home Assistant every {conn?.fast_poll_seconds ?? 5} s. Readings older than {cur.data?.stale_seconds ?? 60} s are marked stale. Monitoring only: nothing is ever sent to the charger.</p>
          {d && (
            <>
              <h3>{d.name.toUpperCase()}{d.model ? ` · ${d.model}` : ""}</h3>
              <div className="cc-stats">
                <Stat d={d} k="rated_battery_voltage" />
                <Stat d={d} k="max_charge_current" />
                <Stat d={d} k="internal_temperature" />
              </div>
            </>
          )}
        </div>
      </div>

      <div className="row pt-filters" role="toolbar" aria-label="History range">
        <h2 className="grow pt-h2">History</h2>
        <div className="seg">
          {RANGES.map((r) => <button key={r} className={range === r ? "primary" : ""} onClick={() => setRange(r)}>{r}</button>)}
        </div>
      </div>
      {!d ? null : !h ? <p className="muted">{hist.isError ? errorMessage(hist.error) : "Loading history…"}</p> : (
        <div className="pt-charts">
          {CHARTS.filter((c) => h.series[c.key]).map((c) => {
            const s = h.series[c.key];
            const pts = s.points.map((p) => [Date.parse(p.t), p.avg] as [number, number]);
            const [lo, hi] = yBounds(pts.map((p) => p[1]), c.fromZero);
            const digits = s.decimals ?? 1;
            return (
              <div key={c.key} className="tile">
                <LineChart label={`${c.title}${s.unit ? ` (${s.unit})` : ""}`} start={start} end={end} yMin={lo} yMax={hi} gapMs={gap}
                  format={(v) => fmt(v, Math.min(digits, hi - lo < 5 ? 2 : hi - lo < 50 ? 1 : 0), null)}
                  series={[{ key: c.key, name: s.label, color: c.color, points: pts }]} />
              </div>
            );
          })}
        </div>
      )}
      {h && <p className="muted small">{h.samples} samples in this period, one every {h.sample_seconds} s. Gaps mean there was no current reading.</p>}

      {d && (
        <>
          <h2 className="pt-h2">Home Assistant entities</h2>
          <div className="tile">
            <table className="pt-table small">
              <thead><tr><th>Measurement</th><th className="tbb-entity">Entity</th><th>Value</th><th>Status</th><th>Reported</th></tr></thead>
              <tbody>
                {d.measures.map((m) => (
                  <tr key={m.key} className={m.status === "ok" ? "" : "notice"}>
                    <td title={m.entity_id ?? undefined}>{m.label}</td>
                    <td className="tbb-entity"><code>{m.entity_id ?? "not set"}</code></td>
                    <td><Value m={m} />{m.status === "unavailable" && m.state ? <span className="muted"> ({m.state})</span> : null}</td>
                    <td>{MEASURE_LABEL[m.status]}</td>
                    <td title={m.reported_at ? new Date(m.reported_at).toLocaleString() : undefined}>{m.reported_at ? since(m.reported_at, now) : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="muted small">Units come from each entity in Home Assistant. Device status: <span className={`badge ${badgeClass(d.status)}`}>{DEVICE_LABEL[d.status]}</span></p>
          </div>
        </>
      )}
      {atLeast(me.role, "admin") && (
        <div className="row">
          <button onClick={importHistory}>Import history from Home Assistant</button>
          {msg && <span className="small">{msg}</span>}
        </div>
      )}
    </section>
  );
}
