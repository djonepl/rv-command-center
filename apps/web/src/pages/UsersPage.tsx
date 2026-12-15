import { useState, type FormEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { errorMessage, patch, post } from "../core/api";
import { useUsers } from "../core/hooks";
import type { Role, User } from "../core/types";
import { PageHeader } from "../core/PageHeader";

const ROLES: { value: Role; label: string; help: string }[] = [
  { value: "admin", label: "Admin", help: "Everything, including modules and users" },
  { value: "adult", label: "Adult", help: "Can confirm safety-critical tasks" },
  { value: "member", label: "Member", help: "Can complete assigned tasks" },
  { value: "viewer", label: "Viewer", help: "Read only" },
];

export function UsersPage() {
  const users = useUsers();
  const [editing, setEditing] = useState<User | "new" | null>(null);
  return (
    <section>
      <PageHeader title="Family and users">
        <button className="primary" onClick={() => setEditing("new")}>Add person</button>
      </PageHeader>
      <p className="muted">Everyone who uses the RV system gets their own sign-in, so checklist progress shows who did what.</p>
      {editing && <UserForm user={editing === "new" ? null : editing} onDone={() => setEditing(null)} />}
      <div className="tile list">
        {users.data?.map((u) => (
          <div key={u.id} className="list-item row">
            <span className="avatar" style={{ background: u.color ?? undefined }}>{u.display_name.slice(0, 1).toUpperCase()}</span>
            <div className="grow">
              <strong>{u.display_name}</strong> <span className="muted small">@{u.username}</span>
              <div className="small muted">{ROLES.find((r) => r.value === u.role)?.label}{!u.is_active && " · deactivated"}</div>
            </div>
            <button onClick={() => setEditing(u)}>Edit</button>
          </div>
        ))}
      </div>
    </section>
  );
}

function UserForm({ user, onDone }: { user: User | null; onDone: () => void }) {
  const qc = useQueryClient();
  const [form, setForm] = useState({
    username: user?.username ?? "",
    display_name: user?.display_name ?? "",
    role: user?.role ?? ("member" as Role),
    color: user?.color ?? "#4f8fd6",
    is_active: user?.is_active ?? true,
    password: "",
  });
  const [error, setError] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: () =>
      user
        ? patch(`/api/users/${user.id}`, {
            version: user.version,
            display_name: form.display_name,
            role: form.role,
            color: form.color,
            is_active: form.is_active,
            ...(form.password ? { password: form.password } : {}),
          })
        : post("/api/users", { username: form.username, display_name: form.display_name, role: form.role, color: form.color, password: form.password }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["users"] });
      onDone();
    },
    onError: (err) => {
      setError(errorMessage(err));
      qc.invalidateQueries({ queryKey: ["users"] });
    },
  });
  const submit = (e: FormEvent) => {
    e.preventDefault();
    save.mutate();
  };
  return (
    <form className="tile settings" onSubmit={submit}>
      <h3>{user ? `EDIT ${user.display_name.toUpperCase()}` : "ADD PERSON"}</h3>
      <label className="field"><span>Name</span><input value={form.display_name} onChange={(e) => setForm({ ...form, display_name: e.target.value })} required /></label>
      {!user && <label className="field"><span>Username</span><input value={form.username} onChange={(e) => setForm({ ...form, username: e.target.value })} required /></label>}
      <label className="field">
        <span>Role</span>
        <select value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value as Role })}>
          {ROLES.map((r) => <option key={r.value} value={r.value}>{r.label}: {r.help}</option>)}
        </select>
      </label>
      <label className="field"><span>Colour</span><input type="color" value={form.color} onChange={(e) => setForm({ ...form, color: e.target.value })} /></label>
      <label className="field">
        <span>{user ? "New password (leave empty to keep)" : "Password (8+ characters)"}</span>
        <input type="password" autoComplete="new-password" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} required={!user} minLength={8} />
      </label>
      {user && (
        <label className="check"><input type="checkbox" checked={form.is_active} onChange={(e) => setForm({ ...form, is_active: e.target.checked })} /><span>Active (can sign in)</span></label>
      )}
      {error && <p className="error">{error}</p>}
      <div className="row">
        <button type="button" onClick={onDone}>Cancel</button>
        <button className="primary" disabled={save.isPending}>Save</button>
      </div>
    </form>
  );
}
