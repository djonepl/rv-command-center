import { useState } from "react";
import { useMe } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { PageHeader, SettingsButton } from "../../core/PageHeader";
import {
  KIND_LABEL, STATUS_LABEL, destinationSummary, statusClass, useAnnounce, useAnnouncementHistory, useAnnouncementsLiveSync,
  useAnnouncementsStatus, useClearQueue, useTestDestination, voiceText,
} from "./data";
import { FamilyMessages } from "../atlas/FamilyMessages";
import { SpokenLog } from "./SpokenLog";

const when = (iso: string) => new Date(iso).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit", second: "2-digit" });

/** Spoken announcements: speakers, a manual message, what is waiting, and the delivery history. */
export function AnnouncementsPage() {
  useAnnouncementsLiveSync();
  const me = useMe().data!;
  const admin = atLeast(me.role, "admin");
  const q = useAnnouncementsStatus();
  const [msg, setMsg] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [only, setOnly] = useState<string[]>([]);
  const [hDest, setHDest] = useState("");
  const [hStatus, setHStatus] = useState("");
  const announce = useAnnounce((m) => { setMsg(m); setText(""); });
  const test = useTestDestination(setMsg);
  const clear = useClearQueue(setMsg);
  const history = useAnnouncementHistory(hDest, hStatus);
  const data = q.data;

  return (
    <section className="an-page">
      <PageHeader title="Announcements">
        {admin && <SettingsButton to="/settings/modules#announcements" />}
      </PageHeader>
      {!data ? <p className="muted">{q.isError ? "Announcements unavailable." : "Loading…"}</p> : (
        <>
          {data.ha !== "connected" && <p className="notice small">Home Assistant is not connected ({data.ha.replace(/_/g, " ")}). Announcements cannot play until it is.</p>}
          {msg && <p className="notice small" role="status">{msg}</p>}

          <div className="tile">
            <h3>SPEAKERS</h3>
            {data.destinations.length === 0 && <p className="muted small">No speakers set up. {admin ? "Add one under Modules › Announcements." : "Ask an admin to add one."}</p>}
            {data.destinations.map((d) => (
              <div key={d.key} className={`row an-dest ${d.enabled ? "" : "muted"}`}>
                <span className="grow">
                  <strong>{d.name}</strong> {!d.enabled && <span className="badge">Off</span>} {d.busy && <span className="badge">Speaking</span>}
                  <br /><span className="small muted">{d.media_player_name ?? d.media_player}{d.media_player_state ? ` (${d.media_player_state})` : ""}{d.voice === "atlas" ? " · Atlas voice" : ""} · {destinationSummary(d)}
                    {d.announce_recovery ? " · says when alerts clear" : ""}{d.repeat ? ` · repeats critical every ${d.repeat.minutes} min, up to ${d.repeat.max}×` : ""}</span>
                  {d.problem && <><br /><span className="small notice">{d.problem}</span></>}
                </span>
                {data.can_test && <button type="button" disabled={test.isPending} onClick={() => test.mutate({ key: d.key })}>Test</button>}
              </div>
            ))}
            <p className="muted small">{data.accepted_note}</p>
          </div>

          {data.can_announce && (
            <form className="tile" onSubmit={(e) => { e.preventDefault(); if (text.trim()) announce.mutate({ message: text.trim(), destinations: only }); }}>
              <h3>SAY SOMETHING</h3>
              <div className="row">
                <input className="grow" aria-label="Announcement" placeholder="Dinner is ready" maxLength={300} value={text} onChange={(e) => setText(e.target.value)} />
                <button className="primary" disabled={!text.trim() || announce.isPending}>Announce</button>
              </div>
              <div className="row small">
                {data.destinations.filter((d) => d.enabled).map((d) => (
                  <label key={d.key} className="check"><input type="checkbox" checked={only.includes(d.key)}
                    onChange={(e) => setOnly(e.target.checked ? [...only, d.key] : only.filter((k) => k !== d.key))} /> {d.name}</label>
                ))}
                <span className="muted">{only.length ? "" : "Every speaker that is on."} Manual announcements ignore quiet hours.</span>
              </div>
              <FamilyMessages destinations={only} onMessage={setMsg} />
            </form>
          )}

          {data.queue.length > 0 && (
            <div className="tile">
              <h3>WAITING</h3>
              {data.queue.map((d) => (
                <div key={d.id} className="row small">
                  <span className="grow"><strong>{d.destination_name}</strong> · {KIND_LABEL[d.kind] ?? d.kind} · {d.message}</span>
                  <span className={statusClass(d.status)}>{d.generating ? "Making the voice" : STATUS_LABEL[d.status]}</span>
                </div>
              ))}
              <button type="button" disabled={clear.isPending} onClick={() => clear.mutate()}>Clear waiting announcements</button>
            </div>
          )}

          <h3 className="module-group-title">SPOKEN ON THE SPEAKERS</h3>
          <SpokenLog limit={50} />

          <div className="tile">
            <h3>EVERY DELIVERY (ALSO SKIPPED, CANCELLED AND FAILED)</h3>
            <div className="row small">
              <select aria-label="Speaker" value={hDest} onChange={(e) => setHDest(e.target.value)}>
                <option value="">All speakers</option>
                {data.destinations.map((d) => <option key={d.key} value={d.key}>{d.name}</option>)}
              </select>
              <select aria-label="Result" value={hStatus} onChange={(e) => setHStatus(e.target.value)}>
                <option value="">Any result</option>
                {Object.entries(STATUS_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
              </select>
            </div>
            {!history.data ? <p className="muted small">Loading…</p> : history.data.items.length === 0 ? <p className="muted small">Nothing announced yet.</p> : (
              <div className="ha-table-wrap">
                <table className="pt-table small">
                  <thead><tr><th>When</th><th>Speaker</th><th>What</th><th>Voice</th><th>Result</th></tr></thead>
                  <tbody>
                    {history.data.items.map((d) => (
                      <tr key={d.id}>
                        <td>{when(d.created_at)}</td>
                        <td>{d.destination_name}</td>
                        <td><span className={`badge lvl-${d.severity}`}>{KIND_LABEL[d.kind] ?? d.kind}</span> {d.message}{d.original_message && <><br /><span className="muted">Originally: {d.original_message}</span></>}</td>
                        <td>{d.voice_used ? <span className={d.voice_fallback ? "notice" : undefined}>{voiceText(d) || "Piper"}</span> : <span className="muted">–</span>}</td>
                        <td><span className={statusClass(d.status)}>{STATUS_LABEL[d.status]}</span>{d.detail && d.status !== "accepted" ? <><br /><span className="muted">{d.detail}</span></> : null}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            <p className="muted small">"Accepted" means Home Assistant took the playback request. It cannot confirm the message was heard.</p>
          </div>
        </>
      )}
    </section>
  );
}
