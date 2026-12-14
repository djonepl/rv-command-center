import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import type { CardProps } from "../control_center/cards";
import { CONNECTION_LABEL, DEVICE_LABEL, MEASURE_LABEL, badgeClass, fmtMeasure, measureOf, since, useTBB } from "./data";
import type { DeviceNow, MeasureNow, TBBNow } from "./types";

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
export function ChargeBar({ d }: { d: DeviceNow }) {
  const cur = measureOf(d, "charging_current");
  const max = measureOf(d, "max_charge_current");
  if (cur?.value == null || max?.value == null || max.value <= 0 || cur.unit !== max.unit) return null;
  const pct = Math.max(0, Math.min(100, (cur.value / max.value) * 100));
  return (
    <div className="tbb-charge" title={`${fmtMeasure(cur)} of ${fmtMeasure(max)} maximum charge current`}>
      <div className={`bar ${cur.status === "ok" ? "" : "tbb-bar-stale"}`}><i style={{ width: `${pct}%` }} /></div>
      <span className="muted small">{Math.round(pct)}% of {fmtMeasure(max)} max</span>
    </div>
  );
}

export function Freshness({ d, conn, now }: { d: DeviceNow; conn: TBBNow["connection"]; now: number }) {
  if (conn.state !== "connected") {
    return (
      <p className="small notice tbb-fresh">
        {CONNECTION_LABEL[conn.state]}
        {conn.last_success_at ? ` · last update ${since(conn.last_success_at, now)}` : ""}
      </p>
    );
  }
  return <p className="muted small tbb-fresh">Updated {since(d.last_update, now)}</p>;
}

/** Dashboard and wall display card for each TBB solar charger. */
export function SolarCard(_: CardProps) {
  const q = useTBB();
  const now = useNow();
  const chargers = (q.data?.devices ?? []).filter((d) => d.kind === "solar_charger");
  return (
    <section className="tile cc-card tbb-card">
      <header className="cc-card-head">
        <h3><Link to="/solar">SOLAR CHARGER</Link></h3>
        {chargers.length === 1 && <span className={`badge ${badgeClass(chargers[0].status)}`}>{DEVICE_LABEL[chargers[0].status]}</span>}
      </header>
      {!q.data ? <p className="muted cc-empty">{q.isError ? "Solar charger unavailable." : "Loading…"}</p>
        : chargers.length === 0 ? <p className="muted cc-empty">No solar charger set up. An admin can add it under Modules › TBB Power.</p>
        : chargers.map((d) => (
          <Link key={d.key} to={`/solar?device=${d.key}`} className="tbb-device">
            {chargers.length > 1 && (
              <div className="row"><strong className="grow">{d.name}</strong><span className={`badge ${badgeClass(d.status)}`}>{DEVICE_LABEL[d.status]}</span></div>
            )}
            <div className="row tbb-hero">
              <span className="muted small grow">Solar output</span>
              <Value m={measureOf(d, "output_power")} big />
            </div>
            <ChargeBar d={d} />
            <div className="cc-stats">
              <Stat d={d} k="pv_voltage" label="PV" />
              <Stat d={d} k="battery_voltage" label="Battery" />
              <Stat d={d} k="charging_current" label="Charging" />
              <Stat d={d} k="internal_temperature" label="Temp" />
            </div>
            <Freshness d={d} conn={q.data!.connection} now={now} />
          </Link>
        ))}
    </section>
  );
}
