import { useState } from "react";
import { failureText, isPending, minutesLabel, stateLabel, TIMER_MINUTES, untilLabel, useOutletCommand, useTimers } from "./data";
import { OutletIcon } from "./OutletIcon";
import type { OutletNow, OutletsNow } from "./types";

/**
 * One outlet: icon, name, state and a switch that sends an explicit turn_on or turn_off.
 * While Home Assistant has not confirmed, the switch shows the requested state as pending and is locked.
 * Unavailable outlets are marked and cannot be switched. Critical outlets ask before turning off.
 */
export function OutletControl({ o, data, compact = false, onError }: {
  o: OutletNow; data?: OutletsNow; compact?: boolean; onError: (m: string) => void;
}) {
  const cmd = useOutletCommand(onError);
  const [confirm, setConfirm] = useState(false);
  const [more, setMore] = useState(false);
  const pending = isPending(o);
  const on = o.state === "on";
  const target: "on" | "off" = on ? "off" : "on";
  const failure = failureText(o);
  const na = o.state === "unavailable" || o.state === "missing";
  const timer = data?.timers.find((t) => t.outlet === o.key);
  const press = () => {
    if (o.critical && target === "off") { setConfirm(true); return; }
    cmd.mutate({ key: o.key, action: target });
  };
  const title = o.can_control ? `Turn ${target} ${o.name}` : o.control_blocked ?? undefined;
  return (
    <div className={`ol ol-${o.state} ${pending ? "ol-pending" : ""} ${compact ? "ol-compact" : ""}`}>
      <div className="ol-row">
        <span className="ol-badge-icon"><OutletIcon name={o.icon} size={compact ? 22 : 26} /></span>
        <span className="ol-text grow">
          <strong>{o.name}{o.critical && <span className="badge ol-critical" title="Powers critical equipment">Critical</span>}</strong>
          <span className={`small ${na ? "notice" : "muted"}`}>
            {stateLabel(o)}{pending && <span className="spinner" aria-label="Waiting for Home Assistant" />}
            {timer && <> · {timer.action === "off" ? "off" : "on"} in {untilLabel(timer.due_at)}</>}
          </span>
        </span>
        {!compact && data?.settings.can_schedule && o.available && (
          <button type="button" className="ol-more" aria-expanded={more} aria-label={`${o.name} timer`} onClick={() => setMore(!more)}>⏱</button>
        )}
        <button type="button" role="switch" aria-checked={o.state === "on" ? true : o.state === "off" ? false : undefined}
          aria-label={`${o.name}: ${stateLabel(o)}`} title={title}
          className={`ol-switch ${on ? "on" : ""} ${pending ? `to-${o.pending!.action}` : ""}`}
          disabled={!o.can_control || cmd.isPending} onClick={press}>
          <i />
        </button>
      </div>
      {confirm && (
        <div className="ol-confirm small">
          <span className="grow">{o.name} powers critical equipment. Turn it off?</span>
          <button type="button" className="danger" onClick={() => { setConfirm(false); cmd.mutate({ key: o.key, action: "off", confirm_critical: true }); }}>Turn off</button>
          <button type="button" onClick={() => setConfirm(false)}>Cancel</button>
        </div>
      )}
      {more && data && <TimerMenu o={o} data={data} onError={onError} onClose={() => setMore(false)} />}
      {failure && <p className="small notice ol-msg" role="status">{failure}</p>}
      {!compact && !o.can_control && o.control_blocked && !pending && !na && <p className="small muted ol-msg">{o.control_blocked}</p>}
    </div>
  );
}

/** Countdown: turn on or off after a while. Runs on the RV Central server, so the screen can be closed. */
function TimerMenu({ o, data, onError, onClose }: { o: OutletNow; data: OutletsNow; onError: (m: string) => void; onClose: () => void }) {
  const t = useTimers(onError);
  const existing = data.timers.find((x) => x.outlet === o.key);
  const [action, setAction] = useState<"on" | "off">(o.state === "on" ? "off" : "on");
  return (
    <div className="ol-timer small">
      {existing ? (
        <div className="row">
          <span className="grow">Turns {existing.action} in {untilLabel(existing.due_at)} ({new Date(existing.due_at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })})</span>
          <button type="button" onClick={() => t.cancel.mutate(existing.id)}>Cancel countdown</button>
        </div>
      ) : null}
      <div className="row">
        <span>Turn</span>
        <div className="seg" role="radiogroup" aria-label="Action">
          {(["off", "on"] as const).filter((a) => !(a === "off" && o.critical)).map((a) => (
            <button key={a} type="button" role="radio" aria-checked={action === a} className={action === a ? "active" : ""} onClick={() => setAction(a)}>{a}</button>
          ))}
        </div>
        <span>in</span>
        {TIMER_MINUTES.map((m) => (
          <button key={m} type="button" onClick={() => t.add.mutate({ key: o.key, action, minutes: m }, { onSuccess: onClose })}>{minutesLabel(m)}</button>
        ))}
      </div>
    </div>
  );
}
