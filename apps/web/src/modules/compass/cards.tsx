import { useState } from "react";
import { Link } from "react-router-dom";
import type { CardProps } from "../control_center/cards";
import { useNow } from "../tbb_power/cards";
import { useIsPhone } from "../../core/phone";
import { Floorplan } from "./Floorplan";
import { FloorplanLauncher } from "./FloorplanLauncher";
import { MobileLightingCard } from "./MobileLighting";
import { HealthBadge, HealthPanel } from "./Health";
import { SceneBar } from "./Scenes";
import { UtilityTile } from "./Utilities";
import { LightTile } from "./LightControl";
import { TankRow } from "./Tanks";
import { isMotion, MotionList } from "./Motion";
import { inControls, isTank, shownState, useCompass, useGroupCommand } from "./data";

function Head({ title, to, badge }: { title: string; to: string; badge?: React.ReactNode }) {
  return (
    <header className="cc-card-head">
      <h3><Link to={to}>{title.toUpperCase()}</Link></h3>
      {badge ?? <Link to={to} className="cc-more" aria-label={`Open ${title}`}>›</Link>}
    </header>
  );
}

/** Dashboard lights. Phones get a list with one light per row; every other screen keeps the tiles. */
export function LightingCard(props: CardProps) {
  const phone = useIsPhone() && !props.kiosk;
  return phone ? <MobileLightingCard /> : <LightTilesCard {...props} />;
}

/** Lights as tiles: tap to toggle, ⋯ for brightness, and All off. */
function LightTilesCard({ kiosk }: CardProps) {
  const q = useCompass();
  const [msg, setMsg] = useState<string | null>(null);
  const group = useGroupCommand(setMsg);
  const lights = (q.data?.devices ?? []).filter((d) => inControls(d) && d.dashboard);
  const anyOn = lights.some((d) => shownState(d).on);
  return (
    <section className="tile cc-card cp-card">
      <Head title="Lighting" to="/lighting" badge={q.data && q.data.health.status !== "healthy" ? <HealthBadge data={q.data} /> : undefined} />
      {!q.data ? <p className="muted cc-empty">{q.isError ? "Lighting unavailable." : "Loading…"}</p>
        : lights.length === 0 ? <p className="muted cc-empty">No lights shown. An admin can choose them under Settings › Lighting.</p> : (
          <>
            <div className={`light-grid ${kiosk ? "light-grid-kiosk" : ""}`}>
              {lights.map((d) => <LightTile key={d.key} d={d} compact onError={setMsg} />)}
            </div>
            <SceneBar scenes={q.data.scenes} onMessage={setMsg} />
            <div className="row cp-actions">
              <button type="button" disabled={!anyOn || group.isPending || lights.every((d) => !d.can_control)}
                onClick={() => { setMsg(null); group.mutate({ action: "off" }); }}>All lights off</button>
              {msg && <span className="small notice grow">{msg}</span>}
            </div>
          </>
        )}
    </section>
  );
}

/** Dashboard tanks: five graphical tanks side by side. */
export function HoldingTanksCard({ kiosk }: CardProps) {
  const q = useCompass();
  const now = useNow(10_000);
  const tanks = (q.data?.devices ?? []).filter((d) => isTank(d) && d.dashboard);
  const worst = tanks.some((t) => t.severity === "critical") ? "critical" : tanks.some((t) => t.severity === "warning") ? "warning" : null;
  return (
    <section className={`tile cc-card cp-card cp-tanks-card ${worst ? `cp-${worst}` : ""}`}>
      <Head title="Holding tanks" to="/tanks" />
      {!q.data ? <p className="muted cc-empty">{q.isError ? "Tanks unavailable." : "Loading…"}</p>
        : tanks.length === 0 ? <p className="muted cc-empty">No tanks shown.</p>
          : <TankRow tanks={tanks} size={kiosk ? 0.62 : 0.56} now={now} link />}
      {q.data && tanks.length > 0 && <p className="muted small tk-note">Stepped sensors: empty, 1/3, 2/3, full.</p>}
    </section>
  );
}

/** Compass gateway health and the Compass DC voltage. */
export function CompassHealthCard(_: CardProps) {
  const q = useCompass();
  const volts = q.data?.devices.find((d) => d.kind === "dc_voltage");
  return (
    <section className="tile cc-card cp-card">
      <Head title="Compass" to="/compass#health" />
      {!q.data ? <p className="muted cc-empty">{q.isError ? "Compass unavailable." : "Loading…"}</p> : (
        <>
          <HealthPanel data={q.data} />
          {volts && (
            <div className="cc-stats">
              <div title={`${volts.entity_id} (separate from the TBB battery voltage)`}>
                <span className="muted small">{volts.name}</span>
                <strong>{volts.value == null ? "—" : `${volts.value.toFixed(2)} ${volts.unit ?? "V"}`}</strong>
              </div>
            </div>
          )}
        </>
      )}
    </section>
  );
}

/** The floorplan with light icons, on the dashboard and wall display. On phones a button that opens it full screen. */
export function FloorplanCard({ kiosk }: CardProps) {
  const q = useCompass();
  const phone = useIsPhone() && !kiosk;
  const [viewing, setViewing] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  if (q.data && !q.data.floorplan) return null; // nothing to show until a floorplan is uploaded
  if (phone || viewing) return <FloorplanLauncher data={q.data} open={viewing} setOpen={setViewing} />;
  return (
    <section className={`tile cc-card cp-card cp-fp-card ${kiosk ? "cp-fp-kiosk" : ""}`}>
      <Head title="Floorplan" to="/lighting" />
      {!q.data ? <p className="muted cc-empty">Loading…</p> : <Floorplan data={q.data} compact onError={setMsg} />}
      {msg && <p className="small notice">{msg}</p>}
    </section>
  );
}

/** Water pump and tank heater. Separate from lighting and never part of a scene or All off. */
export function UtilitiesCard(_: CardProps) {
  const q = useCompass();
  const now = useNow(15_000);
  const [msg, setMsg] = useState<string | null>(null);
  const items = (q.data?.devices ?? []).filter((d) => d.submodule === "water" && d.dashboard);
  if (q.data && items.length === 0) return null;
  return (
    <section className="tile cc-card cp-card">
      <Head title="Water & utilities" to="/tanks" />
      {!q.data ? <p className="muted cc-empty">Loading…</p> : items.map((d) => <UtilityTile key={d.key} d={d} now={now} onError={setMsg} />)}
      {msg && <p className="small notice">{msg}</p>}
    </section>
  );
}

/** Slides, awnings and leveler: movement status only, no controls. */
export function MotionCard(_: CardProps) {
  const q = useCompass();
  const now = useNow(15_000);
  const items = (q.data?.devices ?? []).filter((d) => isMotion(d) && d.dashboard);
  if (q.data && items.length === 0) return null;
  return (
    <section className="tile cc-card cp-card">
      <Head title="Slides & leveling" to="/compass" />
      {!q.data ? <p className="muted cc-empty">Loading…</p> : <MotionList devices={items} now={now} lockout={q.data.health.in_motion_lockout} />}
    </section>
  );
}
