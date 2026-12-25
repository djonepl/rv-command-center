import { useState } from "react";
import { useMe } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { PageHeader, SettingsButton } from "../../core/PageHeader";
import { useEmails, useReportsStatus, useSendEmail, useShown, useStayOptions, type EmailItem, type Shown } from "./data";

const when = (iso: string) => new Date(iso).toLocaleString([], { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
const LABEL = { sent: "Sent", queued: "Waiting", failed: "Failed" } as const;
const CLASS = { sent: "good", queued: "notice", failed: "error" } as const;

/** Email reports: when the next ones go out, a preview of each, and what was sent. */
export function EmailReportsPage() {
  const admin = atLeast(useMe().data!.role, "admin");
  const status = useReportsStatus();
  const emails = useEmails();
  const stays = useStayOptions(status.data?.stay.available ?? false);
  const [stayId, setStayId] = useState("");
  const [shown, setShown] = useState<Shown | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const send = useSendEmail(setMsg);
  const view = useShown(shown);
  const s = status.data;
  const stay = stayId || stays.data?.[0]?.id || "";
  const ready = s?.missing.length === 0;

  return (
    <section className="er-page">
      <PageHeader title="Email reports">{admin && <SettingsButton to="/settings/modules#email_reports" />}</PageHeader>
      {!s ? <p className="muted">{status.isError ? "Email reports unavailable." : "Loading…"}</p> : (
        <>
          {!ready && <p className="notice small">Nothing is sent yet. {admin ? "Enter" : "An admin still has to enter"} {s.missing.join(" and ")} under Settings. You can already preview the reports.</p>}
          {msg && <p className="notice small" role="status">{msg}</p>}
          <div className="grid">
            <div className="tile">
              <h3>WEEKLY REPORT</h3>
              <p>{!s.weekly.enabled ? "Turned off." : ready ? <>Next one {when(s.weekly.next_at)}</> : "Not set up yet."}</p>
              <p className="muted small">The last seven full days: where you were, internet, solar, propane, tanks, temperatures, alerts and what's next.</p>
              <div className="row">
                <button type="button" onClick={() => setShown({ kind: "weekly" })}>Preview</button>
                {admin && <button type="button" disabled={!ready || send.isPending} onClick={() => send.mutate({ kind: "weekly" })}>Send now</button>}
              </div>
            </div>
            <div className="tile">
              <h3>STAY REPORT</h3>
              {!s.stay.available ? <p className="muted">Needs the Reservations module.</p> : (
                <>
                  <p>{!s.stay.enabled ? "Turned off." : !ready ? "Not set up yet." : s.stay.next ? <>Next one {when(s.stay.next.at)} for {s.stay.next.name}</> : "No stay planned."}</p>
                  <p className="muted small">Sent at check-out time on the day you leave.</p>
                  {stay ? (
                    <div className="row">
                      <select className="er-stay" aria-label="Stay" value={stay} onChange={(e) => setStayId(e.target.value)}>
                        {stays.data!.map((x) => <option key={x.id} value={x.id}>{x.name} ({x.arrival_date})</option>)}
                      </select>
                      <button type="button" onClick={() => setShown({ kind: "stay", stayId: stay })}>Preview</button>
                      {admin && <button type="button" disabled={!ready || send.isPending} onClick={() => send.mutate({ kind: "stay", stay_id: stay })}>Send now</button>}
                    </div>
                  ) : <p className="muted small">There is no current or past stay to preview.</p>}
                </>
              )}
            </div>
          </div>

          {shown && (
            <div className="tile">
              <div className="row">
                <strong className="grow">{view.data?.subject ?? (view.isError ? "This report can't be shown." : "Loading…")}</strong>
                <button type="button" onClick={() => setShown(null)}>Close</button>
              </div>
              {/* sandbox: the report is only shown; nothing in it can run or reach this app */}
              {view.data && <iframe className="er-view" title={view.data.subject} sandbox="" srcDoc={view.data.html} />}
            </div>
          )}

          <div className="tile">
            <h3>EMAILS</h3>
            {!emails.data ? <p className="muted small">Loading…</p> : emails.data.items.length === 0 ? <p className="muted small">Nothing sent yet.</p>
              : emails.data.items.map((m) => (
                <EmailRow key={m.id} m={m} busy={send.isPending} canRetry={admin && Boolean(ready)}
                  onView={() => setShown({ kind: "message", id: m.id })} onRetry={() => send.mutate({ retry: m.id })} />
              ))}
            <p className="muted small">"Sent" means Mailgun accepted the email. Its log shows whether it was delivered.</p>
          </div>
        </>
      )}
    </section>
  );
}

function EmailRow({ m, busy, canRetry, onView, onRetry }: { m: EmailItem; busy: boolean; canRetry: boolean; onView: () => void; onRetry: () => void }) {
  return (
    <div className="list-item row">
      <span className="grow">
        <strong>{m.subject}</strong><br />
        <span className="small muted"><span className={CLASS[m.status]}>{LABEL[m.status]}</span> · {when(m.sent_at ?? m.created_at)}
          {m.recipients.length > 0 && ` · ${m.recipients.join(", ")}`}</span>
        {m.status !== "sent" && m.last_error && <><br /><span className="small notice">{m.last_error}{m.status === "queued" && ` Next try ${when(m.next_attempt_at)}.`}</span></>}
      </span>
      <button type="button" onClick={onView}>View</button>
      {canRetry && m.status !== "sent" && <button type="button" disabled={busy} onClick={onRetry}>Send again</button>}
    </div>
  );
}
