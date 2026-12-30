import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { errorMessage, post } from "../../core/api";
import { useMe, useUsers } from "../../core/hooks";
import { atLeast, type User } from "../../core/types";
import { TaskRow } from "./TaskRow";
import { CompassChecklistPanel } from "../compass/ChecklistPanel";
import { AwningsChecklistPanel } from "../awnings/ChecklistPanel";
import { OutletsChecklistPanel } from "../outlets/ChecklistPanel";
import { checklistApi, fmtDuration, fmtTime, useActiveCycle, useHistory, useTemplates, useUserNames } from "./data";
import { SATISFIED, type Cycle, type Stage, type Task } from "./types";

const pct = (n: number, d: number) => (d === 0 ? 0 : Math.round((n / d) * 100));

export function TodayPage() {
  const active = useActiveCycle();
  if (active.isLoading) return <p className="muted">Loading…</p>;
  return active.data ? <ActiveCycle cycle={active.data} /> : <Camped />;
}

function Camped() {
  const me = useMe().data!;
  const qc = useQueryClient();
  const templates = useTemplates();
  const history = useHistory();
  const published = (templates.data ?? []).filter((t) => t.latest_version !== null);
  const [templateId, setTemplateId] = useState("");
  const [name, setName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const chosen = templateId || published.find((t) => t.is_default)?.id || published[0]?.id || "";
  const last = history.data?.[0];

  const start = async () => {
    setError(null);
    try {
      await post(`${checklistApi}/cycles`, { template_id: chosen, name: name || null });
      qc.invalidateQueries({ queryKey: ["checklist"] });
    } catch (err) {
      setError(errorMessage(err));
    }
  };
  const addDemo = async () => {
    try {
      await post(`${checklistApi}/templates/demo`);
      qc.invalidateQueries({ queryKey: ["checklist"] });
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  return (
    <div className="grid">
      <div className="tile">
        <h3>CURRENT MODE</h3>
        <div className="metric">Camped</div>
        <p className="muted">No travel cycle is running. Start one when you begin preparing for the next departure.</p>
        {published.length === 0 ? (
          <>
            <p>There are no published checklist templates yet.</p>
            {atLeast(me.role, "adult") && (
              <div className="row">
                <button className="primary" onClick={addDemo}>Add example templates</button>
                <Link to="/checklist/templates">Create your own</Link>
              </div>
            )}
          </>
        ) : atLeast(me.role, "adult") ? (
          <>
            <label className="field">
              <span>Template</span>
              <select value={chosen} onChange={(e) => setTemplateId(e.target.value)}>
                {published.map((t) => <option key={t.id} value={t.id}>{t.name} (v{t.latest_version}){t.is_default ? " · default" : ""}</option>)}
              </select>
            </label>
            <label className="field">
              <span>Name (optional)</span>
              <input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Leaving the lake campground" />
            </label>
            <button className="primary" onClick={start} disabled={!chosen}>Start travel cycle</button>
          </>
        ) : (
          <p className="muted">An adult starts the next travel cycle.</p>
        )}
        {error && <p className="error">{error}</p>}
      </div>
      {last && (
        <div className="tile">
          <h3>LAST CYCLE</h3>
          <div className="metric small-metric">{last.name}</div>
          <p className="muted">
            {last.status === "completed" ? "Completed" : "Cancelled"} {fmtTime(last.finished_at)} · took {fmtDuration(last.started_at, last.finished_at)}
          </p>
          <Link to={`/checklist/history/${last.id}`}>View details</Link>
        </div>
      )}
    </div>
  );
}

function matchesPerson(task: Task, filter: string, users: User[]) {
  if (filter === "all") return true;
  const user = users.find((u) => u.id === filter);
  if (!user) return true;
  if (task.assign_user_id) return task.assign_user_id === user.id;
  if (task.assign_role) return task.assign_role === user.role || (task.assign_role === "adult" && user.role === "admin");
  return true; // unassigned tasks are for anyone
}

function ActiveCycle({ cycle }: { cycle: Cycle }) {
  const me = useMe().data!;
  const users = useUsers().data ?? [];
  const name = useUserNames();
  const qc = useQueryClient();
  const allDone = cycle.current_stage >= cycle.stage_count;
  const [selected, setSelected] = useState<number | null>(null);
  const [person, setPerson] = useState<string>("all");
  const [group, setGroup] = useState<string>("all");
  const [error, setError] = useState<string | null>(null);
  const [finishNotes, setFinishNotes] = useState("");
  const [cancelReason, setCancelReason] = useState<string | null>(null);

  const stageIndex = selected ?? Math.min(cycle.current_stage, cycle.stage_count - 1);
  const stage: Stage = cycle.stages[stageIndex];
  const byDef = useMemo(() => new Map(cycle.stages.flatMap((s) => s.tasks).map((t) => [t.task_def_id, t])), [cycle]);
  const tasks = stage.tasks.filter((t) => matchesPerson(t, person, users) && (group === "all" || (t.group ?? "General") === group));
  const groups = stage.groups.length ? [...stage.groups, ...(stage.tasks.some((t) => !t.group) ? ["General"] : [])] : [];
  const openRequired = stage.tasks.filter((t) => t.required && !SATISFIED.includes(t.state));
  const blocked = cycle.stages.flatMap((s) => s.tasks).filter((t) => t.state === "blocked");
  const next = cycle.stages[cycle.current_stage + 1];

  const act = async (path: string, body?: unknown) => {
    setError(null);
    try {
      await post(`${checklistApi}/cycles/${cycle.id}/${path}`, body);
      setSelected(null);
    } catch (err) {
      setError(errorMessage(err));
    }
    qc.invalidateQueries({ queryKey: ["checklist"] });
  };

  return (
    <>
      <div className="tile">
        <div className="row">
          <div className="grow">
            <h3>TRAVEL CYCLE · {cycle.template_name.toUpperCase()} V{cycle.template_version}</h3>
            <div className="metric">{allDone ? "All stages complete" : cycle.stages[cycle.current_stage].name}</div>
            <p className="muted">
              {allDone ? "Finish to archive this cycle and return to camped." : `Stage ${cycle.current_stage + 1} of ${cycle.stage_count}${next ? ` · next: ${next.name}` : " · last stage"}`}
              {" · "}started {fmtTime(cycle.started_at)} by {name(cycle.started_by)}
            </p>
          </div>
          <div className="progress-num">{pct(cycle.tasks_done, cycle.tasks_total)}%</div>
        </div>
        <div className="bar"><i style={{ width: `${pct(cycle.tasks_done, cycle.tasks_total)}%` }} /></div>
        {blocked.length > 0 && <p className="notice small">Blocked: {blocked.map((t) => `${t.title} (${t.note})`).join("; ")}</p>}
        <nav className="stage-strip" aria-label="Stages">
          {cycle.stages.map((s, i) => (
            <button key={s.id} className={`${i === stageIndex ? "active" : ""} stage-${s.status}`} onClick={() => setSelected(i)}>
              <span aria-hidden="true">{s.status === "complete" ? "✓" : s.status === "active" ? "●" : "○"}</span> {s.name}
            </button>
          ))}
        </nav>
      </div>
      <AwningsChecklistPanel />
      <CompassChecklistPanel />
      <OutletsChecklistPanel />

      {allDone ? (
        <div className="tile">
          <h3>FINISH SETUP</h3>
          <p>Everything is checked. Finishing archives this cycle in History and returns the checklist to camped. The next departure starts with a fresh, unchecked list.</p>
          {atLeast(me.role, "adult") ? (
            <>
              <label className="field"><span>Notes for history (optional)</span><input value={finishNotes} onChange={(e) => setFinishNotes(e.target.value)} /></label>
              <button className="primary" onClick={() => act("finish", { notes: finishNotes })}>Finish and archive</button>
            </>
          ) : <p className="muted">An adult finishes the cycle.</p>}
        </div>
      ) : (
        <div className="tile">
          <div className="row">
            <h2 className="grow">{stage.name}</h2>
            <select aria-label="Show tasks for" value={person} onChange={(e) => setPerson(e.target.value)}>
              <option value="all">Everyone</option>
              <option value={me.id}>My tasks</option>
              {users.filter((u) => u.is_active && u.id !== me.id).map((u) => <option key={u.id} value={u.id}>{u.display_name}</option>)}
            </select>
          </div>
          {stage.description && <p className="muted">{stage.description}</p>}
          {groups.length > 0 && (
            <div className="row chips">
              {["all", ...groups].map((g) => <button key={g} className={group === g ? "active" : ""} onClick={() => setGroup(g)}>{g === "all" ? "All groups" : g}</button>)}
            </div>
          )}
          {groups.length > 0 && group === "all" ? (
            <div className="group-columns">
              {groups.map((g) => {
                const inGroup = tasks.filter((t) => (t.group ?? "General") === g);
                return inGroup.length ? (
                  <section key={g}>
                    <h3>{g.toUpperCase()}</h3>
                    {inGroup.map((t) => <TaskRow key={t.id} task={t} byDef={byDef} locked={stage.status === "complete"} />)}
                  </section>
                ) : null;
              })}
            </div>
          ) : (
            tasks.map((t) => <TaskRow key={t.id} task={t} byDef={byDef} locked={stage.status === "complete"} />)
          )}
          {tasks.length === 0 && <p className="muted">No tasks for this filter.</p>}
          <p className="notice small">Example tasks are not approved safety procedures. Edit templates to match your RV.</p>
          {stage.status === "active" && (
            <div className="row stage-actions">
              <span className="grow muted small">
                {openRequired.length ? `${openRequired.length} required task${openRequired.length > 1 ? "s" : ""} left in this stage` : "All required tasks are done."}
              </span>
              <button className="primary" disabled={openRequired.length > 0 || !atLeast(me.role, "member")} onClick={() => act(`stages/${stage.id}/complete`)}>
                Complete stage
              </button>
            </div>
          )}
          {stage.status === "complete" && <p className="good small">Completed {fmtTime(stage.completed_at)} by {name(stage.completed_by)}</p>}
        </div>
      )}
      {error && <p className="error">{error}</p>}
      {atLeast(me.role, "admin") && (
        <div className="tile">
          {cancelReason === null ? (
            <button onClick={() => setCancelReason("")}>Cancel this travel cycle…</button>
          ) : (
            <form onSubmit={(e) => { e.preventDefault(); act("cancel", { reason: cancelReason }); setCancelReason(null); }}>
              <label className="field"><span>Why is it being cancelled? It stays in history.</span><input value={cancelReason} onChange={(e) => setCancelReason(e.target.value)} minLength={3} required autoFocus /></label>
              <div className="row"><button type="button" onClick={() => setCancelReason(null)}>Keep cycle</button><button className="danger">Cancel cycle</button></div>
            </form>
          )}
        </div>
      )}
    </>
  );
}
