import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, errorMessage, put } from "../../core/api";
import { parseRecipients, useSendEmail } from "./data";

type Payload = { values: { recipients: string[] } };

/** Who gets the reports, and a test email. The Mailgun account and the schedule are in the form above. */
export function RecipientsSettings() {
  const qc = useQueryClient();
  const settings = useQuery<Payload>({ queryKey: ["module-settings", "email_reports"], queryFn: () => api("/api/modules/email_reports/settings") });
  const [draft, setDraft] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const send = useSendEmail(setMsg);
  if (!settings.data) return null;
  const save = async () => {
    try {
      qc.setQueryData(["module-settings", "email_reports"],
        await put<Payload>("/api/modules/email_reports/settings", { recipients: parseRecipients(draft ?? "") }));
      qc.invalidateQueries({ queryKey: ["email-reports"] });
      setDraft(null);
      setMsg("Saved.");
    } catch (err) {
      setMsg(errorMessage(err));
    }
  };
  return (
    <div className="settings">
      <label className="field">
        <span>Send reports to (one address per line)</span>
        <textarea rows={3} value={draft ?? settings.data.values.recipients.join("\n")} placeholder="you@example.com"
          onChange={(e) => { setDraft(e.target.value); setMsg(null); }} />
      </label>
      <div className="row">
        <button type="button" className="primary" disabled={draft === null} onClick={save}>Save addresses</button>
        <button type="button" disabled={draft !== null || send.isPending} onClick={() => send.mutate({ kind: "test" })}>Send test email</button>
        <Link to="/email-reports">Preview the reports</Link>
      </div>
      {msg && <p className="small" role="status">{msg}</p>}
    </div>
  );
}
