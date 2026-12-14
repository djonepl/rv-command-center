import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { CompassVoltage } from "../compass/Voltage";
import type { CardProps } from "../control_center/cards";
import { CONNECTION_LABEL, DEVICE_LABEL, MEASURE_LABEL, badgeClass, commAge, fmtMeasure, measureOf, since, useTBB } from "./data";
import type { DeviceNow, MeasureNow, TBBNow } from "./types";

export const PAGE = "/tbb-power";

/** Re-render every few seconds so "8 s ago" keeps counting between updates. */
export function useNow(ms = 5000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(t);
  }, [ms]);
  return now;
}

/** One value. Stale values stay visible but dimmed; unavailable ones are a dash with the reason. */
export function Value({ m, big = false }: { m: MeasureNow | undefined; big?: boolean }) {
  const cls = `${big ? "cc-big" : ""} tbb-v tbb-${m?.status ?? "not_configured"}`;
  const title = m ? `${MEASURE_LABEL[m.status]}${m.entity_id ? ` · ${m.entity_id}` : ""}${m.status === "unavailable" && m.state ? ` (${m.state})` : ""}` : undefined;
  return <strong className={cls} title={title}>{fmtMeasure(m)}</strong>;
}

export function Stat({ d, k, label }: { d: DeviceNow; k: string; label?: string }) {
  const m = measureOf(d, k);
  if (!m || m.status === "not_configured") return null;
  return <div><span className="muted small">{label ?? m.label}</span><Value m={m} /></div>;
}

/** Charging current as a share of the controller's maximum charge current (both from Home Assistant). */
function ChargeBar({ d }: { d: DeviceNow }) {
  const cur = measureOf(d, "charging_current");
  const max = measureOf(d, "max_charge_current");
  if (typeof cur?.value !== "number" || typeof max?.value !== "number" || max.value <= 0 || cur.unit !== max.unit) return null;
  const pct = Math.max(0, Math.min(100, (cur.value / max.value) * 100));
  return (
    <div className="tbb-charge" title={`${fmtMeasure(cur)} of ${fmtMeasure(max)} maximum charge current`}>
      <div className={`bar ${cur.status === "ok" ? "" : "tbb-bar-stale"}`}><i style={{ width: `${pct}%` }} /></div>
      <span className="muted small">{Math.round(pct)}% of {fmtMeasure(max)} max</span>
    </div>
  );
}

/** "Communication 3 s ago", or why there is none. Home Assistant problems are shown apart from the device's. */
export function CommLine({ d, conn, now }: { d: DeviceNow; conn: TBBNow["connection"]; now: number }) {
  if (conn.state !== "connected") {
    return (
      <p className="small notice tbb-fresh">
        {CONNECTION_LABEL[conn.state]}{conn.last_success_at ? ` · last update ${since(conn.last_success_at, now)}` : ""}
      </p>
    );
  }
  const age = commAge(d, now);
  const fails = d.communication.consecutive_failures;
  if (d.communication.source === "report_time") return <p className="muted small tbb-fresh">Updated {since(d.last_update, now)}</p>;
  return (
    <p className={`small tbb-fresh ${d.status === "online" ? "muted" : "notice"}`}>
      {age === null ? "No valid communication from the device" : `Communication ${since(new Date(now - age * 1000).toISOString(), now)}`}
      {typeof fails === "number" && fails > 0 ? ` · ${fails} failed in a row` : ""}
    </p>
  );
}

/** The six communication diagnostics, collapsed by default. Failure counters are history, not status. */
export function Diagnostics({ d, now, open = false }: { d: DeviceNow; now: number; open?: boolean }) {
  const diag = d.measures.filter((m) => m.role === "diagnostic" && m.status !== "not_configured");
  if (diag.length === 0) return null;
  const age = commAge(d, now);
  const row = (label: ReactNode, value: ReactNode, title?: string) => (
    <div key={String(label)} title={title}><span className="muted small">{label}</span><strong className="tbb-v">{value}</strong></div>
  );
  return (
    <details className="tbb-diag" open={open} onClick={(e) => e.stopPropagation()}>
      <summary className="small">Communication diagnostics</summary>
      <div className="cc-stats">
        {diag.map((m) => {
          if (m.key === "last_successful_communication") {
            return row("Last successful communication",
              m.value === null ? <span className={`tbb-${m.status}`}>{MEASURE_LABEL[m.status]}</span> : `${since(new Date(now - (age ?? 0) * 1000).toISOString(), now)}`,
              m.value ? new Date(String(m.value)).toLocaleString() : m.state ?? undefined);
          }
          return row(m.label, <Value m={m} />, m.entity_id ?? undefined);
        })}
      </div>
      <p className="muted small">Signal strength is measured when the Bluetooth session connects, not live. Total failures and reconnects are history and do not mean the device is offline now.</p>
    </details>
  );
}

function DeviceCard({ kind, title, empty, body }: {
  kind: string; title: string; empty: string; body: (d: DeviceNow, q: TBBNow, now: number) => ReactNode;
}) {
  const q = useTBB();
  const now = useNow();
  const list = (q.data?.devices ?? []).filter((d) => d.kind === kind);
  return (
    <section className="tile cc-card tbb-card">
      <header className="cc-card-head">
        <h3><Link to={list.length === 1 ? `${PAGE}?device=${list[0].key}` : PAGE}>{title.toUpperCase()}</Link></h3>
        {list.length === 1 && <span className={`badge ${badgeClass(list[0].status)}`}>{DEVICE_LABEL[list[0].status]}</span>}
      </header>
      {!q.data ? <p className="muted cc-empty">{q.isError ? `${title} unavailable.` : "Loading…"}</p>
        : list.length === 0 ? <p className="muted cc-empty">{empty}</p>
        : list.map((d) => (
          <div key={d.key} className="tbb-device">
            {list.length > 1 && (
              <div className="row"><strong className="grow">{d.name}</strong><span className={`badge ${badgeClass(d.status)}`}>{DEVICE_LABEL[d.status]}</span></div>
            )}
            <Link to={`${PAGE}?device=${d.key}`} className="tbb-device-link">{body(d, q.data!, now)}</Link>
            <CommLine d={d} conn={q.data!.connection} now={now} />
            <Diagnostics d={d} now={now} />
          </div>
        ))}
    </section>
  );
}

/** Dashboard and wall display card for each TBB solar charger. */
export function SolarCard(_: CardProps) {
  return (
    <DeviceCard kind="solar_charger" title="Solar charger" empty="No solar charger set up. An admin can add it under Modules › TBB Power."
      body={(d) => (
        <>
          <div className="row tbb-hero"><span className="muted small grow">Solar output</span><Value m={measureOf(d, "output_power")} big /></div>
          <ChargeBar d={d} />
          <div className="cc-stats">
            <Stat d={d} k="pv_voltage" label="PV" />
            <Stat d={d} k="battery_voltage" label="Battery" />
            <Stat d={d} k="charging_current" label="Charging" />
            <Stat d={d} k="internal_temperature" label="Temp" />
          </div>
          <CompassVoltage />
        </>
      )} />
  );
}

/** Dashboard and wall display card for each TBB inverter. Only what the integration provides: no output power or mode yet. */
export function InverterCard(_: CardProps) {
  return (
    <DeviceCard kind="inverter" title="Inverter" empty="No inverter set up. An admin can add it under Modules › TBB Power."
      body={(d) => (
        <>
          <div className="tbb-ac">
            <span className="muted small">AC input</span>
            <Value m={measureOf(d, "ac_input_voltage")} />
            <Value m={measureOf(d, "ac_input_frequency")} />
            <span className="muted small">AC output</span>
            <Value m={measureOf(d, "ac_output_voltage")} />
            <Value m={measureOf(d, "ac_output_frequency")} />
            <span className="muted small">Battery</span>
            <Value m={measureOf(d, "battery_voltage")} />
            <span />
          </div>
          {d.rated_power_w != null && (
            <p className="muted small">{d.model || "Inverter"} · {d.rated_power_w.toLocaleString()} W nominal capacity</p>
          )}
        </>
      )} />
  );
}
