import { since } from "../tbb_power/data";
import { runtime, useCommand } from "./data";
import type { DeviceNow } from "./types";

const ICON: Record<string, string> = {
  water_pump: "M12 3c3 4 6 7 6 10.5A6 6 0 0 1 6 13.5C6 10 9 7 12 3z",
  tank_heater: "M8 4c-1.5 2 1.5 3 0 5m4-5c-1.5 2 1.5 3 0 5m4-5c-1.5 2 1.5 3 0 5M4 13h16v5a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2z",
};

/** Water pump or tank heater: state, switch, availability, last change and run time. Kept apart from lighting. */
export function UtilityTile({ d, now, onError }: { d: DeviceNow; now: number; onError: (m: string) => void }) {
  const cmd = useCommand(onError);
  const pending = d.pending?.status === "sent";
  const on = pending ? d.pending!.action === "on" : d.is_on;
  const failed = d.pending && d.pending.status !== "sent" ? d.pending : null;
  return (
    <div className={`util ${on ? "util-on" : ""} ${d.available ? "" : "light-na"}`}>
      <div className="row">
        <svg width="30" height="30" viewBox="0 0 24 24" className="util-icon" aria-hidden="true"><path d={ICON[d.kind] ?? ICON.water_pump} /></svg>
        <div className="grow">
          <strong>{d.name}</strong>
          <div className="small muted">
            {!d.available ? (d.found ? "Unavailable" : "Not found in Home Assistant") : on == null ? "Unknown" : on ? "On" : "Off"}
            {pending && <span className="spinner" aria-label="Sending" />}
            {d.available && d.last_changed && ` · changed ${since(d.last_changed, now)}`}
          </div>
        </div>
        <label className="switch">
          <input type="checkbox" role="switch" aria-label={`${d.name} on`} checked={Boolean(on)} disabled={!d.can_control || pending}
            title={d.control_blocked?.message ?? undefined}
            onChange={(e) => cmd.mutate({ key: d.key, action: e.target.checked ? "on" : "off" })} />
          <span>{on ? "On" : "Off"}</span>
        </label>
      </div>
      <div className="small muted util-meta">
        {d.on_since ? `On since ${new Date(d.on_since).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })} · ` : ""}
        On {runtime(d.on_seconds_24h)} in the last 24 h
      </div>
      {failed && <p className="small notice">{failed.status === "failed" ? "Command failed" : "Not confirmed"}: {failed.error}</p>}
      {!d.can_control && d.control_blocked && d.available && <p className="small muted">{d.control_blocked.message}</p>}
    </div>
  );
}
