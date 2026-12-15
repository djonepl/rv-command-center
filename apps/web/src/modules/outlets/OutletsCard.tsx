import { useState } from "react";
import { Link } from "react-router-dom";
import type { CardProps } from "../control_center/cards";
import { useOutlets } from "./data";
import { OutletControl } from "./OutletControl";

/** Dashboard widget: the outlets marked for the dashboard, their state and a quick switch. */
export function OutletsCard(_: CardProps) {
  const q = useOutlets();
  const [msg, setMsg] = useState<string | null>(null);
  const outlets = (q.data?.devices ?? []).flatMap((d) => d.outlets.filter((o) => o.dashboard));
  const s = q.data?.summary;
  return (
    <section className={`tile cc-card ol-card ${s?.unavailable ? "ol-card-warn" : ""}`}>
      <header className="cc-card-head">
        <h3><Link to="/outlets">SMART OUTLETS</Link></h3>
        {s && <span className="muted small">{s.on} on{s.unavailable ? ` · ${s.unavailable} unavailable` : ""}</span>}
        <Link to="/outlets" className="cc-more" aria-label="Open outlets">›</Link>
      </header>
      {!q.data ? <p className="muted cc-empty">{q.isError ? "Outlets unavailable." : "Loading…"}</p>
        : outlets.length === 0 ? <p className="muted cc-empty">No outlets on the dashboard.</p> : (
          <div className="ol-list">
            {outlets.map((o) => <OutletControl key={o.key} o={o} compact onError={setMsg} />)}
          </div>
        )}
      {msg && <p className="small notice" role="alert">{msg}</p>}
    </section>
  );
}
