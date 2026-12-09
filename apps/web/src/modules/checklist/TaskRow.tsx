import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError, errorMessage, post } from "../../core/api";
import { useMe, useUsers } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { checklistApi, fmtTime, useUserNames } from "./data";
import { SATISFIED, STATE_LABEL, type Task, type TaskState } from "./types";

export function TaskRow({ task, byDef, locked }: { task: Task; byDef: Map<string, Task>; locked: boolean }) {
  const qc = useQueryClient();
  const me = useMe().data!;
  const users = useUsers().data ?? [];
  const name = useUserNames();
  const [open, setOpen] = useState(false);
  const [reasonFor, setReasonFor] = useState<"blocked" | "skipped" | null>(null);
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const waitingFor = task.depends_on.map((d) => byDef.get(d)).filter((t): t is Task => !!t && !SATISFIED.includes(t.state));
  const done = SATISFIED.includes(task.state);
  const canEdit = atLeast(me.role, "member") && !locked;
  const needsAdult = task.safety_critical && !atLeast(me.role, "adult");
  const checkDisabled = busy || !canEdit || (!done && (waitingFor.length > 0 || needsAdult)) || task.state === "skipped";

  const send = async (state: TaskState, note?: string) => {
    setBusy(true);
    setError(null);
    try {
      await post(`${checklistApi}/tasks/${task.id}/state`, { state, version: task.version, note });
      setReasonFor(null);
      setReason("");
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
      // Always reload: on success to show the change, on conflict to show the other person's change.
      qc.invalidateQueries({ queryKey: ["checklist"] });
    }
  };

  const assign = async (userId: string) => {
    try {
      await post(`${checklistApi}/tasks/${task.id}/assign`, { version: task.version, assign_user_id: userId || null });
    } catch (err) {
      setError(err instanceof ApiError ? errorMessage(err) : String(err));
    }
    qc.invalidateQueries({ queryKey: ["checklist"] });
  };

  const assignee = task.assign_user_id ? name(task.assign_user_id) : task.assign_role ? `${task.assign_role[0].toUpperCase()}${task.assign_role.slice(1)}s` : null;

  return (
    <div className={`task state-${task.state}${task.safety_critical ? " safety" : ""}`}>
      <div className="task-main">
        <input
          type="checkbox"
          className="big-check"
          aria-label={`Mark ${task.title} ${done ? "not done" : "done"}`}
          checked={done}
          disabled={checkDisabled}
          onChange={() => send(done ? "pending" : "complete")}
        />
        <button className="task-title" onClick={() => setOpen(!open)} aria-expanded={open}>
          <span className="title">{task.title}</span>
          <span className="task-meta">
            {task.safety_critical && <span className="badge safety-badge">Safety · adult confirms</span>}
            {!task.required && <span className="badge">Optional</span>}
            {assignee && <span className="badge">{assignee}</span>}
            {task.state !== "pending" && (
              <span className={`small state-label ${task.state}`}>
                {STATE_LABEL[task.state]}
                {task.state_by && ` · ${name(task.state_by)}`}
                {task.state_at && ` · ${fmtTime(task.state_at)}`}
                {task.source === "sensor" && " · sensor"}
              </span>
            )}
          </span>
          {waitingFor.length > 0 && !done && <span className="small notice">Waiting for: {waitingFor.map((t) => t.title).join(", ")}</span>}
          {needsAdult && !done && <span className="small muted">An adult must confirm this task.</span>}
          {task.note && <span className="small muted">Note: {task.note}</span>}
        </button>
      </div>
      {error && <p className="error small">{error}</p>}
      {open && (
        <div className="task-detail">
          {task.instructions && <p className="instructions">{task.instructions}</p>}
          {canEdit && (
            <div className="row">
              {task.state !== "in_progress" && !done && <button onClick={() => send("in_progress")} disabled={busy}>Start</button>}
              {task.state !== "blocked" && !done && <button onClick={() => setReasonFor("blocked")}>Blocked…</button>}
              {task.state === "blocked" && <button onClick={() => send("pending")}>Unblock</button>}
              {!task.required && !done && <button onClick={() => setReasonFor("skipped")}>Skip…</button>}
              {task.state === "skipped" && <button onClick={() => send("pending")}>Undo skip</button>}
              {atLeast(me.role, "adult") && (
                <label className="inline">
                  <span className="small muted">Assigned to</span>
                  <select value={task.assign_user_id ?? ""} onChange={(e) => assign(e.target.value)}>
                    <option value="">{task.assign_role ? `Any ${task.assign_role}` : "Anyone"}</option>
                    {users.filter((u) => u.is_active).map((u) => <option key={u.id} value={u.id}>{u.display_name}</option>)}
                  </select>
                </label>
              )}
            </div>
          )}
          {reasonFor && (
            <form className="row" onSubmit={(e) => { e.preventDefault(); send(reasonFor, reason); }}>
              <input className="grow" autoFocus placeholder={reasonFor === "blocked" ? "What is blocking it?" : "Why skip it?"} value={reason} onChange={(e) => setReason(e.target.value)} required />
              <button className="primary" disabled={busy}>{reasonFor === "blocked" ? "Mark blocked" : "Skip task"}</button>
              <button type="button" onClick={() => setReasonFor(null)}>Cancel</button>
            </form>
          )}
        </div>
      )}
    </div>
  );
}
