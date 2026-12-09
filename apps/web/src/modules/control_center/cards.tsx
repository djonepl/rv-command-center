import type { ReactNode } from "react";
import { Link } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { post } from "../../core/api";
import { useMe } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { DataBadge, worstStatus } from "./DataBadge";
import { countdown, dateShort, speed, temp, timeIn, watts, type Units } from "./format";
import {
  useAlerts, useChecklistStatus, useLocationNow, useNetwork, usePower, useSensors, useStayStatus, useWeather,
} from "./data";
import type { DataStatus, EquipmentWithReading } from "./types";

export interface CardProps {
  units: Units;
  kiosk?: boolean;
}

function Card({ title, status, observedAt, children, to, className = "" }: {
  title: string; status?: DataStatus; observedAt?: string | null; children: ReactNode; to?: string; className?: string;
}) {
  return (
    <section className={`tile cc-card ${className}`}>
      <header className="cc-card-head">
        <h3>{to ? <Link to={to}>{title.toUpperCase()}</Link> : title.toUpperCase()}</h3>
        {status && <DataBadge status={status} observedAt={observedAt} />}
      </header>
      {children}
    </section>
  );
}

function Empty({ children }: { children: ReactNode }) {
  return <p className="muted cc-empty">{children}</p>;
}

function SetupHint({ what }: { what: string }) {
  const me = useMe().data;
  return (
    <Empty>
      No {what} set up yet.{" "}
      {me && atLeast(me.role, "admin") ? <Link to="/control-center/equipment">Add equipment</Link> : "An admin can add it."}
    </Empty>
  );
}

const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);

/** ok / warning / critical from the equipment's own thresholds, for colouring. */
export function level(e: EquipmentWithReading): "ok" | "warning" | "critical" {
  const v = e.reading.value;
  const c = e.config;
  if (typeof v === "boolean") return c.alert_when !== undefined && v === c.alert_when ? (e.kind === "leak" ? "critical" : "warning") : "ok";
  const n = num(v);
  if (n === null || !["live", "demo"].includes(e.reading.status)) return "ok";
  if ((c.critical_above !== undefined && n >= c.critical_above) || (c.critical_below !== undefined && n <= c.critical_below)) return "critical";
  if ((c.warn_above !== undefined && n >= c.warn_above) || (c.warn_below !== undefined && n <= c.warn_below)) return "warning";
  return "ok";
}

// ---- Power ---------------------------------------------------------------------------
export function PowerCard(_: CardProps) {
  const q = usePower();
  const items = q.data?.equipment ?? [];
  const status = worstStatus(items.map((i) => i.reading.status));
  const batteries = items.filter((i) => i.kind === "battery");
  const flows = items.filter((i) => i.kind === "power");
  const others = items.filter((i) => i.kind === "voltage" || i.kind === "status");
  return (
    <Card title="Power" status={items.length ? status : undefined}>
      {q.isLoading ? <Empty>Loading…</Empty> : items.length === 0 ? <SetupHint what="power equipment" /> : (
        <>
          {batteries.map((b) => {
            const v = num(b.reading.value);
            return (
              <div key={b.id} className={`cc-battery lvl-${level(b)}`}>
                <div className="row"><span className="grow">{b.name}</span><span className="cc-big">{v === null ? "—" : `${Math.round(v)}%`}</span></div>
                <div className="bar"><i style={{ width: `${v ?? 0}%` }} /></div>
              </div>
            );
          })}
          <div className="cc-stats">
            {flows.map((f) => (
              <div key={f.id}><span className="muted small">{f.name}</span><strong>{watts(num(f.reading.value))}</strong></div>
            ))}
            {others.map((o) => (
              <div key={o.id}>
                <span className="muted small">{o.name}</span>
                <strong>{o.kind === "voltage" ? (num(o.reading.value) === null ? "—" : `${num(o.reading.value)!.toFixed(1)} V`) : String(o.reading.value ?? "—")}</strong>
              </div>
            ))}
          </div>
        </>
      )}
    </Card>
  );
}

// ---- Tanks ---------------------------------------------------------------------------
export function TanksCard(_: CardProps) {
  const q = useSensors();
  const tanks = q.data?.tanks ?? [];
  return (
    <Card title="Tanks" status={tanks.length ? worstStatus(tanks.map((t) => t.reading.status)) : undefined}>
      {q.isLoading ? <Empty>Loading…</Empty> : tanks.length === 0 ? <SetupHint what="tanks" /> : (
        <div className="cc-tanks">
          {tanks.map((t) => {
            const v = num(t.reading.value);
            const cap = t.config.capacity;
            return (
              <div key={t.id} className={`cc-tank lvl-${level(t)} tank-${t.config.tank_type ?? "other"}`}>
                <div className="cc-tank-gauge" aria-hidden="true"><i style={{ height: `${v ?? 0}%` }} /></div>
                <strong>{v === null ? "—" : `${Math.round(v)}%`}</strong>
                <span className="small">{t.name}</span>
                {cap && v !== null && <span className="muted small">{Math.round((cap * v) / 100)} / {cap} {t.config.capacity_unit ?? ""}</span>}
                {t.reading.status !== "live" && t.reading.status !== "demo" && <DataBadge status={t.reading.status} observedAt={t.reading.observed_at} />}
              </div>
            );
          })}
        </div>
      )}
    </Card>
  );
}

// ---- Climate and safety sensors ---------------------------------------------------------
export function ClimateCard({ units }: CardProps) {
  const q = useSensors();
  const climate = q.data?.climate ?? [];
  const safety = (q.data?.safety ?? []).filter((s) => s.kind !== "status");
  const all = [...climate, ...safety];
  return (
    <Card title="Climate & sensors" status={all.length ? worstStatus(all.map((t) => t.reading.status)) : undefined}>
      {q.isLoading ? <Empty>Loading…</Empty> : all.length === 0 ? <SetupHint what="sensors" /> : (
        <>
          <div className="cc-stats">
            {climate.map((c) => {
              const v = num(c.reading.value);
              return (
                <div key={c.id} className={`lvl-${level(c)}`}>
                  <span className="muted small">{c.name}</span>
                  <strong className="cc-mid">{c.kind === "temperature" ? temp(v, units, 0) : v === null ? "—" : `${Math.round(v)}%`}</strong>
                </div>
              );
            })}
          </div>
          {safety.length > 0 && (
            <ul className="cc-sensors">
              {safety.map((s) => {
                const v = s.reading.value;
                const text = typeof v !== "boolean" ? "—" : s.kind === "leak" ? (v ? "LEAK" : "Dry") : v ? "Open" : "Closed";
                return (
                  <li key={s.id} className={`lvl-${level(s)}`}>
                    <span className="grow">{s.name}</span><strong>{text}</strong>
                  </li>
                );
              })}
            </ul>
          )}
        </>
      )}
    </Card>
  );
}

// ---- Location ------------------------------------------------------------------------
export function LocationCard({ units }: CardProps) {
  const q = useLocationNow();
  const d = q.data;
  return (
    <Card title="Location" status={d?.status} observedAt={d?.observed_at}>
      {!d || d.status === "unconfigured" || d.status === "offline" ? <Empty>No location yet.</Empty> : (
        <>
          <div className="cc-mid">{d.place ?? "Unknown place"}</div>
          <p className="muted small">
            {d.latitude?.toFixed(4)}, {d.longitude?.toFixed(4)} · {d.moving ? `Moving ${speed(d.speed_kph, units)}` : "Parked"}
          </p>
        </>
      )}
    </Card>
  );
}

// ---- Weather -------------------------------------------------------------------------
export function WeatherCard({ units }: CardProps) {
  const q = useWeather();
  const d = q.data;
  const ok = d && (d.status === "live" || d.status === "demo" || d.status === "stale");
  return (
    <Card title={d?.place ? `Weather · ${d.place}` : "Weather"} status={d?.status} observedAt={d?.observed_at}>
      {!ok ? <Empty>No weather data.</Empty> : (
        <>
          <div className="row">
            <span className="cc-big">{temp(d.temperature_c, units)}</span>
            <span className="grow">{d.condition}<br /><span className="muted small">Wind {speed(d.wind_kph, units)}, gusts {speed(d.gust_kph, units)}</span></span>
          </div>
          {(d.alerts ?? []).map((a) => (
            <div key={a.id} className={`cc-alert sev-${a.severity}`}><strong>{a.event}</strong><br /><span className="small">{a.headline}</span></div>
          ))}
          <div className="cc-forecast">
            {(d.forecast ?? []).map((f) => (
              <div key={f.date}>
                <span className="muted small">{dateShort(f.date).split(",")[0]}</span>
                <strong>{temp(f.high_c, units)}</strong>
                <span className="muted small">{temp(f.low_c, units)}</span>
                {f.precip_pct > 0 && <span className="muted small">{f.precip_pct}% rain</span>}
              </div>
            ))}
          </div>
          <p className="muted tiny">Supplemental only. Never rely on it as your sole weather warning.</p>
        </>
      )}
    </Card>
  );
}

// ---- Network -------------------------------------------------------------------------
export function NetworkCard(_: CardProps) {
  const q = useNetwork();
  const d = q.data;
  const ok = d && (d.status === "live" || d.status === "demo" || d.status === "stale");
  const active = d?.wans?.find((w) => w.name === d.active_wan);
  return (
    <Card title="Internet" status={d?.status} observedAt={d?.observed_at}>
      {!ok ? <Empty>No network data.</Empty> : (
        <>
          <div className="row">
            <span className={`cc-big ${d.active_wan ? "" : "lvl-critical"}`}>{d.active_wan ?? "No internet"}</span>
            {d.failover_active && <span className="badge lvl-warning">Failover</span>}
          </div>
          {active && (
            <div className="cc-stats">
              <div><span className="muted small">Latency</span><strong>{active.latency_ms ?? "—"} ms</strong></div>
              <div><span className="muted small">Loss</span><strong>{active.loss_pct ?? "—"}%</strong></div>
              <div><span className="muted small">Down / up</span><strong>{active.down_mbps ?? "—"} / {active.up_mbps ?? "—"}</strong></div>
              {active.signal_dbm !== null && <div><span className="muted small">Signal</span><strong>{active.signal_dbm} dBm</strong></div>}
            </div>
          )}
          <p className="muted small">
            {(d.wans ?? []).map((w) => `${w.name} ${w.state === "up" ? "up" : "DOWN"}`).join(" · ")}
            {d.usage_gb_month !== undefined && ` · ${d.usage_gb_month} GB this month`}
          </p>
        </>
      )}
    </Card>
  );
}

// ---- Reservations --------------------------------------------------------------------
export function StayCard(_: CardProps) {
  const q = useStayStatus();
  const cur = q.data?.current;
  const next = q.data?.next;
  return (
    <Card title="Stay" to="/stays">
      {q.isLoading ? <Empty>Loading…</Empty> : cur ? (
        <>
          <div className="cc-mid">{cur.name}{cur.site ? ` · Site ${cur.site}` : ""}</div>
          <div className="cc-stats">
            <div><span className="muted small">Nights left</span><strong className="cc-big">{cur.nights_remaining}</strong></div>
            {cur.seconds_to_check_in !== null ? (
              <div><span className="muted small">Check-in in</span><strong>{countdown(cur.seconds_to_check_in)}</strong>
                <span className="muted small">{timeIn(cur.check_in_at, cur.timezone)}</span></div>
            ) : (
              <div><span className="muted small">Check-out in</span><strong>{countdown(cur.seconds_to_check_out)}</strong>
                <span className="muted small">{timeIn(cur.check_out_at, cur.timezone)}</span></div>
            )}
          </div>
          {cur.hookups.length > 0 && <p className="muted small">{cur.hookups.join(" · ")}</p>}
          {next && <p className="small">Next: {next.name}, {dateShort(next.arrival_date)}</p>}
        </>
      ) : next ? (
        <>
          <p className="muted small">Next stay</p>
          <div className="cc-mid">{next.name}</div>
          <p>{dateShort(next.arrival_date)} · {next.nights} night{next.nights === 1 ? "" : "s"} ·{" "}
            {next.days_until_arrival === 0 ? "today" : next.days_until_arrival === 1 ? "tomorrow" : `in ${next.days_until_arrival} days`}</p>
        </>
      ) : <Empty>No upcoming stays. <Link to="/stays">Add one</Link></Empty>}
    </Card>
  );
}

// ---- Alerts --------------------------------------------------------------------------
export function AlertsCard(_: CardProps) {
  const q = useAlerts();
  const me = useMe().data;
  const qc = useQueryClient();
  const alerts = q.data ?? [];
  const ack = async (id: string) => {
    await post(`/api/alerts/${id}/ack`).catch(() => undefined);
    qc.invalidateQueries({ queryKey: ["cc", "alerts"] });
  };
  const worst = alerts.find((a) => a.severity === "critical") ? "critical" : alerts.length ? "warning" : "ok";
  return (
    <Card title="Alerts" className={`cc-alerts-card lvl-${worst}`} to="/control-center/alerts">
      {q.isLoading ? <Empty>Loading…</Empty> : alerts.length === 0 ? <div className="cc-mid lvl-ok">All clear</div> : (
        <ul className="cc-alert-list">
          {alerts.slice(0, 5).map((a) => (
            <li key={a.id} className={`cc-alert sev-${a.severity} ${a.acknowledged_at ? "acked" : ""}`}>
              <div className="grow"><strong>{a.title}</strong>{a.detail && <><br /><span className="small">{a.detail}</span></>}</div>
              {!a.acknowledged_at && me && atLeast(me.role, "member") && <button onClick={() => ack(a.id)}>Seen</button>}
            </li>
          ))}
          {alerts.length > 5 && <li className="muted small">+{alerts.length - 5} more</li>}
        </ul>
      )}
    </Card>
  );
}

// ---- Checklist -----------------------------------------------------------------------
export function ChecklistCard(_: CardProps) {
  const q = useChecklistStatus();
  const c = q.data?.active_cycle;
  return (
    <Card title="Checklist" to="/checklist">
      {q.isLoading ? <Empty>Loading…</Empty> : !c ? (
        <><div className="cc-mid">Camped</div><p className="muted small">No travel checklist running.</p></>
      ) : (
        <>
          <div className="row"><span className="cc-mid grow">{c.name}</span><span className="cc-big">{Math.round((c.tasks_done / Math.max(1, c.tasks_total)) * 100)}%</span></div>
          <div className="bar"><i style={{ width: `${(c.tasks_done / Math.max(1, c.tasks_total)) * 100}%` }} /></div>
          <p className="muted small">Stage {Math.min(c.current_stage + 1, c.stage_count)} of {c.stage_count} · {c.tasks_done}/{c.tasks_total} tasks</p>
        </>
      )}
    </Card>
  );
}

/** Front-end card registry: card id (from module manifests) to component. */
export const CARDS: Record<string, (p: CardProps) => ReactNode> = {
  "alerts.card": AlertsCard,
  "power.card": PowerCard,
  "rv_sensors.tanks": TanksCard,
  "rv_sensors.climate": ClimateCard,
  "location.card": LocationCard,
  "weather.card": WeatherCard,
  "network.card": NetworkCard,
  "reservations.card": StayCard,
  "checklist.progress": ChecklistCard,
};
