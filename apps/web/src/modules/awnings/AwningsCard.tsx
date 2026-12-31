import { Link } from "react-router-dom";
import { useModules } from "../../core/hooks";
import { Icon } from "../../core/Icon";
import type { CardProps } from "../control_center/cards";
import { atRisk, AwningPicture, useAwningClock } from "./Views";
import { brief, CONNECTION, headline, percent, useAwnings, weatherProblem, when } from "./data";
import type { AwningsNow } from "./types";

export const useAwningsOn = () => useModules().data?.find((m) => m.id === "awnings")?.enabled ?? false;

/** Dashboard and wall display: one half per awning. */
export function AwningsCard({ kiosk }: CardProps) {
  const q = useAwnings(), d = q.data;
  const now = useAwningClock(!!d?.awnings.some((a) => a.status === "moving"));
  if (d && d.awnings.length === 0) return null;
  const problem = d && d.awnings.some((a) => a.exposure !== "safe") && d.weather.problem !== "no_alerts" ? weatherProblem(d.weather) : null;
  return (
    <section className={`tile cc-card aw-card ${kiosk ? "aw-kiosk" : ""}`}>
      <header className="cc-card-head"><h3><Link to="/awnings">AWNINGS</Link></h3><Link to="/awnings" className="cc-more" aria-label="Open Awnings">›</Link></header>
      {!d ? <p className="muted cc-empty">{q.isError ? "Awnings unavailable." : "Loading…"}</p> : (
        <>
          <div className="aw-halves">
            {d.awnings.map((a) => (
              <Link key={a.key} to="/awnings" className={`aw-half aw-t-${a.status} ${atRisk(a, d.weather) ? "aw-at-risk" : ""}`}>
                <span className="muted small">{a.name}</span>
                <AwningPicture a={a} now={now} />
                <strong className="aw-mid">{percent(a, now)}</strong>
                <span className="small">{headline(a, now)}</span>
                <span className={`small ${a.connected ? "muted" : "error"}`}>{!a.connected ? CONNECTION[a.connection] : a.last_moved_at ? `Moved ${when(a.last_moved_at, d.timezone, now).replace(/^(T|Y)/, (c) => c.toLowerCase())}` : "No movement seen"}</span>
              </Link>
            ))}
          </div>
          {d.weather.warning && <p className="aw-risk"><Icon name="wind" size={18} /> {d.weather.warning.title}</p>}
          {!d.weather.warning && problem && <p className="small notice">{problem}</p>}
        </>
      )}
    </section>
  );
}

/** One line per awning, for the Equipment page. */
export function AwningsStrip() {
  const on = useAwningsOn(), d: AwningsNow | undefined = useAwnings(on).data;
  if (!on || !d || d.awnings.length === 0) return null;
  return (
    <section className="tile list">
      {d.awnings.map((a) => (
        <Link key={a.key} to="/awnings" className="list-item row aw-row">
          <Icon name="awning" /><div className="grow"><strong>{a.name}</strong><div className="muted small">Awning · monitoring only · {a.entity_id}</div></div>
          <span className={`badge aw-b-${a.status}`}>{brief(a)}</span><span className={`small ${a.connected ? "good" : "error"}`}>{CONNECTION[a.connection]}</span>
        </Link>
      ))}
    </section>
  );
}
