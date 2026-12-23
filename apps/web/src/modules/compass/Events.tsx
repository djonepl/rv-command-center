import { useState } from "react";
import { useMe } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { since } from "../tbb_power/data";
import { days, pctText, stepName, useEventActions, useTankEvents, useTankUsage } from "./data";
import type { DeviceNow, TankEvent } from "./types";

const KIND_LABEL = { dump: "Dump", refill: "Refill" } as const;

function when(at: string): string {
  return new Date(at).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

/** Usage per tank: last dump (grey/black) or refill (fresh), how long ago, the usual gap, and how fast it filled. */
export function TankUsage({ tanks, now }: { tanks: DeviceNow[]; now: number }) {
  const u = useTankUsage().data;
  if (!u) return <p className="muted">Loading usage…</p>;
  return (
    <div className="cp-usage">
      {tanks.filter((t) => u.tanks[t.key]).map((t) => {
        const x = u.tanks[t.key];
        const last = x.last_event;
        return (
          <div key={t.key} className="tile">
            <strong>{t.name}</strong>
            <div className="cc-stats">
              <div>
                <span className="muted small">Last {x.kind}</span>
                <strong>{last ? since(last.at, now) : "None yet"}</strong>
                {last && <span className="small muted">{last.inferred ? "inferred" : "logged"}</span>}
              </div>
              <div><span className="muted small">Usually every</span><strong>{days(x.average_days_between)}</strong></div>
            </div>
            {x.pending && (
              <p className="small cp-pending">{KIND_LABEL[x.pending.kind]} seen {since(x.pending.at, now)}, confirming.</p>
            )}
            {x.steps_since_event.length > 0 && (
              <p className="small muted">
                Since then: {x.steps_since_event.map((s) => `${stepName(s.level)} after ${days(s.days_after)}`).join(", ")}.
              </p>
            )}
          </div>
        );
      })}
      <p className="muted small cp-usage-note">
        {u.detect_events
          ? `Dumps and refills are inferred when a level change holds for ${u.settle_minutes} minutes (grey/black dropping to empty, fresh rising to 2/3 or full). A grey or black tank going from 2/3 or full straight to empty only needs 10 minutes. The sensors report in steps, so every figure is approximate. Dismiss a wrong guess, or log one by hand.`
          : "Detection is off in the Compass settings; only logged dumps and refills count."}
      </p>
    </div>
  );
}

/** Log a dump or refill by hand, and the list of recent ones (inferred ones can be dismissed). */
export function TankEvents({ tanks }: { tanks: DeviceNow[] }) {
  const me = useMe().data;
  const [showDismissed, setShowDismissed] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const events = useTankEvents(showDismissed).data?.events;
  const usage = useTankUsage().data;
  const waiting = tanks.flatMap((t) => {
    const p = usage?.tanks[t.key]?.pending;
    return p ? [{ ...p, key: t.key, name: t.name }] : [];
  });
  const act = useEventActions(setMsg);
  const loggable = tanks.filter((t) => t.tank_type);
  const [device, setDevice] = useState("");
  const [at, setAt] = useState("");
  const [note, setNote] = useState("");
  const canLog = Boolean(me && atLeast(me.role, "member"));
  const chosen = loggable.find((t) => t.key === device) ?? loggable[0];
  const kind = chosen?.tank_type === "fresh" ? "refill" : "dump";

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!chosen) return;
    setMsg(null);
    act.log.mutate({ device: chosen.key, kind, at: at ? new Date(at).toISOString() : undefined, note },
      { onSuccess: () => { setNote(""); setAt(""); } });
  };
  const mayDelete = (e: TankEvent) => e.source === "manual" && me && (e.created_by === me.id || atLeast(me.role, "admin"));

  return (
    <div className="tile cp-events">
      {canLog && chosen && (
        <form className="row cp-event-form" onSubmit={submit}>
          <label className="field"><span>Tank</span>
            <select value={chosen.key} onChange={(e) => setDevice(e.target.value)}>
              {loggable.map((t) => <option key={t.key} value={t.key}>{t.name}</option>)}
            </select>
          </label>
          <label className="field"><span>When (blank = now)</span>
            <input type="datetime-local" value={at} onChange={(e) => setAt(e.target.value)} />
          </label>
          <label className="field grow"><span>Note</span>
            <input value={note} maxLength={200} onChange={(e) => setNote(e.target.value)} placeholder="e.g. Dump station at the campground" />
          </label>
          <button className="primary" type="submit" disabled={act.log.isPending}>Log {kind}</button>
        </form>
      )}
      {msg && <p className="small notice">{msg}</p>}
      {!events ? <p className="muted">Loading…</p> : events.length + waiting.length === 0 ? <p className="muted small">No dumps or refills recorded yet.</p> : (
        <table className="pt-table small cp-event-table">
          <thead><tr><th>When</th><th>Tank</th><th>Event</th><th>Level</th><th>Source</th><th>Note</th><th /></tr></thead>
          <tbody>
            {waiting.map((p) => (
              <tr key={`waiting-${p.key}`}>
                <td className="nowrap cp-ev-when">{when(p.at)}</td>
                <td className="cp-ev-tank">{p.name}</td>
                <td className="cp-ev-kind">{KIND_LABEL[p.kind]}</td>
                <td className="nowrap cp-ev-level">{pctText(p.from_pct)} → {pctText(p.to_pct)}</td>
                <td className="cp-ev-source"><span className="badge cp-confirming">Confirming</span></td>
                <td className="cp-ev-note muted">Added after {new Date(p.confirm_at).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })} if the level holds</td>
                <td className="cp-ev-act" />
              </tr>
            ))}
            {events.map((e) => (
              <tr key={e.id} className={e.dismissed ? "muted" : ""}>
                <td className="nowrap cp-ev-when">{when(e.at)}</td>
                <td className="cp-ev-tank">{e.device_name ?? e.device_key}</td>
                <td className="cp-ev-kind">{KIND_LABEL[e.kind]}</td>
                <td className="nowrap cp-ev-level">{e.from_pct !== null && e.to_pct !== null ? `${pctText(e.from_pct)} → ${pctText(e.to_pct)}` : "—"}</td>
                <td className="cp-ev-source">{e.inferred ? <span className="badge" title="A best guess from the stepped level history">Inferred</span> : "Logged"}</td>
                <td className="cp-ev-note">{e.note}</td>
                <td className="nowrap cp-ev-act">
                  {canLog && e.inferred && (
                    <button type="button" className="linkish cp-ev-btn" onClick={() => act.dismiss.mutate({ id: e.id, dismissed: !e.dismissed })}>
                      {e.dismissed ? "Restore" : "Not a " + e.kind}
                    </button>
                  )}
                  {mayDelete(e) && <button type="button" className="linkish cp-ev-btn" onClick={() => act.remove.mutate(e.id)}>Delete</button>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <label className="small row"><input type="checkbox" checked={showDismissed} onChange={(e) => setShowDismissed(e.target.checked)} /> Show dismissed guesses</label>
    </div>
  );
}
