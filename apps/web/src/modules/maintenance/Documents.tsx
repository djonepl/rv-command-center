import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api, errorMessage } from "../../core/api";
import { PICTURES_AND_PDF, upload } from "../../core/upload";
import { ConfirmButton, FileButton } from "../rv_info/parts";
import type { MaintDocument } from "./types";

/** Invoices, manuals and pictures of a service entry, or of the vehicle itself (no serviceId). */
export function Documents({ vehicleId, serviceId = null, docs, canEdit }: { vehicleId: string; serviceId?: string | null; docs: MaintDocument[]; canEdit: boolean }) {
  const qc = useQueryClient();
  const [busy, setBusy] = useState(false), [error, setError] = useState<string | null>(null);
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
      qc.invalidateQueries({ queryKey: ["maintenance"] });
    }
  };
  const mine = docs.filter((d) => d.service_id === serviceId);
  if (mine.length === 0 && !canEdit) return null;
  return (
    <div className="maint-docs">
      {mine.map((d) => (
        <span key={d.id}>
          <a href={`/api/maintenance/documents/${d.id}`} target="_blank" rel="noreferrer">{d.name}</a>
          {canEdit && <ConfirmButton label="Remove" sure="Delete it" disabled={busy} onConfirm={() => run(() => api(`/api/maintenance/documents/${d.id}`, { method: "DELETE" }))} />}
        </span>
      ))}
      {canEdit && (
        <FileButton accept={PICTURES_AND_PDF} label={busy ? "Working…" : "Add document"} disabled={busy}
          onPick={(f) => run(() => upload(`/api/maintenance/vehicles/${vehicleId}/documents?name=${encodeURIComponent(f.name)}${serviceId ? `&service_id=${serviceId}` : ""}`, f, "POST"))} />
      )}
      {error && <span className="error small" role="alert">{error}</span>}
    </div>
  );
}
