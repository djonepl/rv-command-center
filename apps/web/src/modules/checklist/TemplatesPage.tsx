import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { errorMessage, post } from "../../core/api";
import { useMe } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { checklistApi, fmtTime, useTemplates } from "./data";
import type { Template, TemplateSummary } from "./types";

export function TemplatesPage() {
  const me = useMe().data!;
  const qc = useQueryClient();
  const navigate = useNavigate();
  const [showArchived, setShowArchived] = useState(false);
  const templates = useTemplates(showArchived);
  const [error, setError] = useState<string | null>(null);
  const canEdit = atLeast(me.role, "adult");

  const run = async (fn: () => Promise<unknown>) => {
    setError(null);
    try {
      await fn();
    } catch (err) {
      setError(errorMessage(err));
    }
    qc.invalidateQueries({ queryKey: ["checklist"] });
  };
  const create = () =>
    run(async () => {
      const t = await post<Template>(`${checklistApi}/templates`, {
        name: "New template",
        kind: "custom",
        content: { stages: [{ id: "stage-1", name: "First stage", description: "", groups: [], tasks: [] }] },
      });
      navigate(`/checklist/templates/${t.id}`);
    });

  return (
    <>
      <div className="row">
        <p className="muted grow">Templates define the stages and tasks of a travel cycle. Edits are saved as a draft; publishing creates a new version. Running and past cycles keep the version they started with.</p>
        {canEdit && <button onClick={() => run(() => post(`${checklistApi}/templates/demo`))}>Add examples</button>}
        {canEdit && <button className="primary" onClick={create}>New template</button>}
      </div>
      {error && <p className="error">{error}</p>}
      <div className="tile list">
        {templates.data?.length === 0 && <p className="muted">No templates yet.</p>}
        {templates.data?.map((t: TemplateSummary) => (
          <div key={t.id} className="list-item row">
            <div className="grow">
              <Link to={`/checklist/templates/${t.id}`}><strong>{t.name}</strong></Link>{" "}
              {t.is_default && <span className="badge">Default</span>} {t.archived && <span className="badge">Archived</span>}
              <div className="small muted">
                {t.latest_version ? `Published v${t.latest_version}` : "Not published yet"}
                {t.draft_dirty && t.latest_version ? " · unpublished changes" : ""} · edited {fmtTime(t.updated_at)}
              </div>
              {t.description && <div className="small muted">{t.description}</div>}
            </div>
            {canEdit && !t.archived && !t.is_default && t.latest_version && <button onClick={() => run(() => post(`${checklistApi}/templates/${t.id}/default`))}>Make default</button>}
            {canEdit && <button onClick={() => run(async () => { const c = await post<Template>(`${checklistApi}/templates/${t.id}/duplicate`); navigate(`/checklist/templates/${c.id}`); })}>Duplicate</button>}
            {canEdit && <button onClick={() => run(() => post(`${checklistApi}/templates/${t.id}/archive?archived=${!t.archived}`))}>{t.archived ? "Restore" : "Archive"}</button>}
          </div>
        ))}
      </div>
      <label className="check"><input type="checkbox" checked={showArchived} onChange={(e) => setShowArchived(e.target.checked)} /><span>Show archived templates</span></label>
    </>
  );
}
