import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, put } from "../../core/api";
import type { ListSummary } from "./types";

interface Values { default_list: string; lists: string[]; hidden_lists: string[] }

/** Which lists show, which one is the default, and extra todo lists that Buy Me a Pie discovery would not find. */
export function ShoppingListsSettings() {
  const qc = useQueryClient();
  const settings = useQuery<{ values: Values }>({ queryKey: ["module-settings", "shopping"], queryFn: () => api("/api/modules/shopping/settings") });
  const found = useQuery<{ lists: ListSummary[] }>({ queryKey: ["shopping", "discovered"], queryFn: () => api("/api/shopping/discovered") });
  const [draft, setDraft] = useState<Values | null>(null);
  const [extra, setExtra] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const v = draft ?? settings.data?.values;
  if (!v) return <p className="muted">Loading lists…</p>;
  const set = (next: Partial<Values>) => { setDraft({ ...v, ...next }); setMsg(null); };
  const save = async () => {
    try {
      const r = await put<{ values: Values }>("/api/modules/shopping/settings", { default_list: v.default_list, lists: v.lists, hidden_lists: v.hidden_lists });
      qc.setQueryData(["module-settings", "shopping"], r);
      qc.invalidateQueries({ queryKey: ["shopping"] });
      setDraft(null);
      setMsg("Saved.");
    } catch (err) {
      setMsg(errorMessage(err));
    }
  };
  const lists = found.data?.lists ?? [];
  const ids = new Set(lists.map((l) => l.entity_id));
  return (
    <div className="settings">
      <h4>Lists</h4>
      <p className="muted small">Buy Me a Pie lists are found automatically from Home Assistant. Hide the ones the family doesn't use here.</p>
      <ul className="cc-sensors">
        {lists.map((l) => (
          <li key={l.entity_id} className="row">
            <span className="grow">{l.name}<br /><span className="muted small mono">{l.entity_id}{l.source === "configured" ? " · added by hand" : ""}{l.present ? "" : " · not in Home Assistant"}</span></span>
            <label className="check small"><input type="radio" name="sh-default" checked={v.default_list === l.entity_id} onChange={() => set({ default_list: l.entity_id })} /> Default</label>
            <label className="check small"><input type="checkbox" checked={!v.hidden_lists.includes(l.entity_id)}
              onChange={(e) => set({ hidden_lists: e.target.checked ? v.hidden_lists.filter((x) => x !== l.entity_id) : [...v.hidden_lists, l.entity_id] })} /> Shown</label>
            {v.lists.includes(l.entity_id) && <button type="button" onClick={() => set({ lists: v.lists.filter((x) => x !== l.entity_id) })}>Remove</button>}
          </li>
        ))}
        {v.lists.filter((e) => !ids.has(e)).map((e) => (
          <li key={e} className="row"><span className="grow mono small">{e} (saved after you press Save)</span><button type="button" onClick={() => set({ lists: v.lists.filter((x) => x !== e) })}>Remove</button></li>
        ))}
      </ul>
      <div className="row">
        <input className="grow" placeholder="todo.another_list" value={extra} onChange={(e) => setExtra(e.target.value)} aria-label="Add a todo list entity" />
        <button type="button" disabled={!extra.trim().startsWith("todo.")} onClick={() => { set({ lists: [...v.lists, extra.trim()] }); setExtra(""); }}>Add list</button>
      </div>
      <div className="row"><button type="button" className="primary" disabled={!draft} onClick={save}>Save lists</button>{msg && <span className="small">{msg}</span>}</div>
    </div>
  );
}
