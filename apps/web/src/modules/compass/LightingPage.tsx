import { useState } from "react";
import { errorMessage } from "../../core/api";
import { useMe } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { Floorplan } from "./Floorplan";
import { SceneBar } from "./Scenes";
import { HealthPanel } from "./Health";
import { LightTile } from "./LightControl";
import { byRoom, inControls, shownState, useCompass, useGroupCommand } from "./data";
import { PageHeader, SettingsButton } from "../../core/PageHeader";

/** All lights by room, with brightness sliders, room on/off and All off. */
export function LightingPage() {
  const q = useCompass();
  const me = useMe().data;
  const [msg, setMsg] = useState<string | null>(null);
  const group = useGroupCommand(setMsg);
  if (!q.data) return <section><PageHeader title="Lighting" /><p className="muted">{q.isError ? errorMessage(q.error) : "Loading…"}</p></section>;
  const lights = q.data.devices.filter(inControls);
  const anyOn = lights.some((d) => shownState(d).on);
  return (
    <section className="cp-page">
      <PageHeader title="Lighting">
        {me && atLeast(me.role, "admin") && <SettingsButton to="/settings/lighting" />}
        <button type="button" className="primary" disabled={!anyOn || group.isPending} onClick={() => { setMsg(null); group.mutate({ action: "off" }); }}>All lights off</button>
      </PageHeader>
      <SceneBar scenes={q.data.scenes} onMessage={setMsg} />
      {msg && <p className="small notice">{msg}</p>}
      {(q.data.floorplan || (me && atLeast(me.role, "admin"))) && (
        <div className="tile"><Floorplan data={q.data} admin={Boolean(me && atLeast(me.role, "admin"))} onError={setMsg} /></div>
      )}
      {lights.length === 0 && <p className="muted">No lights are enabled. An admin can add them under Settings › Lighting.</p>}
      <div className="cp-rooms">
        {byRoom(lights).map(([room, items]) => {
          const roomOn = items.some((d) => shownState(d).on);
          const controllable = items.some((d) => d.can_control);
          return (
            <div key={room} className="tile cp-room">
              <div className="row cp-room-head">
                <h3 className="grow">{room.toUpperCase()}</h3>
                <button type="button" className={`cp-power ${roomOn ? "cp-power-on" : ""}`} disabled={!controllable || group.isPending}
                  aria-pressed={roomOn} aria-label={`${room}: ${roomOn ? "turn lights off" : "turn lights on"}`}
                  title={roomOn ? `Turn ${room} lights off` : `Turn ${room} lights on`}
                  onClick={() => { setMsg(null); group.mutate({ action: roomOn ? "off" : "on", room }); }}>
                  <PowerIcon />
                </button>
              </div>
              {items.map((d) => <LightTile key={d.key} d={d} onError={setMsg} />)}
            </div>
          );
        })}
      </div>
      <h2 id="health" className="pt-h2">Compass connection</h2>
      <div className="tile"><HealthPanel data={q.data} open /></div>
      <p className="muted small">
        Commands go through Home Assistant: Compass lights to the Lippert controller over Bluetooth, other lights (such
        as SONOFF relays over Matter) through their own integration. A light that shows "On" right away is what Home
        Assistant reports, not a separate confirmation from the light itself. Wall switch changes show up as soon as
        Home Assistant reports them.
      </p>
    </section>
  );
}

/** The power symbol for a room's lights button. */
function PowerIcon() {
  return (
    <svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round">
      <path d="M12 3v8" />
      <path d="M6.6 6.6a8 8 0 1 0 10.8 0" />
    </svg>
  );
}
