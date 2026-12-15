import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { errorMessage, post } from "../../core/api";
import { useMe } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { useControlCenterLiveSync } from "../control_center/data";
import { LineChart } from "../propane/Charts";
import { Diagnostics, InverterCard, SolarCard, Stat, Value, useNow } from "./cards";
import { CONNECTION_LABEL, DEVICE_LABEL, MEASURE_LABEL, badgeClass, commAge, fmt, since, useTBB, useTBBHistory, yBounds } from "./data";
import type { Range } from "./types";
import { PageHeader, SettingsButton } from "../../core/PageHeader";

const RANGES: Range[] = ["6h", "24h", "7d", "30d"];
const RANGE_MS: Record<Range, number> = { "6h": 6 * 3600_000, "24h": 86400_000, "7d": 7 * 86400_000, "30d": 30 * 86400_000 };
const COLORS = ["var(--series-4)", "var(--series-2)", "var(--series-1)", "var(--series-3)"];
/** Power and current charts start at 0; voltages and frequencies get a tight band around the data. */
const FROM_ZERO = new Set(["W", "kW", "A"]);
const CARDS: Record<string, typeof SolarCard> = { solar_charger: SolarCard, inverter: InverterCard };

/** TBB devices: live values, communication, ratings, history and the mapped entities. */
export function TbbPowerPage() {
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
  const th = cur.data?.thresholds;
  const Card = d ? CARDS[d.kind] : undefined;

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

  const h = hist.data?.device === d?.key ? hist.data : undefined;
  const start = h ? Date.parse(h.start) : now - RANGE_MS[range];
  const end = h ? Date.parse(h.end) : now;
  // Break lines over gaps: a few samples or buckets without data is "no data", not a slope.
  const gap = Math.max((RANGE_MS[range] / 240) * 2.5, (h?.sample_seconds ?? 60) * 3000);

  return (
    <section className="pt-page tbb-page">
      <PageHeader title="Solar & inverter">
        {atLeast(me.role, "admin") && <SettingsButton to="/settings/modules#tbb_power" />}
      </PageHeader>
      {devices.length > 1 && (
        <div className="seg tbb-tabs" role="tablist" aria-label="Device">
          {devices.map((x) => (
            <button key={x.key} role="tab" aria-selected={x.key === d?.key} className={x.key === d?.key ? "primary" : ""} onClick={() => setParams({ device: x.key })}>
              {x.name} <span className={`tbb-dot tbb-${x.status}`} aria-label={DEVICE_LABEL[x.status]} />
            </button>
          ))}
        </div>
      )}
      {d && conn && (
        <div className="pt-top">
          {Card ? <Card units="imperial" /> : <div className="tile"><h3>{d.name.toUpperCase()}</h3></div>}
          <div className="tile">
            <h3>CONNECTION</h3>
            <div className="cc-stats">
              <div><span className="muted small">Home Assistant</span><strong className={conn.state === "connected" ? "good" : "notice"}>{CONNECTION_LABEL[conn.state]}</strong></div>
              <div><span className="muted small">Last successful update</span><strong title={conn.last_success_at ? new Date(conn.last_success_at).toLocaleString() : undefined}>{since(conn.last_success_at, now)}</strong></div>
              <div><span className="muted small">{d.name}</span><strong className={`tbb-${d.status}`}>{DEVICE_LABEL[d.status]}</strong></div>
              <div>
                <span className="muted small">{d.communication.source === "integration" ? "Last communication" : "Newest reading"}</span>
                <strong>{d.communication.source === "integration" ? (commAge(d, now) === null ? "—" : since(new Date(now - commAge(d, now)! * 1000).toISOString(), now)) : since(d.last_update, now)}</strong>
              </div>
            </div>
            {conn.last_error && conn.state !== "connected" && <p className="small error">{conn.last_error}</p>}
            <p className="muted small">
              {d.communication.source === "integration"
                ? `Online when the device communicated within ${th?.online_within_seconds ?? 15} s, degraded up to ${th?.stale_after_seconds ?? 45} s or while communication fails, stale after that.`
                : `This device has no communication entity, so a reading older than ${th?.fallback_stale_seconds ?? 60} s is marked stale.`}
              {" "}Read from Home Assistant every {conn.fast_poll_seconds} s. Monitoring only: nothing is ever sent to the devices.
            </p>
            <h3>{d.name.toUpperCase()}{d.model ? ` · ${d.model}` : ""}</h3>
            <div className="cc-stats">
              {d.measures.filter((m) => m.role === "rating").map((m) => <Stat key={m.key} d={d} k={m.key} />)}
              {d.rated_power_w != null && <div><span className="muted small">Nominal capacity</span><strong>{d.rated_power_w.toLocaleString()} W</strong></div>}
              <Stat d={d} k="internal_temperature" />
            </div>
            <Diagnostics d={d} now={now} open />
          </div>
        </div>
      )}

      <div className="row pt-filters" role="toolbar" aria-label="History range">
        <h2 className="grow pt-h2">History{d && devices.length > 1 ? `: ${d.name}` : ""}</h2>
        <div className="seg">
          {RANGES.map((r) => <button key={r} className={range === r ? "primary" : ""} onClick={() => setRange(r)}>{r}</button>)}
        </div>
      </div>
      {!d ? null : !h ? <p className="muted">{hist.isError ? errorMessage(hist.error) : "Loading history…"}</p> : (
        <>
          <div className="pt-charts">
            {Object.entries(h.series).map(([key, s], i) => {
              const pts = s.points.map((p) => [Date.parse(p.t), p.avg] as [number, number]);
              const [lo, hi] = yBounds(pts.map((p) => p[1]), FROM_ZERO.has(s.unit ?? ""));
              const digits = Math.min(s.decimals ?? 1, hi - lo < 2 ? 2 : hi - lo < 50 ? 1 : 0);
              return (
                <div key={key} className="tile">
                  <LineChart label={`${s.label}${s.unit ? ` (${s.unit})` : ""}`} start={start} end={end} yMin={lo} yMax={hi} gapMs={gap}
                    format={(v) => fmt(v, digits, null)} series={[{ key, name: s.label, color: COLORS[i % COLORS.length], points: pts }]} />
                </div>
              );
            })}
          </div>
          <p className="muted small">{h.samples} samples in this period, one every {h.sample_seconds} s while the device communicates. Gaps mean there was no current reading.</p>
        </>
      )}

      {d && (
        <>
          <h2 className="pt-h2">Home Assistant entities</h2>
          <div className="tile">
            <table className="pt-table small">
              <thead><tr><th>Measurement</th><th className="tbb-entity">Entity</th><th>Value</th><th>Status</th></tr></thead>
              <tbody>
                {d.measures.map((m) => (
                  <tr key={m.key} className={m.status === "ok" ? "" : "notice"}>
                    <td title={m.entity_id ?? undefined}>{m.label}</td>
                    <td className="tbb-entity"><code>{m.entity_id ?? "not set"}</code></td>
                    <td><Value m={m} />{m.status === "unavailable" && m.state ? <span className="muted"> ({m.state})</span> : null}</td>
                    <td className="nowrap">{MEASURE_LABEL[m.status]}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="muted small">Units come from each entity in Home Assistant. A value that does not change is still current while the device communicates. Device status: <span className={`badge ${badgeClass(d.status)}`}>{DEVICE_LABEL[d.status]}</span></p>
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
