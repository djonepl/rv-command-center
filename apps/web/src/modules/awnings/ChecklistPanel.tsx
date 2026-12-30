import { errorMessage } from "../../core/api";
import { useControlCenterLiveSync } from "../control_center/data";
import { useAwningsOn } from "./AwningsCard";
import { useAdult } from "./Views";
import { useAwnings, useConfirm, useReadiness, when } from "./data";
import type { Readiness } from "./types";

function Item({ i, tz }: { i: Readiness["items"][number]; tz: string }) {
  const act = useConfirm(i.key), adult = useAdult();
  return (
    <li className={i.ok ? "ok" : "open"}>
      <span aria-hidden="true">{i.ok ? "✓" : "!"}</span>
      <span className="grow"><strong>{i.name}: {i.text}</strong>
        <span className="small muted">{i.ok ? `${i.confirmed_by ? `${i.confirmed_by}, ` : ""}${when(i.confirmed_at, tz)}` : i.why}</span>
        {act.isError && <span className="small error" role="alert">{errorMessage(act.error)}</span>}</span>
      {!i.ok && adult && <button type="button" disabled={act.isPending || i.status === "moving"} onClick={() => act.mutate({ kind: "retracted" })}>I looked: fully retracted</button>}
    </li>
  );
}

/** Both awnings for travel readiness. Only a person who looked can clear them: an estimate never does. */
export function AwningsChecklistPanel() {
  useControlCenterLiveSync();
  const on = useAwningsOn(), r = useReadiness(on).data, tz = useAwnings(on).data?.timezone ?? "America/Chicago";
  if (!on || !r || r.items.length === 0) return null;
  return (
    <section className={`tile aw-check ${r.ready ? "aw-check-ok" : ""}`}>
      <div className="row"><h3 className="grow">AWNINGS</h3><span className={`badge ${r.ready ? "aw-c-good" : "aw-c-warn"}`}>{r.ready ? "Ready to travel" : "Not confirmed"}</span></div>
      <ul>{r.items.map((i) => <Item key={i.key} i={i} tz={tz} />)}</ul>
      {!r.ready && r.required && <p className="small muted">The stage before travel stays open until somebody has looked at both awnings and confirmed them.</p>}
    </section>
  );
}
