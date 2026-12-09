import { useSystemInfo } from "../../core/hooks";

export function ControlCenterHome() {
  const info = useSystemInfo();
  return (
    <section>
      <div className="row">
        <h1>Control Center</h1>
        {info.data?.demo_mode && <span className="badge demo">Demo mode</span>}
      </div>
      <div className="tile">
        <h3>COMING IN PHASE 3</h3>
        <p>
          Location, weather, stays, internet, power and sensor cards, each showing whether its data is live, stale,
          simulated or unavailable.
        </p>
      </div>
    </section>
  );
}
