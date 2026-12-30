import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, post, put } from "../../core/api";
import { ago } from "../control_center/format";
import { seconds, useTestDestination } from "./data";
import type { AtlasState, AtlasStatus, DestinationConfig } from "./types";

const STATE: Record<AtlasState, [string, string]> = {
  ready: ["Connected", "good"], off: ["Ready, not in use", "muted"],
  problem: ["Problem", "error"], server_off: ["Turned off on the server", "muted"],
};
const DEFAULT_MESSAGE = "Hello humans. Atlas here. All systems operational.";

/** The Atlas Voice section: turn it on, see whether it works, and try it. `speakers` are the saved ones. */
export function AtlasVoice({ speakers }: { speakers: DestinationConfig[] }) {
  const qc = useQueryClient();
  const q = useQuery<AtlasStatus>({ queryKey: ["announcements", "atlas"], queryFn: () => api("/api/announcements/atlas"), refetchInterval: 30_000 });
  const [msg, setMsg] = useState<string | null>(null);
  const [text, setText] = useState(DEFAULT_MESSAGE);
  const [picked, setPicked] = useState("");
  const done = () => qc.invalidateQueries({ queryKey: ["announcements"] });
  const save = useMutation({
    mutationFn: (patch: { atlas_enabled?: boolean; atlas_routine?: boolean; atlas_critical?: boolean }) => put("/api/modules/announcements/settings", patch),
    onSuccess: (r) => { qc.setQueryData(["module-settings", "announcements"], r); setMsg(null); },
    onError: (err) => setMsg(errorMessage(err)),
    onSettled: done,
  });
  const check = useMutation({
    mutationFn: () => post<{ ok: boolean; detail: string; status: AtlasStatus }>("/api/announcements/atlas/test"),
    onSuccess: (r) => { qc.setQueryData(["announcements", "atlas"], r.status); setMsg(`${r.ok ? "Connection OK" : "Connection failed"}: ${r.detail}`); },
    onError: (err) => setMsg(errorMessage(err)),
  });
  const test = useTestDestination(setMsg);
  const s = q.data;
  const mine = speakers.filter((d) => d.voice === "atlas");
  const target = mine.find((d) => d.key === picked) ?? mine[0];

  return (
    <>
      <h4>Atlas Voice</h4>
      <p className="muted small">Atlas is our own voice, generated on the RV's server without the internet. Choose it per speaker below.
        If Atlas can't speak a message, Piper says it instead. Critical alerts keep their plain words with either voice. With Atlas
        they can start a few seconds later, and after 5 seconds without an answer Piper takes over.</p>
      {!s ? <p className="muted small">{q.isError ? "The Atlas status is not available. Turn the Announcements module on first." : "Loading…"}</p> : (
        <fieldset className="an-atlas">
          <legend>Atlas</legend>
          <div className="row">
            <label className="check small"><input type="checkbox" role="switch" checked={s.enabled} disabled={save.isPending}
              onChange={(e) => save.mutate({ atlas_enabled: e.target.checked })} /> Use Atlas</label>
            <label className="check small"><input type="checkbox" role="switch" checked={s.routine} disabled={save.isPending || !s.enabled}
              onChange={(e) => save.mutate({ atlas_routine: e.target.checked })} /> Also for info alerts, warnings and automations</label>
            <label className="check small"><input type="checkbox" role="switch" checked={s.critical} disabled={save.isPending || !s.enabled}
              onChange={(e) => save.mutate({ atlas_critical: e.target.checked })} /> Also for critical alerts and their reminders</label>
          </div>
          {s.problem && <p className="notice small">{s.problem}{s.state === "server_off" ? " See docs/ATLAS.md for the set-up." : ""}</p>}
          <dl className="an-facts small">
            <div><dt>Connection</dt><dd className={STATE[s.state][1]}>{STATE[s.state][0]}</dd></div>
            <div><dt>Renderer</dt><dd className={s.renderer === "available" ? "good" : s.renderer === "unavailable" ? "error" : "muted"}>
              {s.renderer === "available" ? "Available" : s.renderer === "unavailable" ? "Not available" : "Not checked"}</dd></div>
            <div><dt>Speaking with</dt><dd>{s.fallback_active ? "Piper (fallback)" : mine.length ? `Atlas on ${mine.length} speaker${mine.length === 1 ? "" : "s"}` : "Piper (no speaker uses Atlas)"}</dd></div>
            <div><dt>Last voice made</dt><dd>{s.last_success_at ? ago(s.last_success_at) : "Never"}</dd></div>
            <div><dt>Time to make it</dt><dd>{s.last_ms === null ? "–" : seconds(s.last_ms)}</dd></div>
            <div><dt>From the cache</dt><dd>{s.last_cached === null ? "–" : s.last_cached ? "Yes" : "No, newly generated"}</dd></div>
            <div className="wide"><dt>Last failure</dt><dd>{s.last_failure ? `${s.last_failure}${s.last_failure_at ? ` (${ago(s.last_failure_at)})` : ""}` : "None"}</dd></div>
          </dl>
          <label className="field"><span>Test message</span>
            <input value={text} maxLength={300} onChange={(e) => setText(e.target.value)} /></label>
          <div className="row">
            <button type="button" disabled={check.isPending || !s.server_enabled} onClick={() => check.mutate()}>{check.isPending ? "Checking…" : "Test connection"}</button>
            {mine.length > 1 && <select aria-label="Speaker for the test" value={target?.key} onChange={(e) => setPicked(e.target.value)}>
              {mine.map((d) => <option key={d.key} value={d.key}>{d.name}</option>)}
            </select>}
            <button type="button" disabled={!target || !text.trim() || test.isPending} onClick={() => target && test.mutate({ key: target.key, message: text.trim() })}>
              {test.isPending ? "Speaking…" : target ? `Test voice on ${target.name}` : "Test voice"}</button>
          </div>
          {!target && <p className="muted small">To hear Atlas, choose it as the voice of a speaker below and save.</p>}
          {msg && <p className="small" role="status">{msg}</p>}
        </fieldset>
      )}
    </>
  );
}
