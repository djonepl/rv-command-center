import { useState } from "react";
import { Link } from "react-router-dom";
import { useModules } from "../../core/hooks";
import { DeviceDetail, LeakTile } from "./DeviceViews";
import { useSmart } from "./data";

/** Leak sensors on the water page (Holding tanks), when the Smart devices module has any. */
export function LeakSection() {
  const on = !!useModules().data?.find((m) => m.id === "smart_devices")?.enabled;
  const q = useSmart(on);
  const [open, setOpen] = useState<string | null>(null);
  const leaks = (q.data?.devices ?? []).filter((d) => d.leak && d.enabled);
  if (!on || leaks.length === 0) return null;
  const wet = leaks.filter((d) => d.leak!.active).length;
  const d = open ? leaks.find((x) => x.key === open) : undefined;
  return (
    <>
      <div className="row sd-h2" id="leaks">
        <h2 className="pt-h2 grow">Leak sensors</h2>
        <span className={wet ? "sd-bad" : "muted"}>{wet ? `${wet} wet` : `${leaks.filter((x) => x.leak!.state === "dry").length} of ${leaks.length} dry`}</span>
        <Link to="/sensors#leaks" className="small">All sensors ›</Link>
      </div>
      <div className="sd-grid">{leaks.map((x) => <LeakTile key={x.key} d={x} onOpen={() => setOpen(x.key)} />)}</div>
      {d && <DeviceDetail d={d} onClose={() => setOpen(null)} />}
    </>
  );
}
