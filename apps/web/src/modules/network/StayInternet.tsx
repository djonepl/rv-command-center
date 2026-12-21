import { useState } from "react";
import { PROVIDER_COLOR } from "./UsageCharts";
import { bytes, type StayUsage } from "./tracking";

/** Compact internet use on a stay card (current and past stays), with details on demand. */
export function StayInternet({ u }: { u: StayUsage | undefined }) {
  const [open, setOpen] = useState(false);
  if (!u || !u.started || !u.combined) return null;
  const total = u.combined;
  return (
    <div className="stay-net">
      <button type="button" className="stay-net-sum" onClick={() => setOpen(!open)} aria-expanded={open}>
        <span className="muted small">Internet</span>
        <strong>{bytes(total)}</strong>
        <span className="stay-net-bar" aria-hidden="true">
          <i style={{ width: `${(100 * (u.starlink?.total ?? 0)) / total}%`, background: PROVIDER_COLOR.starlink }} />
          <i style={{ width: `${(100 * (u.cellular?.total ?? 0)) / total}%`, background: PROVIDER_COLOR.cellular }} />
        </span>
        <span className="muted small">{bytes(u.daily_avg ?? 0)}/day {open ? "▲" : "▼"}</span>
      </button>
      {open && (
        <dl className="stay-facts small">
          <dt>Starlink</dt><dd>{bytes(u.starlink?.total ?? 0)} <span className="muted">↓ {bytes(u.starlink?.down ?? 0)} · ↑ {bytes(u.starlink?.up ?? 0)}</span></dd>
          <dt>Cellular</dt><dd>{bytes(u.cellular?.total ?? 0)} <span className="muted">↓ {bytes(u.cellular?.down ?? 0)} · ↑ {bytes(u.cellular?.up ?? 0)}</span></dd>
          <dt>Combined</dt><dd>{bytes(total)} over {(u.days ?? 0).toFixed(1)} days · {bytes(u.daily_avg ?? 0)} a day</dd>
          {u.top_devices && u.top_devices.length > 0 && (
            <><dt>Top devices</dt><dd>{u.top_devices.map((d) => `${d.name} ${bytes(d.total_bytes)}`).join(" · ")} <span className="muted">(estimated)</span></dd></>
          )}
        </dl>
      )}
    </div>
  );
}
