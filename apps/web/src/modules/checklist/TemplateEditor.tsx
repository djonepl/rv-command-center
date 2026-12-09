import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError, errorMessage, post, put } from "../../core/api";
import { useMe, useUsers } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { checklistApi, fmtTime, useTemplate, useUserNames } from "./data";
import type { Issue, StageDef, Template, TaskDef, Version } from "./types";

const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "").slice(0, 40) || "item";
const newId = (title: string) => `${slug(title)}-${Math.random().toString(36).slice(2, 6)}`;

interface Draft {
  name: string;
  kind: string;
  description: string;
  stages: StageDef[];
}

function move<T>(list: T[], from: number, to: number): T[] {
  if (to < 0 || to >= list.length) return list;
  const copy = [...list];
  const [item] = copy.splice(from, 1);
  copy.splice(to, 0, item);
  return copy;
}

export function TemplateEditor() {
  const { id = "" } = useParams();
  const template = useTemplate(id);
  const me = useMe().data!;
  const canEdit = atLeast(me.role, "adult");
  const qc = useQueryClient();
  const [draft, setDraft] = useState<Draft | null>(null);
  const [baseVersion, setBaseVersion] = useState(0);
  const [issues, setIssues] = useState<Issue[]>([]);
  const [dirty, setDirty] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [notes, setNotes] = useState("");
  const versions = useQuery<Version[]>({ queryKey: ["checklist", "versions", id], queryFn: () => api(`${checklistApi}/templates/${id}/versions`) });
  const name = useUserNames();

  const load = (t: Template) => {
    setDraft({ name: t.name, kind: t.kind, description: t.description, stages: t.content.stages });
    setBaseVersion(t.draft_version);
    setIssues(t.issues);
    setDirty(false);
  };
  // Load once, and again when someone else saves while we have no local edits.
  useEffect(() => {
    if (template.data && (!dirty || draft === null)) load(template.data);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [template.data]);

  if (!draft || !template.data) return <p className="muted">Loading…</p>;
  const t = template.data;
  const update = (patch: Partial<Draft>) => { setDraft({ ...draft, ...patch }); setDirty(true); };
  const setStages = (stages: StageDef[]) => update({ stages });
  const setStage = (i: number, patch: Partial<StageDef>) => setStages(draft.stages.map((s, j) => (j === i ? { ...s, ...patch } : s)));

  const save = async () => {
    setMessage(null);
    try {
      const saved = await put<Template>(`${checklistApi}/templates/${id}`, { ...draft, content: { stages: draft.stages }, draft_version: baseVersion });
      load(saved);
      qc.setQueryData(["checklist", "template", id], saved);
      qc.invalidateQueries({ queryKey: ["checklist", "templates"] });
      setMessage(saved.issues.length ? "Draft saved. Fix the problems below before publishing." : "Draft saved.");
    } catch (err) {
      if (err instanceof ApiError && err.code === "version_conflict") {
        setMessage("Someone else saved this template while you were editing. Your changes were not saved. Reload to see theirs.");
      } else setMessage(errorMessage(err));
    }
  };
  const publish = async () => {
    setMessage(null);
    try {
      const v = await post<Version>(`${checklistApi}/templates/${id}/publish`, { notes });
      setMessage(`Published version ${v.version}. New travel cycles will use it.`);
      setNotes("");
      qc.invalidateQueries({ queryKey: ["checklist"] });
    } catch (err) {
      setMessage(errorMessage(err));
    }
  };
  const restore = async (version: number) => {
    try {
      const r = await post<Template>(`${checklistApi}/templates/${id}/restore/${version}`);
      load(r);
      setMessage(`Version ${version} copied into the draft.`);
      qc.invalidateQueries({ queryKey: ["checklist"] });
    } catch (err) {
      setMessage(errorMessage(err));
    }
  };

  const allTasks = draft.stages.flatMap((s, si) => s.tasks.map((task) => ({ task, si })));

  return (
    <>
      <p><Link to="/checklist/templates">← All templates</Link></p>
      <div className="tile">
        <div className="row">
          <h2 className="grow">{draft.name || "Untitled"}</h2>
          {t.latest_version ? <span className="badge">Published v{t.latest_version}</span> : <span className="badge">Not published</span>}
          {(dirty || t.draft_dirty) && <span className="badge demo">{dirty ? "Unsaved changes" : "Draft differs from published"}</span>}
        </div>
        <fieldset disabled={!canEdit} className="plain">
          <div className="grid">
            <label className="field"><span>Name</span><input value={draft.name} onChange={(e) => update({ name: e.target.value })} /></label>
            <label className="field">
              <span>Kind</span>
              <input list="template-kinds" value={draft.kind} onChange={(e) => update({ kind: e.target.value })} />
              <datalist id="template-kinds"><option value="overnight" /><option value="full_hookup" /><option value="boondocking" /><option value="storage" /><option value="custom" /></datalist>
            </label>
          </div>
          <label className="field"><span>Description</span><input value={draft.description} onChange={(e) => update({ description: e.target.value })} /></label>
        </fieldset>
      </div>

      {draft.stages.map((stage, si) => (
        <StageEditor
          key={stage.id}
          stage={stage}
          index={si}
          count={draft.stages.length}
          canEdit={canEdit}
          dependable={allTasks.filter((x) => x.si <= si).map((x) => x.task)}
          onChange={(patch) => setStage(si, patch)}
          onMove={(to) => setStages(move(draft.stages, si, to))}
          onRemove={() => confirm(`Remove stage "${stage.name}" and its ${stage.tasks.length} tasks from the draft?`) && setStages(draft.stages.filter((_, j) => j !== si))}
        />
      ))}
      {canEdit && (
        <button onClick={() => setStages([...draft.stages, { id: newId("stage"), name: `Stage ${draft.stages.length + 1}`, description: "", groups: [], tasks: [] }])}>+ Add stage</button>
      )}

      <div className="tile sticky-actions">
        {issues.length > 0 && (
          <div className="notice">
            <strong>Fix before publishing:</strong>
            <ul>{issues.map((i, n) => <li key={n}>{i.message}</li>)}</ul>
          </div>
        )}
        {message && <p className="small">{message}</p>}
        {canEdit && (
          <div className="row">
            <button className="primary" onClick={save} disabled={!dirty}>Save draft</button>
            <input className="grow" placeholder="What changed? (optional, shown in version history)" value={notes} onChange={(e) => setNotes(e.target.value)} />
            <button onClick={publish} disabled={dirty || issues.length > 0 || !t.draft_dirty}>Publish new version</button>
          </div>
        )}
      </div>

      <div className="tile">
        <h3>VERSION HISTORY</h3>
        {versions.data?.length ? versions.data.map((v) => (
          <div key={v.id} className="row list-item small">
            <strong>v{v.version}</strong>
            <span className="grow">{v.notes || <span className="muted">No notes</span>}</span>
            <span className="muted">{fmtTime(v.published_at)} · {name(v.published_by)}</span>
            {canEdit && <button onClick={() => restore(v.version)}>Copy into draft</button>}
          </div>
        )) : <p className="muted">Not published yet.</p>}
      </div>
    </>
  );
}

function StageEditor(props: {
  stage: StageDef; index: number; count: number; canEdit: boolean; dependable: TaskDef[];
  onChange: (patch: Partial<StageDef>) => void; onMove: (to: number) => void; onRemove: () => void;
}) {
  const { stage, index, count, canEdit } = props;
  const [groupsText, setGroupsText] = useState(stage.groups.join(", "));
  const setTasks = (tasks: TaskDef[]) => props.onChange({ tasks });
  const addTask = () =>
    setTasks([...stage.tasks, { id: newId("task"), title: "New task", instructions: "", group: stage.groups[0] ?? null, required: true, safety_critical: false, completion_policy: "manual", depends_on: [], assign_role: null, assign_user_id: null }]);

  return (
    <div className="tile stage-editor">
      <fieldset disabled={!canEdit} className="plain">
        <div className="row">
          <span className="badge">Stage {index + 1}</span>
          <input className="grow stage-name" aria-label="Stage name" value={stage.name} onChange={(e) => props.onChange({ name: e.target.value })} />
          <button type="button" aria-label="Move stage up" onClick={() => props.onMove(index - 1)} disabled={index === 0}>↑</button>
          <button type="button" aria-label="Move stage down" onClick={() => props.onMove(index + 1)} disabled={index === count - 1}>↓</button>
          <button type="button" onClick={props.onRemove}>Remove</button>
        </div>
        <div className="grid">
          <label className="field"><span>Description</span><input value={stage.description} onChange={(e) => props.onChange({ description: e.target.value })} /></label>
          <label className="field">
            <span>Parallel groups (comma separated, e.g. Interior, Exterior)</span>
            <input value={groupsText} onChange={(e) => setGroupsText(e.target.value)} onBlur={() => props.onChange({ groups: groupsText.split(",").map((g) => g.trim()).filter(Boolean) })} />
          </label>
        </div>
        {stage.tasks.map((task, ti) => (
          <TaskEditor
            key={task.id}
            task={task}
            index={ti}
            count={stage.tasks.length}
            groups={stage.groups}
            dependable={props.dependable.filter((d) => d.id !== task.id)}
            onChange={(patch) => setTasks(stage.tasks.map((t, j) => (j === ti ? { ...t, ...patch } : t)))}
            onMove={(to) => setTasks(move(stage.tasks, ti, to))}
            onRemove={() => setTasks(stage.tasks.filter((_, j) => j !== ti))}
          />
        ))}
        {canEdit && <button type="button" onClick={addTask}>+ Add task</button>}
      </fieldset>
    </div>
  );
}

function TaskEditor(props: {
  task: TaskDef; index: number; count: number; groups: string[]; dependable: TaskDef[];
  onChange: (patch: Partial<TaskDef>) => void; onMove: (to: number) => void; onRemove: () => void;
}) {
  const { task, index, count } = props;
  const users = useUsers().data ?? [];
  const [open, setOpen] = useState(task.title === "New task");
  const assignValue = task.assign_user_id ? `user:${task.assign_user_id}` : task.assign_role ? `role:${task.assign_role}` : "";
  const setAssign = (v: string) =>
    props.onChange(v.startsWith("user:") ? { assign_user_id: v.slice(5), assign_role: null } : v.startsWith("role:") ? { assign_role: v.slice(5) as TaskDef["assign_role"], assign_user_id: null } : { assign_role: null, assign_user_id: null });

  return (
    <div className="task-editor">
      <div className="row">
        <button type="button" className="task-title grow" onClick={() => setOpen(!open)} aria-expanded={open}>
          <span className="title">{task.title}</span>
          <span className="task-meta">
            {task.safety_critical && <span className="badge safety-badge">Safety</span>}
            {!task.required && <span className="badge">Optional</span>}
            {task.group && <span className="badge">{task.group}</span>}
            {task.depends_on.length > 0 && <span className="badge">After {task.depends_on.length}</span>}
          </span>
        </button>
        <button type="button" aria-label="Move task up" onClick={() => props.onMove(index - 1)} disabled={index === 0}>↑</button>
        <button type="button" aria-label="Move task down" onClick={() => props.onMove(index + 1)} disabled={index === count - 1}>↓</button>
        <button type="button" aria-label="Remove task" onClick={props.onRemove}>✕</button>
      </div>
      {open && (
        <div className="task-detail">
          <label className="field"><span>Title</span><input value={task.title} onChange={(e) => props.onChange({ title: e.target.value })} /></label>
          <label className="field"><span>Instructions</span><textarea rows={3} value={task.instructions} onChange={(e) => props.onChange({ instructions: e.target.value })} /></label>
          <div className="grid">
            {props.groups.length > 0 && (
              <label className="field">
                <span>Group</span>
                <select value={task.group ?? ""} onChange={(e) => props.onChange({ group: e.target.value || null })}>
                  <option value="">General</option>
                  {props.groups.map((g) => <option key={g} value={g}>{g}</option>)}
                </select>
              </label>
            )}
            <label className="field">
              <span>Assigned to</span>
              <select value={assignValue} onChange={(e) => setAssign(e.target.value)}>
                <option value="">Anyone</option>
                <option value="role:adult">Any adult</option>
                <option value="role:member">Any member</option>
                {users.filter((u) => u.is_active).map((u) => <option key={u.id} value={`user:${u.id}`}>{u.display_name}</option>)}
              </select>
            </label>
            <label className="field">
              <span>Completion</span>
              <select value={task.completion_policy} onChange={(e) => props.onChange({ completion_policy: e.target.value as TaskDef["completion_policy"] })} disabled={task.safety_critical}>
                <option value="manual">A person ticks it</option>
                <option value="sensor_may_complete">A sensor may suggest it (later)</option>
              </select>
            </label>
          </div>
          <div className="row">
            <label className="check"><input type="checkbox" checked={task.required} onChange={(e) => props.onChange({ required: e.target.checked })} disabled={task.safety_critical} /><span>Required</span></label>
            <label className="check">
              <input type="checkbox" checked={task.safety_critical} onChange={(e) => props.onChange(e.target.checked ? { safety_critical: true, required: true, completion_policy: "manual" } : { safety_critical: false })} />
              <span>Safety-critical (an adult must confirm)</span>
            </label>
          </div>
          {props.dependable.length > 0 && (
            <details>
              <summary>Must wait for… ({task.depends_on.length} selected)</summary>
              <div className="dep-list">
                {props.dependable.map((d) => (
                  <label key={d.id} className="check">
                    <input type="checkbox" checked={task.depends_on.includes(d.id)} onChange={(e) => props.onChange({ depends_on: e.target.checked ? [...task.depends_on, d.id] : task.depends_on.filter((x) => x !== d.id) })} />
                    <span>{d.title}</span>
                  </label>
                ))}
              </div>
            </details>
          )}
        </div>
      )}
    </div>
  );
}
