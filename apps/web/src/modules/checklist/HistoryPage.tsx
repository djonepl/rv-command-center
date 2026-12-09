import { Link, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../core/api";
import { checklistApi, fmtDuration, fmtTime, useHistory, useUserNames } from "./data";
import { STATE_LABEL, type Cycle, type CycleEvent } from "./types";

export function HistoryPage() {
  const history = useHistory();
  const name = useUserNames();
  return (
    <div className="tile list">
      {history.data?.length === 0 && <p className="muted">No finished travel cycles yet. Finished and cancelled cycles appear here.</p>}
      {history.data?.map((c) => (
        <div key={c.id} className="list-item row">
          <div className="grow">
            <Link to={`/checklist/history/${c.id}`}><strong>{c.name}</strong></Link>{" "}
            {c.status === "cancelled" && <span className="badge demo">Cancelled</span>}
            <div className="small muted">
              {c.template_name} v{c.template_version} · {fmtTime(c.started_at)} to {fmtTime(c.finished_at)} · {fmtDuration(c.started_at, c.finished_at)} · {c.tasks_done}/{c.tasks_total} tasks
              {c.finished_by && ` · ${c.status === "cancelled" ? "cancelled" : "finished"} by ${name(c.finished_by)}`}
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}

const EVENT_LABEL: Record<string, string> = {
  "cycle.started": "Cycle started",
  "cycle.completed": "Cycle finished and archived",
  "cycle.cancelled": "Cycle cancelled",
  "stage.completed": "Stage completed",
  "task.assigned": "Task reassigned",
  "task.invalidated": "Reset after a prerequisite was reopened",
};

export function CycleDetailPage() {
  const { id = "" } = useParams();
  const name = useUserNames();
  const cycle = useQuery<Cycle>({ queryKey: ["checklist", "cycle", id], queryFn: () => api(`${checklistApi}/cycles/${id}`) });
  const events = useQuery<CycleEvent[]>({ queryKey: ["checklist", "events", id], queryFn: () => api(`${checklistApi}/cycles/${id}/events`) });
  if (!cycle.data) return <p className="muted">Loading…</p>;
  const c = cycle.data;
  const taskTitle = new Map(c.stages.flatMap((s) => s.tasks).map((t) => [t.id, t.title]));

  return (
    <>
      <p><Link to="/checklist/history">← History</Link></p>
      <div className="tile">
        <h3>{c.template_name.toUpperCase()} V{c.template_version} · {c.status.toUpperCase()}</h3>
        <div className="metric small-metric">{c.name}</div>
        <p className="muted">
          Started {fmtTime(c.started_at)} by {name(c.started_by)}
          {c.finished_at && ` · ended ${fmtTime(c.finished_at)} by ${name(c.finished_by)} · ${fmtDuration(c.started_at, c.finished_at)}`}
        </p>
        {c.cancel_reason && <p className="notice">Cancelled: {c.cancel_reason}</p>}
        {c.notes && <p>Notes: {c.notes}</p>}
        <div className="row">
          <a href={`${checklistApi}/cycles/${c.id}/export?format=csv`}>Export CSV</a>
          <a href={`${checklistApi}/cycles/${c.id}/export?format=json`}>Export JSON</a>
        </div>
      </div>
      {c.stages.map((s) => (
        <div key={s.id} className="tile">
          <div className="row">
            <h3 className="grow">{s.name.toUpperCase()}</h3>
            {s.completed_at && <span className="small muted">Completed {fmtTime(s.completed_at)} · {name(s.completed_by)}</span>}
          </div>
          {s.tasks.map((t) => (
            <div key={t.id} className="row list-item small">
              <span className="grow">{t.title}{t.safety_critical && " (safety)"}</span>
              <span className={`state-label ${t.state}`}>{STATE_LABEL[t.state]}</span>
              <span className="muted">{name(t.state_by)} {fmtTime(t.state_at)}</span>
            </div>
          ))}
        </div>
      ))}
      <div className="tile">
        <h3>TIMELINE</h3>
        {events.data?.map((e) => (
          <div key={e.id} className="row list-item small">
            <span className="muted nowrap">{fmtTime(e.at)}</span>
            <span className="grow">
              {EVENT_LABEL[e.kind] ?? `${e.task_id ? taskTitle.get(e.task_id) : ""}: ${STATE_LABEL[e.from_state as keyof typeof STATE_LABEL] ?? e.from_state} → ${STATE_LABEL[e.to_state as keyof typeof STATE_LABEL] ?? e.to_state}`}
              {e.kind === "task.invalidated" && e.task_id && `: ${taskTitle.get(e.task_id)}`}
              {e.note && e.kind !== "task.assigned" && <span className="muted"> · {e.note}</span>}
            </span>
            <span>{name(e.actor_id)}</span>
          </div>
        ))}
      </div>
    </>
  );
}
