import { useEffect, useState } from "react";
import { useMe } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { PageHeader, SettingsButton } from "../../core/PageHeader";
import { useControlCenterLiveSync } from "../control_center/data";
import { useNow } from "../tbb_power/cards";
import { scheduleWhen, untilLabel, useGroupCommand, useOutlets, useTimers } from "./data";
import { DeviceCard } from "./DeviceCard";
import { OutletMap } from "./OutletMap";

export function OutletsPage() {
  useControlCenterLiveSync();
  const me = useMe().data!;
  const admin = atLeast(me.role, "admin");
  const q = useOutlets();
  useNow(15_000); // countdowns
  const [msg, setMsg] = useState<string | null>(null);
  const group = useGroupCommand(setMsg);
  const timers = useTimers(setMsg);
  const data = q.data;
  useEffect(() => {
    if (data && location.hash) document.getElementById(location.hash.slice(1))?.scrollIntoView({ block: "start" });
    // Only once the devices are on screen (links from floorplan icons).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [Boolean(data)]);
  const names = Object.fromEntries((data?.devices ?? []).flatMap((d) => d.outlets).map((o) => [o.key, o.name]));
  const haDown = data && data.ha.state !== "connected";

  return (
    <section className="ol-page">
      <PageHeader title="Smart Outlets">
        {admin && <SettingsButton to="/settings/modules#outlets" />}
      </PageHeader>
      {!data ? <p className="muted">{q.isError ? "Outlets unavailable." : "Loading…"}</p> : (
        <>
          {haDown && <p className="notice small">Home Assistant is not connected ({data.ha.state.replace(/_/g, " ")}). Showing the last states received; switching is not possible.</p>}
          {msg && <p className="notice small" role="alert">{msg}</p>}
          {data.groups.length > 0 && (
            <div className="tile ol-groups">
              <h3>GROUPS</h3>
              {data.groups.map((g) => (
                <div key={g.key} className="row">
                  <span className="grow"><strong>{g.name}</strong> <span className="muted small">{g.outlets.map((k) => names[k] ?? k).join(", ")}</span></span>
                  <button type="button" disabled={group.isPending} onClick={() => group.mutate({ group: g.key, action: "on" })}>All on</button>
                  <button type="button" disabled={group.isPending} onClick={() => group.mutate({ group: g.key, action: "off" })}>All off</button>
                </div>
              ))}
              <p className="muted small">Outlets marked critical are never switched by a group.</p>
            </div>
          )}
          {data.devices.length === 0 ? (
            <div className="tile"><p>No smart plugs set up.</p><p className="muted small">Map a plug's Home Assistant switches under Modules › Smart Outlets. Switches are never added automatically.</p></div>
          ) : (
            <div className="ol-grid">{data.devices.map((d) => <DeviceCard key={d.key} d={d} data={data} onError={setMsg} />)}</div>
          )}
          {(data.timers.length > 0 || data.schedules.length > 0) && (
            <div className="tile">
              <h3>TIMERS AND SCHEDULES</h3>
              {data.timers.map((t) => (
                <div key={t.id} className="row small">
                  <span className="grow">{names[t.outlet] ?? t.outlet}: turns {t.action} in {untilLabel(t.due_at)}</span>
                  {data.settings.can_schedule && <button type="button" onClick={() => timers.cancel.mutate(t.id)}>Cancel</button>}
                </div>
              ))}
              {data.schedules.map((s) => (
                <div key={s.key} className={`ol-sched small ${s.enabled ? "" : "muted"}`}>
                  <strong>{s.name}</strong>: turn {s.action} {[...s.outlets.map((k) => names[k] ?? k), ...s.groups.map((g) => data.groups.find((x) => x.key === g)?.name ?? g)].join(", ")}
                  {" · "}{scheduleWhen(s)}
                  {" · "}{!s.enabled ? "Paused" : s.problem ? <span className="notice">{s.problem}</span> : s.next_run ? `next ${new Date(s.next_run).toLocaleString([], { weekday: "short", hour: "numeric", minute: "2-digit" })}` : "—"}
                  {s.last_result && <span className="muted"> · last: {s.last_result}</span>}
                </div>
              ))}
              <p className="muted small">Timers and schedules run on the RV Central server in {data.settings.timezone} time, so no screen needs to stay open.{" "}
                {!data.settings.has_position && "Sunrise and sunset schedules need a GPS position."}</p>
            </div>
          )}
          <p className="muted small">States come from Home Assistant as soon as it reports them, including changes made in the maker's app.
            A switch shows "Turning on…" until Home Assistant confirms, up to {data.settings.command_timeout_seconds} s. {data.off_note}</p>
          {(data.floorplan || admin) && (
            <div className="tile">
              <h3>OUTLETS ON THE FLOORPLAN</h3>
              <OutletMap data={data} admin={admin} onError={setMsg} />
            </div>
          )}
        </>
      )}
    </section>
  );
}
