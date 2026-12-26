import { useState } from "react";
import { Link } from "react-router-dom";
import { useModules } from "../../core/hooks";
import { ago } from "../control_center/format";
import { KIND_LABEL, useAnnouncementsLiveSync, useRepeatAnnouncement, useSpokenLog } from "./data";
import type { SpokenItem } from "./types";

const when = (iso: string) => new Date(iso).toLocaleString([], { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });

export function useAnnouncementsOn(): boolean {
  return useModules().data?.find((m) => m.id === "announcements")?.enabled ?? false;
}

/** Where a spoken line came from: the alert (and whether it has cleared since), or who asked for it. */
function source(d: SpokenItem): string {
  if (d.kind === "manual") return d.original_message ? `Atlas's words for “${d.original_message}”` : "Typed by a person";
  if (d.kind === "test") return "Test";
  const name = d.alert_title ?? d.alert_key ?? "";
  const base = d.kind === "recovery" ? `Cleared: ${name}` : d.kind === "repeat" ? `Reminder: ${name}` : name;
  return d.alert_cleared_at && d.kind !== "recovery" ? `${base} (cleared ${ago(d.alert_cleared_at)})` : base;
}

/** The speaker log: everything that came out of the speakers, kept after the alerts clear. */
export function SpokenLog({ limit = 100 }: { limit?: number }) {
  useAnnouncementsLiveSync();
  const q = useSpokenLog(limit);
  const [msg, setMsg] = useState<string | null>(null);
  const again = useRepeatAnnouncement(setMsg);
  const d = q.data;
  return (
    <div className="tile list spoken-log">
      {msg && <p className="notice small" role="status">{msg}</p>}
      {!d ? <p className="muted">{q.isError ? "Speaker log unavailable." : "Loading…"}</p>
        : d.items.length === 0 ? <p className="muted">Nothing has been spoken yet.</p> : d.items.map((it) => (
          <div key={it.id} className={`al-row sev-${it.severity}`}>
            <span className="al-sev" aria-hidden="true">🔊</span>
            <div className="grow">
              <div><strong>“{it.message}”</strong></div>
              <div className="muted small">
                {when(it.played_at)} ({ago(it.played_at)}) · {it.destination_name} · <span className={`badge lvl-${it.severity}`}>{KIND_LABEL[it.kind] ?? it.kind}</span> {source(it)}
              </div>
            </div>
            {d.can_repeat && <button type="button" disabled={again.isPending} onClick={() => again.mutate(it.id)}>Say again</button>}
          </div>
        ))}
      {d && <p className="muted small">Everything the speakers played in the last {d.keep_days} days (change under Modules › Announcements).</p>}
    </div>
  );
}

/** One line under the dashboard's Alerts card: the last thing the speakers said, with Say again. */
export function LastSpoken() {
  const on = useAnnouncementsOn();
  const q = useSpokenLog(1, on);
  const [msg, setMsg] = useState<string | null>(null);
  const again = useRepeatAnnouncement(setMsg);
  const it = q.data?.items[0];
  if (!on || !it) return null;
  return (
    <div className="last-spoken small">
      <Link className="grow" to="/control-center/alerts?tab=spoken"><span aria-hidden="true">🔊 </span><span className="muted">Last said {ago(it.played_at)}:</span> “{it.message}”</Link>
      {q.data?.can_repeat && <button type="button" disabled={again.isPending} onClick={() => again.mutate(it.id)}>Say again</button>}
      {msg && <span className="muted" role="status">{msg}</span>}
    </div>
  );
}
