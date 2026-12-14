import { since } from "../tbb_power/data";
import type { DeviceNow } from "./types";

export const isMotion = (d: DeviceNow) => d.kind === "slide" || d.kind === "awning" || d.kind === "leveler";

/** Slides, awnings and the leveler: what the integration reports, read only. There are no movement controls. */
export function MotionList({ devices, now, lockout }: { devices: DeviceNow[]; now: number; lockout: boolean | null }) {
  const items = devices.filter(isMotion);
  if (items.length === 0) return <p className="muted small">No slides, awnings or leveler are enabled.</p>;
  return (
    <>
      {lockout === true && <p className="small notice">The controller reports the in-motion lockout as active.</p>}
      <ul className="cp-motion">
        {items.map((d) => (
          <li key={d.key} title={d.entity_id}>
            <span className="grow">{d.name}</span>
            <strong className={d.available ? "" : "muted"}>{d.available ? d.state : d.found ? "Unavailable" : "Not found"}</strong>
            {d.last_changed && <span className="small muted">{since(d.last_changed, now)}</span>}
          </li>
        ))}
      </ul>
      <p className="muted small">
        Slide and awning sensors report movement status (such as "Stopped"), not whether they are in or out. Nothing here
        moves equipment, and no checklist task is ticked from it.
      </p>
    </>
  );
}
