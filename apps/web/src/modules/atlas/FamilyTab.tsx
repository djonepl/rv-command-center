import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, post, put } from "../../core/api";
import { useAtlasAction, useFamily } from "./data";
import type { FamilyRole, Member } from "./types";

const ROLE: Record<FamilyRole, string> = { adult: "Adult", child: "Child", pet: "Pet" };
const NEW: Omit<Member, "id"> = { name: "", spoken_name: "", pronunciation: "", role: "adult", relationship: "", language: "en", address_by_name: true, user_id: null };

/** The people and pets Atlas may address by name. */
export function FamilyTab() {
  const q = useFamily();
  const [open, setOpen] = useState<string | null>(null); // a profile's id, or "new"
  const [msg, setMsg] = useState<string | null>(null);
  const items = q.data?.items;
  return (
    <div className="tile">
      <h3>FAMILY PROFILES</h3>
      <p className="muted small">Atlas calls everyone “humans”. Atlas uses a name only when a message is for that person or that person talks to him, and never assumes who caused something. Names stay on the RV's server.</p>
      {msg && <p className="notice small" role="status">{msg}</p>}
      {!items ? <p className="muted">{q.isError ? "Not available." : "Loading…"}</p> : items.map((m) => (open === m.id
        ? <Profile key={m.id} member={m} onMessage={setMsg} onClose={() => setOpen(null)} />
        : (
          <div key={m.id} className="row an-dest">
            <span className="grow"><strong>{m.name}</strong> <span className="badge">{ROLE[m.role]}</span><br />
              <span className="muted small">{[m.relationship, m.spoken_name && `called ${m.spoken_name}`, m.pronunciation && `spoken as “${m.pronunciation}”`,
                m.language === "pl" && "prefers Polish", !m.address_by_name && "not addressed by name"].filter(Boolean).join(" · ") || "Called by this name"}</span></span>
            <button type="button" onClick={() => { setOpen(m.id); setMsg(null); }}>Edit</button>
          </div>
        )))}
      {open === "new" ? <Profile onMessage={setMsg} onClose={() => setOpen(null)} />
        : <button type="button" onClick={() => { setOpen("new"); setMsg(null); }}>Add a profile</button>}
    </div>
  );
}

function Profile({ member, onMessage, onClose }: { member?: Member; onMessage: (m: string | null) => void; onClose: () => void }) {
  const [d, setD] = useState<Omit<Member, "id">>(member ?? NEW);
  const users = useQuery<{ id: string; display_name: string }[]>({ queryKey: ["users"], queryFn: () => api("/api/users") }).data ?? [];
  const upd = (p: Partial<Member>) => setD({ ...d, ...p });
  const save = useAtlasAction((_: void) => (member ? put(`/api/atlas/family/${member.id}`, d) : post("/api/atlas/family", d)), onMessage, onClose);
  const remove = useAtlasAction((_: void) => api(`/api/atlas/family/${member?.id}`, { method: "DELETE" }), onMessage, onClose);
  return (
    <form className="at-profile" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
      <div className="at-fields">
        <label className="field"><span>Name</span><input required maxLength={60} value={d.name} onChange={(e) => upd({ name: e.target.value })} /></label>
        <label className="field"><span>Role</span><select value={d.role} onChange={(e) => upd({ role: e.target.value as FamilyRole })}>{Object.entries(ROLE).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
        <label className="field"><span>Relationship (optional)</span><input maxLength={60} value={d.relationship} placeholder="Son" onChange={(e) => upd({ relationship: e.target.value })} /></label>
        <label className="field"><span>Spoken name (optional)</span><input maxLength={60} value={d.spoken_name} placeholder={d.name} onChange={(e) => upd({ spoken_name: e.target.value })} /></label>
        <label className="field"><span>Pronunciation (optional)</span><input maxLength={80} value={d.pronunciation} placeholder="Spelled the way it sounds" onChange={(e) => upd({ pronunciation: e.target.value })} />
          <small className="muted">Only for Atlas's voice. Logs show the real name.</small></label>
        <label className="field"><span>Preferred language</span><select value={d.language} onChange={(e) => upd({ language: e.target.value as Member["language"] })}><option value="en">English</option><option value="pl">Polish (future)</option></select></label>
        {d.role !== "pet" && <label className="field"><span>Signs in as</span><select value={d.user_id ?? ""} onChange={(e) => upd({ user_id: e.target.value || null })}>
          <option value="">Same name, or nobody</option>{users.map((u) => <option key={u.id} value={u.id}>{u.display_name}</option>)}</select>
          <small className="muted">So Atlas knows who is talking to him in the app.</small></label>}
      </div>
      <label className="check"><input type="checkbox" role="switch" checked={d.address_by_name} onChange={(e) => upd({ address_by_name: e.target.checked })} /> Atlas may address {d.name || "this person"} by name</label>
      <div className="row">
        <button className="primary" disabled={!d.name.trim() || save.isPending}>Save</button>
        <button type="button" onClick={onClose}>Cancel</button>
        {member && <button type="button" className="danger" disabled={remove.isPending} onClick={() => window.confirm(`Delete ${member.name}'s profile?`) && remove.mutate()}>Delete</button>}
      </div>
    </form>
  );
}
