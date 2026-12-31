import { useState } from "react";
import { Link } from "react-router-dom";
import { errorMessage } from "../../core/api";
import { useMe } from "../../core/hooks";
import { PageHeader, SettingsButton } from "../../core/PageHeader";
import { atLeast } from "../../core/types";
import { useControlCenterLiveSync } from "../control_center/data";
import { CalibrationWizard } from "./CalibrationWizard";
import { atRisk, AwningPicture, ConfirmDialog, Contact, Facts, Position, rowsOf, useAdult, useAwningClock, WeatherPanel } from "./Views";
import { confidenceOf, consistencyText, eventText, QUALITY, speedText, useAwningHistory, useAwnings, useTimes, when } from "./data";
import type { Awning, AwningsNow, Key, Profile } from "./types";

function TimesForm({ a, onDone }: { a: Awning; onDone: () => void }) {
  const act = useTimes(a.key);
  const [x, setX] = useState(String(a.calibration.extend?.seconds ?? "")), [y, setY] = useState(String(a.calibration.retract?.seconds ?? ""));
  const num = (s: string) => (Number(s) > 0 ? Number(s) : undefined);
  return (
    <form className="aw-times" onSubmit={(e) => { e.preventDefault(); act.mutate({ extend_seconds: num(x), retract_seconds: num(y) }, { onSuccess: onDone }); }}>
      <label className="field"><span>Full extension (seconds)</span><input type="number" min={2} max={600} step="0.1" value={x} onChange={(e) => setX(e.target.value)} /></label>
      <label className="field"><span>Full retraction (seconds)</span><input type="number" min={2} max={600} step="0.1" value={y} onChange={(e) => setY(e.target.value)} /></label>
      {act.isError && <p className="error small">{errorMessage(act.error)}</p>}
      <div className="row"><button className="primary" disabled={act.isPending || !(num(x) || num(y))}>Save times</button><button type="button" onClick={onDone}>Cancel</button></div>
    </form>
  );
}

function AwningTile({ a, d, now }: { a: Awning; d: AwningsNow; now: number }) {
  const adult = useAdult();
  const [open, setOpen] = useState<"confirm" | "calibrate" | "times" | null>(null);
  const cal = a.calibration, close = () => setOpen(null);
  const both = (f: (p: Profile) => string) => {
    const [x, y] = [cal.extend, cal.retract].map((p) => (p ? f(p) : "Not calibrated"));
    return x === y ? x : <>{x} <span className="muted">extending</span><br />{y} <span className="muted">retracting</span></>;
  };
  return (
    <section className={`tile aw-tile aw-t-${a.status} ${atRisk(a, d.weather) ? "aw-at-risk" : ""}`}>
      <header className="cc-card-head"><h3>{a.name.toUpperCase()}</h3>{a.size && <span className="muted small">{a.size}</span>}</header>
      <AwningPicture a={a} now={now} />
      <Position a={a} w={d.weather} now={now} />
      <Facts rows={[...rowsOf(a, d.timezone, now), ["Position confidence", confidenceOf(a, now).label], ["Calibration confidence", both((p) => QUALITY[p.quality].label)], ["Calibration consistency", both((p) => (p.quality === "manual" ? "Entered by hand" : consistencyText(p)))],
        ...(a.hardware_position === null ? [] : [["Reported by the hardware", `${Math.round(a.hardware_position)}%`] as [string, string]])]} />
      {a.motor === "unverified" && <p className="small notice">The motor reports the code {a.raw_status ?? "?"}, which RVCC does not know.</p>}
      {speedText(cal.speed) && (
        <p className="small notice">
          {speedText(cal.speed)} The estimate is less exact until it is calibrated again. {cal.measured > 0 && <Link to={`/awnings/calibration?awning=${a.key}#speed`}>See the runs</Link>}
        </p>
      )}
      {adult && (cal.update || cal.review > 0) && (
        <p className="small notice">
          {cal.update && "Your measurements together give a better travel time than the one in use. "}{cal.review > 0 && `${cal.review === 1 ? "One measurement needs" : `${cal.review} measurements need`} a review.`}
        </p>
      )}
      {adult && (
        <div className="row aw-actions">
          <button type="button" className="primary" disabled={!!a.wizard} onClick={() => setOpen("confirm")}>Confirm position</button>
          <button type="button" onClick={() => setOpen("calibrate")}>{a.wizard ? "Continue calibration" : cal.status === "none" ? "Calibrate" : "Recalibrate"}</button>
          <button type="button" onClick={() => setOpen(open === "times" ? null : "times")}>Enter times</button>
          {cal.measured > 0 && <Link className="button-link" to={`/awnings/calibration?awning=${a.key}`}>Compare measurements</Link>}
          <Link className="button-link" to={`/awnings/load?awning=${a.key}`}>Motor load</Link>
        </div>
      )}
      {open === "times" && <TimesForm a={a} onDone={close} />}
      <Contact a={a} tz={d.timezone} now={now} />
      {open === "confirm" && <ConfirmDialog a={a} onClose={close} />}
      {open === "calibrate" && <CalibrationWizard a={a} onClose={close} />}
    </section>
  );
}

function History({ d, now }: { d: AwningsNow; now: number }) {
  const [key, setKey] = useState<Key | null>(null), [limit, setLimit] = useState(20);
  const h = useAwningHistory(key, limit).data;
  const name = (k: Key | null) => d.awnings.find((a) => a.key === k)?.name ?? "Both awnings";
  return (
    <section className="tile">
      <header className="cc-card-head"><h3>HISTORY</h3>
        <div className="seg">{([null, ...d.awnings.map((a) => a.key)] as (Key | null)[]).map((k) => (
          <button key={k ?? "all"} type="button" className={key === k ? "primary" : ""} aria-pressed={key === k} onClick={() => setKey(k)}>{k === null ? "All" : name(k).replace(/ awning$/i, "")}</button>
        ))}</div>
      </header>
      {h && h.items.length === 0 && <p className="muted">Nothing yet. Every movement is recorded here, whichever switch it came from.</p>}
      <ul className="aw-history">
        {h?.items.map((e) => (
          <li key={e.id} className={`aw-e-${e.type}`}>
            <span className="aw-e-main"><strong>{e.type.startsWith("weather_") ? "Weather" : name(e.awning)}</strong> {eventText(e)}{e.by && <span className="muted"> · {e.by}</span>}{e.type === "movement" && e.complete === false && <span className="notice small"> · not seen completely</span>}</span>
            <span className="muted small nowrap">{when(e.at, d.timezone, now)}</span>
          </li>
        ))}
      </ul>
      {h?.more && limit < 200 && <button type="button" onClick={() => setLimit(Math.min(200, limit + 40))}>Show older</button>}
    </section>
  );
}

/** Both awnings, the wind, and what has happened. Monitoring only: nothing on this page moves an awning. */
export function AwningsPage() {
  useControlCenterLiveSync();
  const me = useMe().data, q = useAwnings(), d = q.data;
  const now = useAwningClock(!!d?.awnings.some((a) => a.status === "moving"));
  return (
    <section className="aw-page">
      <PageHeader title="Awnings">{me && atLeast(me.role, "admin") && <><Link to="/awnings/control" className="button-link">Practice controls</Link><SettingsButton to="/settings/modules#awnings" /></>}</PageHeader>
      {!d ? <p className="muted">{q.isError ? errorMessage(q.error) : "Loading…"}</p> : (
        <>
          {d.awnings.length === 0 && <p className="tile muted">No awning is set up yet. Choose the sensors in the settings.</p>}
          <div className="aw-grid">{d.awnings.map((a) => <AwningTile key={a.key} a={a} d={d} now={now} />)}</div>
          <WeatherPanel w={d.weather} tz={d.timezone} now={now} />
          <History d={d} now={now} />
          <p className="muted small">{d.controls.text} The position is worked out from the motor's running time, so only a look outside is certain.</p>
        </>
      )}
    </section>
  );
}
