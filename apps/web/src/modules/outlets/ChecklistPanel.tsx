import { useState } from "react";
import { useModules } from "../../core/hooks";
import { useChecklistOutlets, useGroupCommand } from "./data";
import { OutletControl } from "./OutletControl";

/**
 * Outlets chosen for the departure checklist, beside it. Nothing here ticks a task: an outlet that reports
 * off may still be plugged in, so unplugging and storing stay checklist tasks people confirm themselves.
 */
export function OutletsChecklistPanel() {
  const on = useModules().data?.find((m) => m.id === "outlets")?.enabled ?? false;
  const q = useChecklistOutlets(on);
  const [msg, setMsg] = useState<string | null>(null);
  const group = useGroupCommand(setMsg);
  if (!on || !q.data || q.data.outlets.length === 0) return null;
  const c = q.data;
  const stillOn = c.outlets.filter((o) => o.state === "on");
  const switchable = c.outlets.filter((o) => !o.critical && o.state === "on" && o.can_control);
  return (
    <details className="tile ol-checklist" open={c.at_auto_off_stage && stillOn.length > 0}>
      <summary className="row">
        <h3>OUTDOOR OUTLETS</h3>
        <span className={`small grow ${stillOn.length ? "notice" : "muted"}`}>
          {stillOn.length ? `${stillOn.map((o) => o.name).join(", ")} still on` : "All listed outlets report off"}
        </span>
      </summary>
      <div className="ol-list">
        {c.outlets.map((o) => (
          <div key={o.key}>
            <OutletControl o={o} compact onError={setMsg} />
            {o.checklist_note && <p className="small muted ol-msg">{o.checklist_note}</p>}
          </div>
        ))}
      </div>
      {switchable.length > 0 && (
        <button type="button" disabled={group.isPending} onClick={() => group.mutate({ group: "_checklist", action: "off" })}>
          Turn off {switchable.length === 1 ? switchable[0].name : `these ${switchable.length} outlets`}
        </button>
      )}
      {c.auto_off_outlets.length > 0 && (
        <p className="small muted">
          Turned off automatically at "{c.auto_off_stage}": {c.outlets.filter((o) => o.auto_off).map((o) => o.name).join(", ")}.
          {c.auto_off_result && ` Done this trip (${c.auto_off_result}).`}
        </p>
      )}
      {msg && <p className="small notice" role="alert">{msg}</p>}
      <p className="small muted">{c.off_note}</p>
    </details>
  );
}
