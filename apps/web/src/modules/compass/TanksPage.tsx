import { useState } from "react";
import { useMe } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { PageHeader, SettingsButton } from "../../core/PageHeader";
import { errorMessage } from "../../core/api";
import { StepChart } from "./StepChart";
import { UtilityTile } from "./Utilities";
import { useNow } from "../tbb_power/cards";
import { since } from "../tbb_power/data";
import { HealthPanel } from "./Health";
import { TankEvents, TankUsage } from "./Events";
import { TankRow, tankTypeLabel } from "./Tanks";
import { TankValves } from "./Valves";
import { WaterStrip, WaterTabs } from "../water/WaterCard";
import { LeakSection } from "../smart_devices/LeakSection";
import { isTank, levelLabel, pctText, runtime, useCompass, useCompassHistory } from "./data";

const COLORS: Record<string, string> = { fresh: "var(--water-fresh)", grey: "var(--water-grey)", black: "var(--water-black)" };
const RANGES = ["24h", "7d", "30d"] as const;

/** Holding tanks: the five gauges, details, stepped history, and the water pump and tank heater. */
export function TanksPage() {
  const q = useCompass();
  const me = useMe().data;
  const now = useNow(10_000);
  const [range, setRange] = useState<(typeof RANGES)[number]>("24h");
  const [msg, setMsg] = useState<string | null>(null);
  const h = useCompassHistory(range).data;
  if (!q.data) return <section><PageHeader title="Holding tanks" /><p className="muted">{q.isError ? errorMessage(q.error) : "Loading…"}</p></section>;
  const tanks = q.data.devices.filter(isTank);
  const water = q.data.devices.filter((d) => d.submodule === "water");
  return (
    <section className="cp-page">
      <PageHeader title="Holding tanks">
        {me && atLeast(me.role, "admin") && <SettingsButton to="/settings/modules#compass" />}
      </PageHeader>
      <WaterTabs />
      {tanks.length === 0 ? <p className="muted">No tanks are enabled.</p> : (
        <div className="tile"><TankRow tanks={tanks} size={1.35} now={now} /></div>
      )}
      <WaterStrip />
      <TankValves tanks={tanks} />
      <p className="muted small">
        The tank sensors report in steps (empty, about 1/3, about 2/3, full), not a precise level. Gallons only appear
        when you enter a tank's own capacity, and are estimates.
      </p>
      <div className="tile">
        <table className="pt-table small cp-tank-table">
          <thead><tr><th>Tank</th><th>Type</th><th>Level</th><th>Status</th><th className="tbb-entity">Entity</th><th>Last change</th></tr></thead>
          <tbody>
            {tanks.map((t) => (
              <tr key={t.key} id={t.key} className={t.severity ? `lvl-${t.severity}` : ""}>
                <td className="cp-t-name">{t.name}</td>
                <td className="cp-t-type">{tankTypeLabel(t)}</td>
                <td className="cp-t-level">{t.available ? `${pctText(t.value)} · ${t.fill_label}` : t.found ? `Unavailable (${t.state})` : "Not found"}</td>
                <td className="cp-t-status">{levelLabel(t) ?? (t.valve_open ? "Left open" : t.available ? "Normal" : "—")}</td>
                <td className="tbb-entity"><code>{t.entity_id}</code></td>
                <td className="nowrap cp-t-changed">{t.last_changed ? since(t.last_changed, now) : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="row pt-filters" role="toolbar" aria-label="History range">
        <h2 className="grow pt-h2">History</h2>
        <div className="seg">{RANGES.map((r) => <button key={r} className={range === r ? "primary" : ""} onClick={() => setRange(r)}>{r}</button>)}</div>
      </div>
      {!h ? <p className="muted">Loading history…</p> : (
        <div className="pt-charts">
          {tanks.filter((t) => h.series[t.key]).map((t) => {
            const s = h.series[t.key];
            return (
              <div key={t.key} className="tile">
                <div className="row cp-chart-head"><strong className="grow">{t.name}</strong>
                  <span className="small muted">{s.last_change ? `Last change ${since(s.last_change.at, now)}: ${pctText(s.last_change.from)} → ${pctText(s.last_change.to)}` : "No change recorded"}</span></div>
                <StepChart points={s.points} start={h.start} end={h.end} color={COLORS[t.tank_type ?? "fresh"]} label={`${t.name} level history`}
                  levelNames={["E", "1/3", "2/3", "F"]} />
              </div>
            );
          })}
          {water.filter((d) => h.series[d.key]).map((d) => {
            const s = h.series[d.key];
            return (
              <div key={d.key} className="tile">
                <div className="row cp-chart-head"><strong className="grow">{d.name}</strong><span className="small muted">On {runtime(s.on_seconds)} in this period</span></div>
                <StepChart points={s.points.map(([t, v]) => [t, v === null ? null : v * 100])} start={h.start} end={h.end} color="var(--accent-2)"
                  label={`${d.name} on/off history`} height={80} levels={[0, 100]} levelNames={["Off", "On"]} />
              </div>
            );
          })}
        </div>
      )}
      <p className="muted small">Levels hold until the sensor reports the next step; gaps mean no data.</p>
      {tanks.some((t) => t.tank_type) && (
        <>
          <h2 id="usage" className="pt-h2">Dumps, refills and usage</h2>
          <TankUsage tanks={tanks} now={now} />
          <TankEvents tanks={tanks} />
        </>
      )}
      <LeakSection />
      {water.length > 0 && (
        <>
          <h2 className="pt-h2">Water and utilities</h2>
          {msg && <p className="small notice">{msg}</p>}
          <div className="cp-utils">{water.map((d) => <div key={d.key} className="tile"><UtilityTile d={d} now={now} onError={setMsg} /></div>)}</div>
        </>
      )}
      <h2 className="pt-h2">Compass connection</h2>
      <div className="tile"><HealthPanel data={q.data} /></div>
    </section>
  );
}
