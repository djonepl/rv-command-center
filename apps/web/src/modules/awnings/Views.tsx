import { useState, type CSSProperties, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { errorMessage } from "../../core/api";
import { useMe } from "../../core/hooks";
import { Icon } from "../../core/Icon";
import { atLeast } from "../../core/types";
import { Modal } from "../smart_devices/DeviceViews";
import { useNow } from "../tbb_power/cards";
import { certain, confidenceOf, CONNECTION, drawnAt, errorText, headline, MOTOR, pastEnd, percent, secs, serverNow, useConfirm, weatherProblem, when } from "./data";
import type { Awning, AwningWeather, ConfirmBody } from "./types";

/** Whether a weather warning is about this awning. */
export const atRisk = (a: Awning, w: AwningWeather) => !!w.warning?.awnings.includes(a.key);
export const useAdult = () => { const me = useMe().data; return !!me && atLeast(me.role, "adult"); };
/** Fast enough for a moving awning, slow otherwise. */
export const useAwningClock = (moving: boolean) => { useNow(moving ? 200 : 15_000); return serverNow(); };

/** The awning from the side: the RV's wall, and the fabric as far out as it is thought to be. */
export function AwningPicture({ a, now }: { a: Awning; now: number }) {
  const p = drawnAt(a, now), out = (p ?? 100) / 100, x = 58 + 176 * out, y = 26 + 22 * out;
  return (
    <svg className={`aw-pic aw-${a.status} ${a.motor === "closing" ? "aw-in" : ""}`} viewBox="0 0 260 110" role="img" aria-label={`${a.name}: ${headline(a, now)}${p === null || pastEnd(a, now) ? "" : `, ${percent(a, now)}`}`}>
      <defs>
        <pattern id={`aw-s-${a.key}`} width="22" height="22" patternUnits="userSpaceOnUse"><rect width="22" height="22" className="aw-s1" /><rect width="11" height="22" className="aw-s2" /></pattern>
      </defs>
      <line x1="0" y1="103" x2="260" y2="103" className="aw-ground" />
      <rect x="4" y="12" width="50" height="78" rx="6" className="aw-wall" /><rect x="14" y="36" width="24" height="17" rx="3" className="aw-window" />
      <circle cx="29" cy="93" r="9" className="aw-wheel" />
      {p === null ? <path d="M58 22 L234 44 L234 52 L58 30 Z" className="aw-ghost" /> : out > 0.01 && (
        <>
          <line x1="56" y1="66" x2={x} y2={y} className="aw-arm" />
          <path d={`M58 22 L${x} ${y - 4} L${x} ${y + 4} L58 30 Z`} fill={`url(#aw-s-${a.key})`} className="aw-fabric" />
        </>
      )}
      <circle cx={p === null ? 58 : x} cy={p === null ? 26 : y} r="6.5" className="aw-roll" />
      {p === null && <text x="146" y="80" textAnchor="middle" className="aw-q">?</text>}
    </svg>
  );
}

export function Facts({ rows }: { rows: [string, ReactNode][] }) {
  return <dl className="aw-facts">{rows.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>;
}

/** The number, the words and the bar. */
export function Position({ a, w, now }: { a: Awning; w: AwningWeather; now: number }) {
  const p = drawnAt(a, now), past = pastEnd(a, now), c = confidenceOf(a, now), off = errorText(a);
  return (
    <>
      <div className="aw-now">
        <strong className="aw-big">{percent(a, now)}</strong>
        <span className="aw-words">
          <strong>{certain(a) && a.status !== "moving" && a.status !== "unknown" && <span className="good" aria-hidden="true">✓ </span>}{headline(a, now)}</strong>
          <span className={`badge aw-c-${c.tone}`} title="Position confidence">{c.label}</span>
        </span>
      </div>
      <div className={`aw-bar aw-${a.status}`} style={{ "--p": `${p ?? 0}%` } as CSSProperties} aria-hidden="true"><i /></div>
      {past && (
        <p className="small notice aw-why">
          The motor has run longer than the calibrated time and is still running. RVCC no longer knows how far {a.motor === "closing" ? "in" : "out"} the awning is. Watch it, and trust only what you see.
        </p>
      )}
      {off && <p className="small muted aw-why">{off}</p>}
      {(a.confidence === "uncertain" || a.confidence === "unknown") && (
        <p className="small notice aw-why">{a.reason_text}{a.last_estimate !== null && ` The last estimate was ${Math.round(a.last_estimate)}%.`}</p>
      )}
      {atRisk(a, w) && <p className="aw-risk" role="status"><Icon name="wind" size={18} /> {w.warning!.title}</p>}
    </>
  );
}

export function rowsOf(a: Awning, tz: string, now: number): [string, ReactNode][] {
  return [
    ["Motor", MOTOR[a.motor] ?? a.motor],
    ["Last movement", a.last_moved_at ? when(a.last_moved_at, tz, now) : "None seen yet"],
    ["Last confirmed", a.confirmed ? `${when(a.confirmed.at, tz, now)}${a.confirmed.position === null ? "" : `, ${Math.round(a.confirmed.position)}%`}${a.confirmed.by ? ` by ${a.confirmed.by}` : ""}` : "Not confirmed"],
    ["Extension time", secs(a.calibration.extend?.seconds)],
    ["Retraction time", secs(a.calibration.retract?.seconds)],
  ];
}

export function Contact({ a, tz, now }: { a: Awning; tz: string; now: number }) {
  return (
    <p className={`small aw-contact ${a.connected ? "good" : "error"}`}>
      <span aria-hidden="true">●</span> {CONNECTION[a.connection]}{!a.connected && a.silent_since && ` since ${when(a.silent_since, tz, now).replace(/^(T|Y)/, (c) => c.toLowerCase())}`}
    </p>
  );
}

/** Record what somebody sees. It never moves anything. */
function ConfirmForm({ a, onClose }: { a: Awning; onClose: () => void }) {
  const [kind, setKind] = useState<ConfirmBody["kind"] | null>(null);
  const [pct, setPct] = useState(50); // not the estimate: what is entered here is compared with it
  const act = useConfirm(a.key);
  const save = () => kind && act.mutate(kind === "custom" ? { kind, position: pct } : { kind }, { onSuccess: onClose });
  const options: [ConfirmBody["kind"], string, string][] = [
    ["retracted", "Fully retracted", "Rolled in completely, against the wall."], ["extended", "Fully extended", "Out as far as it goes."],
    ["custom", "Partly extended", "About as far as you can judge, without looking at the estimate."], ["unknown", "Position unknown", "Start again from not knowing."],
  ];
  return (
    <>
      <p className="small muted">Look at the awning before you answer. Warnings and travel readiness rely on it.</p>
      <div className="aw-options" role="radiogroup" aria-label="Position">
        {options.map(([k, label, hint]) => (
          <button key={k} type="button" role="radio" aria-checked={kind === k} className={kind === k ? "on" : ""} onClick={() => setKind(k)}>
            <strong>{label}</strong><span className="small muted">{hint}</span>
          </button>
        ))}
      </div>
      {kind === "custom" && (
        <label className="field"><span>Extended about {pct}%</span><input type="range" min={0} max={100} step={5} value={pct} onChange={(e) => setPct(Number(e.target.value))} /></label>
      )}
      {act.isError && <p className="error small" role="alert">{errorMessage(act.error)}</p>}
      <div className="row"><button type="button" className="primary" disabled={!kind || act.isPending || a.status === "moving"} onClick={save}>Save what I see</button><button type="button" onClick={onClose}>Cancel</button></div>
      {a.status === "moving" && <p className="small notice">The awning is moving. Wait until it has stopped.</p>}
    </>
  );
}
export const ConfirmDialog = ({ a, onClose }: { a: Awning; onClose: () => void }) => <Modal title={`${a.name}: what do you see?`} onClose={onClose}><ConfirmForm a={a} onClose={onClose} /></Modal>;

/** Detailed card, opened from the floor plan. `dialog`: over the page (large screens), otherwise in the phone viewer's own panel. */
export function AwningDetails({ a, w, tz, dialog = false, onClose }: { a: Awning; w: AwningWeather; tz: string; dialog?: boolean; onClose: () => void }) {
  const now = useAwningClock(a.status === "moving"), adult = useAdult();
  const [confirming, setConfirming] = useState(false);
  const inside = confirming ? <ConfirmForm a={a} onClose={() => setConfirming(false)} /> : (
    <>
      {dialog && <AwningPicture a={a} now={now} />}
      <Position a={a} w={w} now={now} />
      <Facts rows={rowsOf(a, tz, now).slice(0, dialog ? undefined : 3)} />
      <Contact a={a} tz={tz} now={now} />
      <div className="row aw-actions">
        {adult && !a.wizard && <button type="button" onClick={() => setConfirming(true)}>Confirm position</button>}
        <Link to="/awnings" className="button-link">Open Awnings</Link>
      </div>
    </>
  );
  if (dialog) return <Modal title={a.name} onClose={onClose}>{inside}</Modal>;
  return (
    <div className="fp-pop tile aw-pop" role="dialog" aria-label={`${a.name} details`}>
      <div className="row"><strong className="grow">{a.name}</strong><button type="button" aria-label="Close" onClick={onClose}>×</button></div>
      {inside}
    </div>
  );
}

/** Wind now and ahead. A forecast is never mixed with what is measured now. */
export function WeatherPanel({ w, tz, now }: { w: AwningWeather; tz: string; now: number }) {
  const mph = (v: number | null) => (v === null || !w.known ? "—" : `${Math.round(v)} mph`);
  const problem = weatherProblem(w);
  return (
    <section className={`tile aw-weather ${w.warning ? `aw-w-${w.warning.severity}` : ""}`}>
      <header className="cc-card-head"><h3>WIND AND WEATHER</h3>{w.warning && <span className="badge aw-c-warn">{w.warning.when === "now" ? "Now" : "Forecast"}</span>}</header>
      {w.warning && <p className="aw-warn-text"><strong>{w.warning.title}.</strong> {w.warning.text}</p>}
      {problem && <p className="notice small">{problem}</p>}
      <div className="cc-stats">
        <div><span className="muted small">Wind now</span><strong>{mph(w.wind_mph)}</strong></div>
        <div><span className="muted small">Gusts now</span><strong>{mph(w.gust_mph)}</strong></div>
        <div><span className="muted small">Forecast, next {w.lookahead_hours} h</span><strong>{mph(w.next_gust_mph)}</strong>
          {w.known && w.next_gust_at && <span className="muted small">strongest gusts, {when(w.next_gust_at, tz, now).toLowerCase().replace(/ (a|p)m/, (x) => x.toUpperCase())}</span>}</div>
      </div>
      {!w.warning && w.known && w.reasons.length > 0 && <p className="small notice">{w.reasons.map((r) => r.text).join(" ")}</p>}
      <p className="muted small">
        {w.observed_at ? `Weather from ${when(w.observed_at, tz, now).replace(/^(T|Y)/, (c) => c.toLowerCase())}. ` : ""}Reminders start at {w.limits.wind_advisory} mph wind or {w.limits.gust_advisory} mph gusts.
        These are your settings, not limits an awning is safe up to. Follow the manufacturer's manual, and bring the awnings in when in doubt.
      </p>
    </section>
  );
}
