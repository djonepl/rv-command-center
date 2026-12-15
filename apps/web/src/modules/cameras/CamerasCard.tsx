import { Link } from "react-router-dom";
import type { CardProps } from "../control_center/cards";
import { armedLabel, connectivityLabel, useCameras } from "./data";

/** Dashboard summary: cameras, low batteries, Sync Module connectivity and armed state. */
export function CamerasCard(_: CardProps) {
  const q = useCameras();
  const s = q.data?.summary;
  return (
    <section className={`tile cc-card cam-card ${s && (s.low_battery || s.connectivity !== "online") ? "cam-card-warn" : ""}`}>
      <header className="cc-card-head">
        <h3><Link to="/cameras">SECURITY &amp; CAMERAS</Link></h3>
        <Link to="/cameras" className="cc-more" aria-label="Open cameras">›</Link>
      </header>
      {!s ? <p className="muted cc-empty">{q.isError ? "Cameras unavailable." : "Loading…"}</p> : (
        <div className="cc-stats">
          <div><span className="muted small">Cameras</span><strong>{s.cameras}{s.unavailable ? <span className="small notice"> ({s.unavailable} unavailable)</span> : null}</strong></div>
          <div><span className="muted small">Low battery</span><strong className={s.low_battery ? "notice" : ""}>{s.low_battery}</strong></div>
          <div><span className="muted small">Sync Module</span><strong className={s.connectivity === "online" ? "good" : "notice"}>{connectivityLabel(s)}</strong></div>
          <div><span className="muted small">Security</span><strong>{armedLabel(s.armed)}</strong></div>
        </div>
      )}
    </section>
  );
}
