import { errorMessage } from "../../core/api";
import { useNow } from "../tbb_power/cards";
import { since } from "../tbb_power/data";
import { HealthPanel } from "./Health";
import { TankRow, tankTypeLabel } from "./Tanks";
import { isTank, levelLabel, pctText, useCompass } from "./data";

/** Holding tanks: the five gauges, then each tank's details. History and alerts come in a later version. */
export function TanksPage() {
  const q = useCompass();
  const now = useNow(10_000);
  if (!q.data) return <section><h1>Holding tanks</h1><p className="muted">{q.isError ? errorMessage(q.error) : "Loading…"}</p></section>;
  const tanks = q.data.devices.filter(isTank);
  return (
    <section className="cp-page">
      <h1>Holding tanks</h1>
      {tanks.length === 0 ? <p className="muted">No tanks are enabled.</p> : (
        <div className="tile"><TankRow tanks={tanks} size={1.35} now={now} /></div>
      )}
      <p className="muted small">
        The tank sensors report in steps (empty, about 1/3, about 2/3, full), not a precise level. Gallons only appear
        when you enter a tank's own capacity, and are estimates.
      </p>
      <div className="tile">
        <table className="pt-table small">
          <thead><tr><th>Tank</th><th>Type</th><th>Level</th><th>Status</th><th className="tbb-entity">Entity</th><th>Last change</th></tr></thead>
          <tbody>
            {tanks.map((t) => (
              <tr key={t.key} id={t.key} className={t.severity ? `lvl-${t.severity}` : ""}>
                <td>{t.name}</td>
                <td>{tankTypeLabel(t)}</td>
                <td>{t.available ? `${pctText(t.value)} · ${t.fill_label}` : t.found ? `Unavailable (${t.state})` : "Not found"}</td>
                <td>{levelLabel(t) ?? (t.available ? "Normal" : "—")}</td>
                <td className="tbb-entity"><code>{t.entity_id}</code></td>
                <td className="nowrap">{t.last_changed ? since(t.last_changed, now) : "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <h2 className="pt-h2">Compass connection</h2>
      <div className="tile"><HealthPanel data={q.data} /></div>
    </section>
  );
}
