import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { errorMessage, post } from "../../core/api";
import { useMe } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { useCCSettings, useControlCenterLiveSync } from "../control_center/data";
import { ago, cToF, temp } from "../control_center/format";
import { DailyBars, LineChart, type Series } from "./Charts";
import { PropaneCard } from "./PropaneCard";
import { RefillLogTile, SpareTanks } from "./Refills";
import { LEVEL_LABEL, lb, pct, usePropane, usePropaneDiagnostics, usePropaneHistory } from "./data";
import type { Range, SeriesPoint } from "./types";
import { PageHeader, SettingsButton } from "../../core/PageHeader";

const RANGES: Range[] = ["24h", "7d", "30d", "90d"];
const COLORS = ["var(--series-1)", "var(--series-2)", "var(--series-3)", "var(--series-4)"];
const MEASURE_LABEL: Record<string, string> = {
  percent: "Fill percentage", height: "Liquid height", temperature: "Temperature", battery: "Battery", quality: "Reading quality",
};

export function PropanePage() {
  useControlCenterLiveSync();
  const me = useMe().data!;
  const units = useCCSettings().data?.units ?? "imperial";
  const [params, setParams] = useSearchParams();
  const tank = params.get("tank") ?? "all";
  const [range, setRange] = useState<Range>("7d");
  const now = usePropane();
  const hist = usePropaneHistory(range);
  const diag = usePropaneDiagnostics();
  const qc = useQueryClient();
  const [msg, setMsg] = useState<string | null>(null);

  const h = hist.data;
  const tanks = h?.tanks ?? [];
  const colorOf = (key: string) => COLORS[Math.max(0, tanks.findIndex((t) => t.key === key)) % COLORS.length];
  const shown = tanks.filter((t) => tank === "all" || t.key === tank);
  const start = h ? Date.parse(h.start) : 0;
  const end = h ? Date.parse(h.end) : 1;
  const series = (field: keyof SeriesPoint, conv: (v: number) => number = (v) => v): Series[] =>
    shown.map((t) => ({
      key: t.key, name: t.location, color: colorOf(t.key),
      points: (h?.series[t.key] ?? []).filter((p) => p[field] != null).map((p) => [Date.parse(p.t), conv(p[field] as number)] as [number, number]),
    }));
  const tempSeries = series("temp_c", (c) => (units === "imperial" ? cToF(c) : c));
  const tempVals = tempSeries.flatMap((s) => s.points.map((p) => p[1]));
  const tMin = tempVals.length ? Math.floor(Math.min(...tempVals) / 10) * 10 : 0;
  const tMax = tempVals.length ? Math.ceil(Math.max(...tempVals) / 10) * 10 + (Math.min(...tempVals) === Math.max(...tempVals) ? 10 : 0) : 100;
  const gap = range === "24h" ? 30 * 60_000 : range === "7d" ? 3 * 3600_000 : 12 * 3600_000;

  const importHistory = async () => {
    setMsg(null);
    try {
      const r = await post<{ imported: Record<string, number> }>("/api/propane/import-history?days=10");
      const n = Object.values(r.imported).reduce((a, b) => a + b, 0);
      setMsg(n ? `Imported ${n} readings from Home Assistant's history.` : "Nothing new to import (history is already filled for these tanks).");
      qc.invalidateQueries({ queryKey: ["propane"] });
    } catch (err) {
      setMsg(errorMessage(err));
    }
  };

  const est = now.data?.estimate;
  return (
    <section className="pt-page">
      <PageHeader title="Propane">
        {atLeast(me.role, "admin") && <SettingsButton to="/settings/modules#propane" />}
      </PageHeader>
      <div className="pt-top">
        <PropaneCard units={units} />
        <div className="tile">
          <h3>ESTIMATED USE</h3>
          {est?.forecast_ok ? (
            <div className="cc-stats">
              <div><span className="muted small">Average use</span><strong>{est.avg_lb_per_day!.toFixed(2)} lb/day</strong></div>
              <div><span className="muted small">Days remaining</span><strong>{est.days_remaining == null ? "—" : `~${Math.round(est.days_remaining)}`}</strong></div>
            </div>
          ) : <p className="muted">{est?.reason ?? "Collecting readings…"} No forecast is shown until there is enough reliable history.</p>}
          {est?.forecast_ok && est.days_remaining == null && <p className="small notice">No days-remaining estimate while a tank has no reading.</p>}
          <p className="muted small">Estimates from the last 30 days of readings. Refills are detected and left out, and hourly medians smooth sensor noise and temperature swings. Pounds are estimated from the fill percentage and each tank's rated capacity.</p>
          {h && h.refills.length > 0 && (
            <>
              <h3>REFILLS THE SENSORS SAW IN THIS PERIOD</h3>
              <ul className="small pt-refills">
                {h.refills.map((r) => <li key={r.tank + r.at}>{new Date(r.at).toLocaleDateString()} · {r.location}: {Math.round(r.from_pct)}% → {Math.round(r.to_pct)}%</li>)}
              </ul>
            </>
          )}
        </div>
      </div>

      {now.data && (
        <div className="pt-top pt-refill-row">
          <RefillLogTile tanks={[...now.data.tanks, ...now.data.spares]} />
          <SpareTanks spares={now.data.spares} />
        </div>
      )}

      <div className="row pt-filters" role="toolbar" aria-label="History filters">
        <div className="seg">
          {["all", ...tanks.map((t) => t.key)].map((k) => (
            <button key={k} className={tank === k ? "primary" : ""} onClick={() => setParams(k === "all" ? {} : { tank: k })}>
              {k === "all" ? "Both tanks" : tanks.find((t) => t.key === k)?.location}
            </button>
          ))}
        </div>
        <span className="grow" />
        <div className="seg">
          {RANGES.map((r) => <button key={r} className={range === r ? "primary" : ""} onClick={() => setRange(r)}>{r}</button>)}
        </div>
      </div>

      {!h ? <p className="muted">{hist.isError ? errorMessage(hist.error) : "Loading history…"}</p> : (
        <div className="pt-charts">
          <div className="tile"><LineChart label="Tank level (%)" series={series("percent")} start={start} end={end} yMin={0} yMax={100} format={(v) => `${Math.round(v)}%`} gapMs={gap} /></div>
          {tank === "all" && (
            <div className="tile">
              <LineChart label={`Combined propane (lb of ${tanks.reduce((a, t) => a + t.capacity_lb, 0)})`} start={start} end={end} yMin={0}
                yMax={tanks.reduce((a, t) => a + t.capacity_lb, 0) || 60} format={(v) => `${v.toFixed(0)} lb`} gapMs={gap}
                series={[{ key: "total", name: "Total", color: "var(--series-1)", points: h.combined.map((p) => [Date.parse(p.t), p.lb]) }]} />
              <p className="muted small">Only drawn where every tank has a reading.</p>
            </div>
          )}
          <div className="tile"><DailyBars label="Estimated daily use (lb, all tanks)" days={h.daily} /></div>
          <div className="tile"><LineChart label={`Tank temperature (${units === "imperial" ? "°F" : "°C"})`} series={tempSeries} start={start} end={end} yMin={tMin} yMax={tMax} format={(v) => `${Math.round(v)}°`} gapMs={gap} /></div>
          <div className="tile"><LineChart label="Sensor battery (%)" series={series("battery")} start={start} end={end} yMin={0} yMax={100} format={(v) => `${Math.round(v)}%`} gapMs={gap} /></div>
          <div className="tile"><LineChart label="Reading quality (%)" series={series("quality")} start={start} end={end} yMin={0} yMax={100} format={(v) => `${Math.round(v)}%`} gapMs={gap} /></div>
        </div>
      )}

      <h2 className="pt-h2">Sensor diagnostics</h2>
      {now.data && (
        <div className="pt-diag-grid">
          {now.data.tanks.filter((t) => tank === "all" || t.key === tank).map((t) => {
            const d = diag.data?.tanks.find((x) => x.key === t.key);
            return (
              <div key={t.key} className="tile">
                <h3>{t.name.toUpperCase()}</h3>
                <div className="cc-stats">
                  <div><span className="muted small">Level</span><strong>{pct(t.percent)}</strong><span className="small muted">{t.percent_source === "calculated" ? "calculated from height" : t.percent_source === "last_known" ? "last known reading" : "from Home Assistant"}</span></div>
                  <div><span className="muted small">Remaining (est.)</span><strong>{lb(t.remaining_lb)}</strong></div>
                  <div><span className="muted small">Liquid height</span><strong>{t.height_in == null ? "—" : `${t.height_in.toFixed(2)} in`}</strong></div>
                  <div><span className="muted small">Temperature</span><strong>{temp(t.temp_c, units, 1)}</strong></div>
                  <div><span className="muted small">Status</span><strong className={`lvl-${t.status === "normal" ? "ok" : t.status}`}>{LEVEL_LABEL[t.status]}</strong></div>
                  <div><span className="muted small">Last report</span><strong>{t.reported_at ? ago(t.reported_at) : "—"}</strong></div>
                </div>
                {d && (
                  <>
                    <table className="pt-table small">
                      <thead><tr><th>Measure</th><th>Entity</th><th>State</th><th>Reported</th></tr></thead>
                      <tbody>
                        {d.entities.map((e) => (
                          <tr key={e.measure} className={e.entity_id && !e.available ? "notice" : ""}>
                            <td>{MEASURE_LABEL[e.measure]}</td>
                            <td><code>{e.entity_id ?? "not set"}</code>{e.entity_id && !e.found && <span className="error"> · not found</span>}</td>
                            <td>{e.state ?? "—"}{e.unit ? ` ${e.unit}` : ""}</td>
                            <td title={e.last_changed ? `Changed ${new Date(e.last_changed).toLocaleString()}` : undefined}>{e.reported_at ? ago(e.reported_at) : "—"}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    <p className="muted small">{d.samples} readings stored{d.history_since ? ` since ${new Date(d.history_since).toLocaleDateString()}` : ""}. Reading quality is the ultrasonic measurement quality, not Bluetooth signal strength.</p>
                  </>
                )}
              </div>
            );
          })}
        </div>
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
