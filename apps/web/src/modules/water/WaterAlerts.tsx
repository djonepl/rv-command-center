import { useQueryClient } from "@tanstack/react-query";
import { errorMessage, post } from "../../core/api";
import { useMe } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { useAlerts } from "../control_center/data";
import { useFillAction, when } from "./data";
import type { WaterNow } from "./types";

const PAUSES = [[60, "1 hour"], [240, "4 hours"], [1440, "1 day"]] as const;

/** Water alerts that are up, and a pause for the ones about water use. */
export function WaterAlerts({ w }: { w: WaterNow }) {
  const me = useMe().data;
  const qc = useQueryClient();
  const act = useFillAction();
  const list = useAlerts().data?.filter((a) => a.module === "water") ?? [];
  const can = !!me && atLeast(me.role, "member");
  const until = w.alerts_paused_until;
  if (!can && !until && list.length === 0) return null;
  const pause = (minutes: number) => act.mutate({ path: "alerts/pause", body: { minutes } }, { onSuccess: () => qc.invalidateQueries({ queryKey: ["cc", "alerts"] }) });
  const seen = async (id: string) => { await post(`/api/alerts/${id}/ack`).catch(() => undefined); qc.invalidateQueries({ queryKey: ["cc", "alerts"] }); };
  return (
    <div className={`tile w-alerts ${list.some((a) => !a.acknowledged_at) ? "on" : ""}`}>
      {list.length > 0 && (
        <ul>{list.map((a) => (
          <li key={a.id}>
            <p className="grow"><strong className={a.severity === "critical" ? "error" : "notice"}>{a.title}</strong> <span className="muted small">{a.detail}</span></p>
            {a.acknowledged_at ? <span className="muted small">Seen</span> : can && <button type="button" onClick={() => seen(a.id)}>Seen</button>}
          </li>
        ))}</ul>
      )}
      <div className="w-alert-pause">
        <span className="muted small grow">{until ? `Alerts about water use are paused until ${when(until, w.timezone)}.` : list.length ? "Expecting a lot of water?" : "No water alerts. Expecting a lot of water?"}</span>
        {can && (until ? <button type="button" disabled={act.isPending} onClick={() => pause(0)}>Turn alerts on again</button> : (
          <><span className="muted small">Pause alerts for</span><div className="seg">{PAUSES.map(([m, label]) => <button key={m} type="button" disabled={act.isPending} onClick={() => pause(m)}>{label}</button>)}</div></>
        ))}
      </div>
      {act.isError && <p className="error small">{errorMessage(act.error)}</p>}
    </div>
  );
}
