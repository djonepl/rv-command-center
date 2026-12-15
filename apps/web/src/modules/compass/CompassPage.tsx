import { useState } from "react";
import { errorMessage } from "../../core/api";
import { useMe } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { PageHeader, SettingsButton } from "../../core/PageHeader";
import { useNow } from "../tbb_power/cards";
import { since } from "../tbb_power/data";
import { HealthPanel } from "./Health";
import { MotionList } from "./Motion";
import { useCompass, useDiagnostics } from "./data";
import type { DiagEntity } from "./types";

function show(v: unknown): string {
  if (v === null || v === undefined) return "—";
  return typeof v === "object" ? JSON.stringify(v) : String(v);
}

/** Slides, awnings, leveling, the gateway, and (for admins) every Compass entity raw. */
export function CompassPage() {
  const q = useCompass();
  const me = useMe().data;
  const admin = Boolean(me && atLeast(me.role, "admin"));
  const now = useNow(10_000);
  if (!q.data) return <section><PageHeader title="Compass" /><p className="muted">{q.isError ? errorMessage(q.error) : "Loading…"}</p></section>;
  return (
    <section className="cp-page">
      <PageHeader title="Compass">
        {admin && <SettingsButton to="/settings/modules#compass" />}
      </PageHeader>
      <h2 className="pt-h2">Slides, awnings and leveling</h2>
      <div className="tile"><MotionList devices={q.data.devices} now={now} lockout={q.data.health.in_motion_lockout} /></div>
      <h2 id="health" className="pt-h2">Connection</h2>
      <div className="tile"><HealthPanel data={q.data} open /></div>
      {admin && <AdvancedDiagnostics now={now} />}
    </section>
  );
}

function AdvancedDiagnostics({ now }: { now: number }) {
  const [open, setOpen] = useState(false);
  const [filter, setFilter] = useState<"all" | "configured" | "discovered" | "codes">("all");
  const d = useDiagnostics(open).data;
  const rows = (d?.entities ?? []).filter((e) => filter === "all" || (filter === "codes" ? e.raw_diagnostics : e.status === filter));
  return (
    <>
      <h2 className="pt-h2">Advanced diagnostics</h2>
      <details className="tile cp-diag" open={open} onToggle={(e) => setOpen((e.target as HTMLDetailsElement).open)}>
        <summary>Raw Home Assistant data for every Compass entity</summary>
        {!d ? <p className="muted">Loading…</p> : (
          <>
            <p className="small notice">
              Values exactly as Home Assistant reports them. The relay codes (dtc_code, dtc_name, dtc_fault) are not verified: they may
              be a measurement rather than a fault, and are not amps or watts. Nothing here clears faults, pairs, resets the controller
              or clears the motion lockout.
            </p>
            <div className="seg">
              {(["all", "configured", "discovered", "codes"] as const).map((f) => (
                <button key={f} type="button" className={filter === f ? "primary" : ""} onClick={() => setFilter(f)}>
                  {f === "codes" ? "Relay codes" : f[0].toUpperCase() + f.slice(1)}
                </button>
              ))}
            </div>
            {d.prefix && <p className="small muted">Discovered = an entity whose id contains "{d.prefix}" that is not set up in RV Central. It is not assumed to exist on this RV.</p>}
            <div className="cp-diag-list">
              {rows.map((e) => <DiagRow key={e.entity_id} e={e} now={now} />)}
              {rows.length === 0 && <p className="muted small">Nothing to show.</p>}
            </div>
          </>
        )}
      </details>
    </>
  );
}

function DiagRow({ e, now }: { e: DiagEntity; now: number }) {
  const attrs = Object.entries(e.attributes);
  return (
    <details className="cp-diag-row">
      <summary>
        <code>{e.entity_id}</code>
        <span className="grow">{e.name ?? ""}</span>
        {e.status === "discovered" && <span className="badge">Discovered</span>}
        {e.raw_diagnostics && <span className="badge" title="Unverified">Relay code (unverified)</span>}
        <strong>{e.found ? show(e.state) : "Not found"}{e.unit ? ` ${e.unit}` : ""}</strong>
      </summary>
      <div className="cc-stats small">
        <div><span className="muted">Role</span><strong>{e.gateway_role ? `gateway: ${e.gateway_role}` : e.kind ?? "—"}</strong></div>
        <div><span className="muted">Changed</span><strong>{e.last_changed ? since(e.last_changed, now) : "—"}</strong></div>
        <div><span className="muted">Reported</span><strong>{e.last_reported ? since(e.last_reported, now) : e.last_updated ? since(e.last_updated, now) : "—"}</strong></div>
      </div>
      {attrs.length > 0 && (
        <table className="pt-table small">
          <tbody>{attrs.map(([k, v]) => <tr key={k}><th>{k}</th><td><code>{show(v)}</code></td></tr>)}</tbody>
        </table>
      )}
    </details>
  );
}
