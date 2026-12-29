import { useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { api, errorMessage, post } from "../core/api";
import { useMe, useSystemInfo } from "../core/hooks";
import { appVersion } from "../core/updates";
import { useLogout } from "../core/useLogout";
import { isWallDisplay, setWallDisplay } from "../modules/control_center/Kiosk";
import { buttonHidden, setButtonHidden, useChatConfig } from "../modules/atlas/chat/data";
import type { Theme } from "../core/theme";
import { PageHeader } from "../core/PageHeader";

export function AccountPage({ theme, setTheme }: { theme: Theme; setTheme: (t: Theme) => void }) {
  const me = useMe();
  const info = useSystemInfo();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [message, setMessage] = useState<string | null>(null);
  const [wall, setWall] = useState(isWallDisplay);
  const chat = useChatConfig().data;
  const [mic, setMic] = useState(() => !buttonHidden());
  const logout = useLogout();
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    try {
      await post("/api/auth/password", { current_password: current, new_password: next });
      setMessage("Password changed.");
      setCurrent("");
      setNext("");
    } catch (err) {
      setMessage(errorMessage(err));
    }
  };
  return (
    <section>
      <PageHeader title="Account" />
      <div className="grid">
        <div className="tile">
          <h3>SIGNED IN AS</h3>
          <div className="metric">{me.data?.display_name}</div>
          <p className="muted">@{me.data?.username} · {me.data?.role}</p>
          <label className="field">
            <span>Theme on this device</span>
            <select value={theme} onChange={(e) => setTheme(e.target.value as Theme)}>
              <option value="system">Match device</option>
              <option value="dark">Dark</option>
              <option value="light">Light</option>
            </select>
          </label>
          <label className="check">
            <input type="checkbox" checked={wall} onChange={(e) => { setWallDisplay(e.target.checked); setWall(e.target.checked); }} />
            <span>This device is the wall display (returns to the full-screen dashboard when nobody is using it)</span>
          </label>
          {chat?.allowed && chat.button && (
            <label className="check">
              <input type="checkbox" checked={mic} onChange={(e) => { setButtonHidden(!e.target.checked); setMic(e.target.checked); }} />
              <span>Show the Atlas microphone button on this device</span>
            </label>
          )}
          <p className="muted small">
            Server {info.data?.version ?? "…"} · App {appVersion}
          </p>
          <button onClick={logout}>Sign out</button>
        </div>
        <form className="tile" onSubmit={submit}>
          <h3>CHANGE PASSWORD</h3>
          <label className="field"><span>Current password</span><input type="password" value={current} onChange={(e) => setCurrent(e.target.value)} autoComplete="current-password" required /></label>
          <label className="field"><span>New password (8+ characters)</span><input type="password" value={next} onChange={(e) => setNext(e.target.value)} autoComplete="new-password" minLength={8} required /></label>
          {message && <p className="small">{message}</p>}
          <button className="primary">Change password</button>
        </form>
      </div>
    </section>
  );
}

interface AuditRow { id: number; at: string; actor_id: string | null; action: string; target: string | null; detail: Record<string, unknown> }

export function AuditPage() {
  const audit = useQuery<AuditRow[]>({ queryKey: ["audit"], queryFn: () => api("/api/audit?limit=200") });
  const users = useQuery<{ id: string; display_name: string }[]>({ queryKey: ["users"], queryFn: () => api("/api/users") });
  const who = (id: string | null) => users.data?.find((u) => u.id === id)?.display_name ?? "System";
  return (
    <section>
      <PageHeader title="Audit log" />
      <div className="tile list">
        {audit.data?.map((a) => (
          <div key={a.id} className="list-item row small">
            <span className="muted nowrap">{new Date(a.at).toLocaleString()}</span>
            <span className="grow"><strong>{a.action}</strong> {a.target && <span className="muted">{a.target}</span>}</span>
            <span>{who(a.actor_id)}</span>
          </div>
        ))}
      </div>
    </section>
  );
}
