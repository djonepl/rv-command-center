import { useState } from "react";
import { useModules } from "../../core/hooks";
import { dateShort } from "../control_center/format";
import { fmt, lasted, useStayWater } from "./data";

/** Water of a stay on its card (current and past stays), with details on demand. */
export function StayWater({ id }: { id: string }) {
  const [open, setOpen] = useState(false);
  const on = useModules().data?.find((m) => m.id === "water")?.enabled ?? false;
  const q = useStayWater(on).data;
  const u = q?.stays[id], f = fmt(q?.display);
  if (!on || !u) return null;
  return (
    <div className="stay-net">
      <button type="button" className="stay-net-sum" onClick={() => setOpen(!open)} aria-expanded={open}>
        <span className="muted small">Water</span>
        <strong>{u.partial && "at least "}{f.total(u.gallons)}</strong>
        <span className="grow" />
        <span className="muted small">{u.per_day === null ? "" : `${f.total(u.per_day)}/day `}{open ? "▲" : "▼"}</span>
      </button>
      {open && (
        <dl className="stay-facts small">
          <dt>Total</dt><dd>{f.vol(u.gallons)} <span className="muted">over {u.days.toFixed(1)} days{u.estimated ? `, ${f.vol(u.estimated)} of it estimated` : ""}</span></dd>
          <dt>Direct use</dt><dd>{f.vol(u.direct_gallons)}</dd>
          <dt>Tank fills</dt><dd>{f.vol(u.fill_gallons)} <span className="muted">{u.fills ? `in ${u.fills} fill${u.fills === 1 ? "" : "s"}` : "none"}</span></dd>
          <dt>Per day</dt><dd>{u.per_day === null ? <span className="muted">After a full day</span> : f.vol(u.per_day)}</dd>
          {u.highest_day && <><dt>Highest day</dt><dd>{f.vol(u.highest_day.gallons)} <span className="muted">on {dateShort(u.highest_day.day)}</span></dd></>}
          <dt>Sessions</dt><dd>{u.sessions}{u.longest_seconds !== null && <span className="muted"> · longest {lasted(u.longest_seconds)}</span>}</dd>
          {u.peak_gpm !== null && <><dt>Peak flow</dt><dd>{f.flow(u.peak_gpm)}</dd></>}
          {u.partial && <><dt>Note</dt><dd className="muted">The meter was added during this stay. Water before that is not included.</dd></>}
        </dl>
      )}
    </div>
  );
}
