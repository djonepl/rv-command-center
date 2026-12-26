import { useState } from "react";
import { useMe } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { dayTime, isGrey, useValve } from "./data";
import type { DeviceNow } from "./types";

/** A switch per grey tank: its valve is left open. A note for RV Central only, no valve is operated. */
export function TankValves({ tanks }: { tanks: DeviceNow[] }) {
  const me = useMe().data;
  const [msg, setMsg] = useState<string | null>(null);
  const valve = useValve(setMsg);
  const grey = tanks.filter(isGrey);
  if (grey.length === 0) return null;
  const may = Boolean(me && atLeast(me.role, "member"));
  const ends = grey.find((t) => t.valve_open?.ends_at)?.valve_open?.ends_at;
  return (
    <div className="tile cp-valves">
      <strong>Gray tank valves</strong>
      {grey.map((t) => {
        const busy = valve.isPending && valve.variables.key === t.key;
        const open = busy ? valve.variables.open : Boolean(t.valve_open);
        return (
          <div key={t.key} className="row">
            <div className="grow">
              {t.name}
              {t.valve_open && <div className="small muted">Left open since {dayTime(t.valve_open.since)}</div>}
            </div>
            <label className="switch">
              <input type="checkbox" role="switch" aria-label={`${t.name} valve left open`} checked={open} disabled={!may || busy}
                onChange={(e) => { setMsg(null); valve.mutate({ key: t.key, open: e.target.checked }); }} />
              <span className="cp-valve-state">{open ? "Open" : "Closed"}</span>
            </label>
          </div>
        );
      })}
      {msg && <p className="small notice">{msg}</p>}
      <p className="muted small">
        Turn this on when you leave a gray tank open to the sewer. It pauses the "approaching full" alert and dump tracking for that
        tank. You are still warned if it reads full. It switches back to closed {ends ? `at check-out (${dayTime(ends)})` : "at check-out"} or
        when the RV leaves.
      </p>
    </div>
  );
}
