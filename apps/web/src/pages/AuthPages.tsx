import { useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, post } from "../core/api";

function Field(props: { label: string; type?: string; value: string; onChange: (v: string) => void; autoComplete?: string }) {
  return (
    <label className="field">
      <span>{props.label}</span>
      <input type={props.type ?? "text"} value={props.value} autoComplete={props.autoComplete} onChange={(e) => props.onChange(e.target.value)} required />
    </label>
  );
}

export function AuthGate() {
  const status = useQuery({ queryKey: ["setup-status"], queryFn: () => api<{ needs_setup: boolean }>("/api/auth/setup-status") });
  if (status.isLoading) return <div className="center muted">Connecting to the RV server…</div>;
  if (status.isError) return <div className="center notice">The RV server is unreachable. Check that you are on the RV network.</div>;
  return status.data?.needs_setup ? <SetupPage /> : <LoginPage />;
}

function LoginPage() {
  const qc = useQueryClient();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await post("/api/auth/login", { username, password });
      await qc.invalidateQueries();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="auth tile" onSubmit={submit}>
      <small className="muted">LOCAL RV PLATFORM</small>
      <h1>RV Command Center</h1>
      <Field label="Username" value={username} onChange={setUsername} autoComplete="username" />
      <Field label="Password" type="password" value={password} onChange={setPassword} autoComplete="current-password" />
      {error && <p className="error">{error}</p>}
      <button className="primary" disabled={busy}>Sign in</button>
    </form>
  );
}

function SetupPage() {
  const qc = useQueryClient();
  const [form, setForm] = useState({ username: "", display_name: "", password: "", confirm: "" });
  const [error, setError] = useState<string | null>(null);
  const set = (k: keyof typeof form) => (v: string) => setForm({ ...form, [k]: v });

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (form.password !== form.confirm) return setError("Passwords do not match.");
    try {
      await post("/api/auth/setup", { username: form.username, display_name: form.display_name, password: form.password });
      await qc.invalidateQueries();
    } catch (err) {
      setError(errorMessage(err));
    }
  };

  return (
    <form className="auth tile" onSubmit={submit}>
      <small className="muted">FIRST-TIME SETUP</small>
      <h1>Create the admin account</h1>
      <p className="muted">This account manages family members, modules and settings. You can add everyone else afterwards.</p>
      <Field label="Your name" value={form.display_name} onChange={set("display_name")} />
      <Field label="Username" value={form.username} onChange={set("username")} autoComplete="username" />
      <Field label="Password (8+ characters)" type="password" value={form.password} onChange={set("password")} autoComplete="new-password" />
      <Field label="Confirm password" type="password" value={form.confirm} onChange={set("confirm")} autoComplete="new-password" />
      {error && <p className="error">{error}</p>}
      <button className="primary">Create admin and sign in</button>
    </form>
  );
}
