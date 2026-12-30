import { useState } from "react";
import { errorMessage } from "../../core/api";
import { useMe } from "../../core/hooks";
import { PageHeader, SettingsButton } from "../../core/PageHeader";
import { atLeast } from "../../core/types";
import { useControlCenterLiveSync } from "../control_center/data";
import { ago } from "../control_center/format";
import { useNow } from "../tbb_power/cards";
import { IntakeChart, IntakeTable } from "./IntakeChart";
import { LiveFlow, MeterBadge, WaterTabs } from "./WaterCard";
import { Patterns } from "./Patterns";
import { WaterAlerts } from "./WaterAlerts";
import { Accounting, FreshTank, Places } from "./FreshTank";
import { FillHistory, FillPanel } from "./FillPanel";
import { SessionList } from "./SessionList";
import { BASIS, estimatedNote, EVENT, fmt, lasted, PROBLEM, useMessageStatus, useRefreshWater, useWater, useWaterDiagnostics, useWaterHistory, when } from "./data";
import type { Average, Unit } from "./types";

const VIEWS: { key: string; label: string; unit: Unit; count: number }[] = [
  { key: "24h", label: "24 hours", unit: "hour", count: 24 }, { key: "7d", label: "7 days", unit: "day", count: 7 },
  { key: "30d", label: "30 days", unit: "day", count: 30 }, { key: "weeks", label: "Weeks", unit: "week", count: 12 },
  { key: "months", label: "Months", unit: "month", count: 12 },
];
const PER: Record<Unit, string> = { hour: "hour", day: "day", week: "week", month: "month" };

const Stat = ({ label, value, note }: { label: string; value: string; note?: string | null }) => (
  <div><span className="muted small">{label}</span><strong>{value}</strong>{note && <span className="muted small">{note}</span>}</div>
);
const averageNote = (a: Average, n: number) => (a.gallons === null ? "After a full day" : a.days < n ? `From ${a.days} full day${a.days === 1 ? "" : "s"}` : null);

/** Water coming into the RV: live flow, totals, graphs, sessions and the meter itself. */
export function WaterPage() {
  useControlCenterLiveSync();
  const me = useMe().data;
  const q = useWater();
  const w = q.data;
  const now = useNow(w?.current ? 1000 : 15_000);
  const [view, setView] = useState(VIEWS[2]);
  const [table, setTable] = useState(false);
  const refresh = useRefreshWater();
  const h = useWaterHistory(view.unit, view.count).data;
  const diag = useWaterDiagnostics().data;
  const notify = useMessageStatus(!!me && atLeast(me.role, "adult")).data;
  if (!w) return <section><PageHeader title="Water usage" /><p className="muted">{q.isError ? errorMessage(q.error) : "Loading…"}</p></section>;
  const t = w.totals, last = w.last_session, r = h?.records, f = fmt(w.display);
  return (
    <section className="w-page">
      <PageHeader title="Water usage">
        <button type="button" onClick={() => refresh.mutate()} disabled={refresh.isPending}>{refresh.isPending ? "Reading…" : "Refresh"}</button>
        {me && atLeast(me.role, "admin") && <SettingsButton to="/settings/modules#water" />}</PageHeader>
      <WaterTabs />
      <WaterAlerts w={w} />
      {(refresh.isSuccess || refresh.isError) && (
        <p className={`small ${refresh.isError ? "error" : "muted"}`} role="status">
          {refresh.isError ? errorMessage(refresh.error) : `Read from Home Assistant. The meter itself last reported ${w.last_update ? ago(w.last_update, now) : "at an unknown time"}.`}
        </p>
      )}
      <div className="w-top">
        <div className="tile">
          <header className="cc-card-head"><h3>NOW</h3><MeterBadge w={w} /></header>
          <LiveFlow w={w} now={now} />
          <div className="cc-stats">
            {w.current ? (
              <>
                <Stat label="This session" value={`${BASIS[w.current.basis].mark}${f.vol(w.current.gallons)}`} note={w.current.basis === "meter" ? "Estimated, by the meter" : "Estimated, from the flow"} />
                <Stat label="Running for" value={lasted((now - Date.parse(w.current.started_at)) / 1000)} note={w.current.start_known ? null : "or longer"} />
              </>
            ) : last ? (
              <>
                <Stat label="Last session" value={`${BASIS[last.basis].mark}${f.vol(last.gallons)}`} note={`${BASIS[last.basis].label}, ${ago(last.ended_at, now)}`} />
                <Stat label="It ran for" value={lasted(last.duration_seconds)} note={last.avg_gpm === null ? `Peak ${f.flow(last.peak_gpm)}` : `Average ${last.avg_note ? "≈ " : ""}${f.flow(last.avg_gpm)}`} />
              </>
            ) : <Stat label="Last session" value="—" note={w.tracking_since ? "None yet" : "Waiting for the first reading"} />}
          </div>
        </div>
        <div className="tile">
          <header className="cc-card-head"><h3>TOTALS</h3></header>
          <div className="cc-stats">
            <Stat label="Today" value={f.vol(t?.today.gallons)} note={estimatedNote(f, t?.today.estimated) ?? (t?.today.late_gallons ? `${f.vol(t.today.late_gallons)} recovered after an outage` : null)} />
            <Stat label="Yesterday" value={f.vol(t?.yesterday.gallons)} note={estimatedNote(f, t?.yesterday.estimated) ?? (t?.yesterday.late_gallons ? `${f.vol(t.yesterday.late_gallons)} recovered` : null)} />
            {t && <Stat label="7-day average" value={f.vol(t.avg_7d.gallons)} note={averageNote(t.avg_7d, 7)} />}
            {t && <Stat label="30-day average" value={f.vol(t.avg_30d.gallons)} note={averageNote(t.avg_30d, 30)} />}
            <Stat label="This month" value={f.total(t?.month)} note={estimatedNote(f, t?.estimated.month)} />
            <Stat label="This year" value={f.total(t?.year)} note={estimatedNote(f, t?.estimated.year)} />
            <Stat label="Since tracking began" value={f.total(t?.lifetime)} note={[w.tracking_since && when(w.tracking_since, w.timezone), estimatedNote(f, t?.estimated.lifetime)].filter(Boolean).join(". ")} />
            <Stat label="This stay" value={f.vol(w.stay?.gallons)}
              note={!w.stay ? "No current stay" : estimatedNote(f, w.stay.estimated) ? `${w.stay.name}. ${estimatedNote(f, w.stay.estimated)}` : w.stay.from_tracking ? `${w.stay.name}, since tracking began` : `${w.stay.name}, since ${when(w.stay.since, w.timezone)}`} />
          </div>
        </div>
      </div>

      <FillPanel w={w} />
      <div className="w-pat"><FreshTank w={w} now={now} /><Accounting w={w} /></div>

      <div className="row pt-filters" role="toolbar" aria-label="Graph period">
        <h2 className="grow pt-h2">History</h2>
        <button type="button" aria-pressed={table} onClick={() => setTable(!table)}>{table ? "Show graphs" : "Show table"}</button>
        <div className="seg">{VIEWS.map((v) => <button key={v.key} type="button" className={view.key === v.key ? "primary" : ""} onClick={() => setView(v)}>{v.label}</button>)}</div>
      </div>
      {!h || h.unit !== view.unit ? <p className="muted">Loading history…</p> : h.points.length === 0 ? <p className="muted">History starts with the meter's first reading.</p> : table ? (
        <div className="tile"><IntakeTable points={h.points} unit={h.unit} tz={h.timezone} f={f} /></div>
      ) : (
        <div className="pt-charts">
          <div className="tile"><IntakeChart points={h.points} unit={h.unit} tz={h.timezone} f={f} label={`${f.volName} per ${PER[h.unit]}`} /></div>
          <div className="tile"><IntakeChart points={h.points} unit={h.unit} tz={h.timezone} f={f} value="peak_gpm" label={`Peak flow per ${PER[h.unit]} (${f.flowUnit})`} /></div>
        </div>
      )}
      {h && r && r.sessions > 0 && (
        <div className="tile w-records"><div className="cc-stats">
          <Stat label="Sessions in this period" value={String(r.sessions)} />
          {r.peak && <Stat label="Highest flow" value={f.flow(r.peak.peak_gpm)} note={when(r.peak.started_at, w.timezone)} />}
          {r.longest && <Stat label="Longest session" value={lasted(r.longest.duration_seconds)} note={`${f.vol(r.longest.gallons)}, ${when(r.longest.started_at, w.timezone)}`} />}
          {r.largest && <Stat label="Largest session" value={f.vol(r.largest.gallons)} note={when(r.largest.started_at, w.timezone)} />}
        </div></div>
      )}

      <Patterns />

      <h2 className="pt-h2">Sessions</h2>
      <SessionList w={w} canEdit={!!me && atLeast(me.role, "member")} />

      <FillHistory w={w} canEdit={!!me && atLeast(me.role, "member")} />

      <Places w={w} />

      <h2 className="pt-h2">Meter</h2>
      <div className="tile">
        <div className="cc-stats">
          <div><span className="muted small">Connection</span><strong className="w-status">{<MeterBadge w={w} />}</strong></div>
          <Stat label="Battery" value={w.battery_pct === null ? "Unavailable" : `${Math.round(w.battery_pct)}%`} note={w.battery_low ? "Low" : w.battery_pct === null ? "The meter does not report it" : null} />
          <Stat label="Last update" value={w.last_update ? ago(w.last_update, now) : "—"} />
          {notify && <Stat label="Messages" value={notify.active ? (notify.problem ? "Check" : "Ready") : "Off"} note={notify.problem ?? (notify.last_success?.at ? `Last to a phone ${ago(notify.last_success.at, now)}` : null)} />}
        </div>
        <p className="muted small">
          The meter counts all water entering the RV: city water in use and water filling the freshwater tank. It does not see black tank flushing or water the pump draws from the
          freshwater tank. Very small leaks can be below what it measures.
        </p>
        {diag && (
          <details>
            <summary>Readings and counter events</summary>
            <table className="pt-table small">
              <thead><tr><th>Reading</th><th className="w-wide">Entity</th><th>Home Assistant says</th><th>Used as</th></tr></thead>
              <tbody>{diag.entities.map((e) => (
                <tr key={e.measure}><td>{e.label}</td><td className="w-wide"><code>{e.entity_id ?? "—"}</code></td><td>{e.state ?? "—"}{e.unit && e.state ? ` ${e.unit}` : ""}</td>
                  <td>{e.problem ? <span className="muted">{PROBLEM[e.problem] ?? e.problem}</span> : `${e.value}${e.measure === "flow" ? " GPM" : e.measure === "battery" ? "%" : " gal"}`}</td></tr>
              ))}</tbody>
            </table>
            {diag.accounting && <ul className="small w-events">
              <li><strong>Confirmed by the counter:</strong> {f.vol(diag.accounting.confirmed)} since tracking began. <strong>Estimated, waiting for the counter:</strong> {f.vol(diag.accounting.estimated)}</li>
              <li><strong>Counted against the counter:</strong> {diag.accounting.difference === null ? `not comparable, because the counter had ${diag.accounting.breaks} reset${diag.accounting.breaks === 1 ? "" : "s"} or other events` : Math.abs(diag.accounting.difference) < 0.05 ? "agrees" : `differs by ${f.vol(diag.accounting.difference)}`}</li>
              <li><strong>Last confirmed:</strong> {diag.accounting.reconciled_at ? `${f.vol(diag.accounting.reconciled_gallons)}, ${when(diag.accounting.reconciled_at, w.timezone)}` : "nothing yet"}</li>
              <li><strong>Meter's own session readings:</strong> {diag.accounting.sessions_checked === 0 ? "none to compare yet" : `${diag.accounting.sessions_checked - diag.accounting.sessions_differ} of the last ${diag.accounting.sessions_checked} agree`}</li>
              <li><strong>Last contact:</strong> {diag.last_contact ? ago(diag.last_contact, now) : "unknown"}. <strong>Battery:</strong> {diag.battery === null ? "Unavailable" : `${Math.round(diag.battery)}%`}</li>
            </ul>}
            {diag.events.length > 0 && <ul className="small w-events">{diag.events.map((e) => (
              <li key={e.at + e.kind}><span className="muted">{when(e.at, w.timezone)}</span> {EVENT[e.kind] ?? e.kind}{e.detail.from != null && ` (${e.detail.from} → ${e.detail.to})`}</li>
            ))}</ul>}
          </details>
        )}
      </div>
    </section>
  );
}
