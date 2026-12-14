import { useModules } from "../../core/hooks";
import { HEALTH_CLASS, useChecklistStatus } from "./data";
import type { ChecklistStatusItem } from "./types";

const GROUPS: [ChecklistStatusItem["group"], string][] = [["motion", "Slides, awnings, leveler"], ["tanks", "Tanks"], ["water", "Water"]];

/** Compass readings beside the travel checklist. For reference only: nothing here ticks a task. */
export function CompassChecklistPanel() {
  const on = useModules().data?.find((m) => m.id === "compass")?.enabled ?? false;
  const q = useChecklistStatus(on);
  if (!on || !q.data) return null;
  const c = q.data;
  if (c.items.length === 0 && c.lights_on.length === 0) return null;
  const flagged = c.items.filter((i) => i.severity);
  return (
    <details className="tile cp-checklist">
      <summary className="row">
        <h3>RV STATUS</h3>
        <span className="small muted grow">{flagged.length ? flagged.map((i) => `${i.name}: ${i.text}`).join(" · ") : "Tap for slides, tanks and water"}</span>
        <span className={`badge ${HEALTH_CLASS[c.health.status]}`}>{c.health.label}</span>
        {c.in_motion_lockout === true && <span className="badge ds-stale">In-motion lockout</span>}
      </summary>
      {GROUPS.map(([g, label]) => {
        const items = c.items.filter((i) => i.group === g);
        return items.length === 0 ? null : (
          <div key={g}>
            <span className="muted small">{label}</span>
            <ul className="cp-motion">
              {items.map((i) => (
                <li key={i.key} className={i.severity ? `lvl-${i.severity}` : ""}>
                  <span className="grow">{i.name}</span><strong className={i.available ? "" : "muted"}>{i.text}</strong>
                </li>
              ))}
            </ul>
          </div>
        );
      })}
      <p className="small">Lights on: {c.lights_on.length ? c.lights_on.join(", ") : "none"}</p>
      <p className="muted small">
        From Compass Connect, for reference only. Nothing here ticks a checklist task. Slide and awning sensors show movement
        status (such as "Stopped"), not whether they are in or out, so check them yourself.
      </p>
    </details>
  );
}
