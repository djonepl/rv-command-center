import { useState } from "react";
import { Link } from "react-router-dom";
import { useMe } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { PageHeader } from "../../core/PageHeader";
import { errorMessage } from "../../core/api";
import { DeviceDetail, DeviceTile } from "./DeviceViews";
import { DeviceEditor } from "./DeviceEditor";
import { READINESS_LABEL } from "./cards";
import { byGroup, fmt1, useSmart } from "./data";
import type { SmartDevice } from "./types";

/** Climate, leak monitoring, doors and hatches with travel readiness. One card per physical device. */
export function SensorsPage() {
  const me = useMe().data;
  const admin = !!me && atLeast(me.role, "admin");
  const q = useSmart(true, admin);
  const [open, setOpen] = useState<string | null>(null);
  const [edit, setEdit] = useState<SmartDevice | null>(null);
  const [adding, setAdding] = useState(false);
  if (!q.data) return <section><PageHeader title="Sensors" /><p className="muted">{q.isError ? errorMessage(q.error) : "Loading…"}</p></section>;
  const shown = q.data.devices.filter((d) => d.enabled);
  const climate = shown.filter((d) => d.climate);
  const leaks = shown.filter((d) => d.leak);
  const contacts = shown.filter((d) => d.contact);
  const other = shown.filter((d) => !d.climate && !d.leak && !d.contact);
  const avg = q.data.average;
  const r = q.data.readiness;
  const openDev = open ? q.data.devices.find((d) => d.key === open) : undefined;
  const wet = leaks.filter((d) => d.leak!.active).length;
  const offlineLeaks = leaks.filter((d) => !d.leak!.active && d.leak!.state !== "dry").length;
  return (
    <section className="sd-page">
      <PageHeader title="Sensors">
        {admin && <button type="button" onClick={() => setAdding(true)}>+ Add device</button>}
        {admin && <Link to="/settings/devices" className="button-link">Manage devices</Link>}
      </PageHeader>
      {!["connected", "ok"].includes(q.data.ha) && <p className="notice small">Home Assistant: {q.data.ha}. Values may be out of date.</p>}
      {shown.length === 0 && <p className="muted">No sensors set up yet.{admin ? " Use Add device to pick them from Home Assistant." : ""}</p>}

      {climate.length > 0 && (
        <>
          <div className="row sd-h2"><h2 className="grow">Climate</h2>
            {avg && avg.used > 0 && <span className="sd-avg-inline">Inside average <strong>{fmt1(avg.temperature)}{avg.unit}</strong>{avg.humidity !== null && ` · ${fmt1(avg.humidity)}% RH`}{avg.used < avg.count ? ` (${avg.used} of ${avg.count} sensors reporting)` : ""}</span>}
          </div>
          <div className="sd-grid">{climate.map((d) => <DeviceTile key={d.key} d={d} onOpen={() => setOpen(d.key)} />)}</div>
        </>
      )}

      {leaks.length > 0 && (
        <>
          <div className="row sd-h2" id="leaks"><h2 className="grow">Leak monitoring</h2>
            <span className={wet ? "sd-bad" : offlineLeaks ? "sd-warn" : "muted"}>
              {wet ? `${wet} wet` : offlineLeaks ? `${offlineLeaks} unable to verify` : `All ${leaks.length} dry`}
            </span>
          </div>
          <div className="sd-grid">{leaks.map((d) => <DeviceTile key={d.key} d={d} onOpen={() => setOpen(d.key)} />)}</div>
          <p className="small muted">A leak stays active until the sensor reports dry again. Acknowledging stops repeated announcements but does not clear it. RV Central never turns off the water pump or valves.</p>
        </>
      )}

      {contacts.length > 0 && (
        <>
          <div className="row sd-h2"><h2 className="grow">Doors, hatches and compartments</h2></div>
          {r.status !== "none" && <p className={`sd-ready sd-ready-${r.status}`}>Travel readiness: {READINESS_LABEL[r.status]}</p>}
          <div className="sd-grid">{contacts.map((d) => <DeviceTile key={d.key} d={d} onOpen={() => setOpen(d.key)} />)}</div>
        </>
      )}

      {other.length > 0 && (
        <>
          <div className="row sd-h2"><h2 className="grow">Other</h2></div>
          <div className="sd-grid">{other.map((d) => <DeviceTile key={d.key} d={d} onOpen={() => setOpen(d.key)} />)}</div>
        </>
      )}
      <p className="small muted"><Link to="/device-health">Batteries and device health ›</Link></p>
      {openDev && <DeviceDetail d={openDev} onClose={() => setOpen(null)} onEdit={admin ? () => { setOpen(null); setEdit(openDev); } : undefined} />}
      {edit && <DeviceEditor device={edit} onClose={() => setEdit(null)} />}
      {adding && <DeviceEditor onClose={() => setAdding(false)} />}
    </section>
  );
}

/** Admin list of every smart device (enabled or not) with add, edit and remove. */
export function SmartDevicesSettings() {
  const q = useSmart(true, true);
  const [edit, setEdit] = useState<SmartDevice | null>(null);
  const [adding, setAdding] = useState(false);
  return (
    <section className="sd-page">
      <PageHeader title="Devices"><button type="button" className="primary" onClick={() => setAdding(true)}>+ Add device</button></PageHeader>
      <p className="muted small">
        Sensors from Home Assistant of any brand (Matter, Thread, Zigbee, Wi-Fi…). Removing a device here only removes it from
        RV Central; Home Assistant and the device are not changed. Lights are managed under <Link to="/settings/lighting">Lighting</Link>.
      </p>
      {!q.data ? <p className="muted">{q.isError ? errorMessage(q.error) : "Loading…"}</p> : (
        <div className="tile">
          <table className="pt-table small sd-table">
            <thead><tr><th>Device</th><th>Type</th><th>Room</th><th>Status</th><th>Floor plan</th><th /></tr></thead>
            <tbody>
              {byGroup(q.data.devices).map((d) => (
                <tr key={d.key} className={d.enabled ? "" : "muted"}>
                  <td><strong>{d.name}</strong>{d.manufacturer || d.model ? <div className="muted">{[d.manufacturer, d.model].filter(Boolean).join(" ")}</div> : null}</td>
                  <td>{d.type_label}</td>
                  <td>{d.room || "—"}</td>
                  <td>{!d.enabled ? "Disabled" : d.missing_entities.length ? `Missing ${d.missing_entities.length} entit${d.missing_entities.length === 1 ? "y" : "ies"}` : d.availability === "online" ? "Online" : d.availability}</td>
                  <td>{!d.show_floorplan ? "Hidden" : d.floorplan ? "Placed" : "Not placed"}</td>
                  <td><button type="button" onClick={() => setEdit(d)}>Edit</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="small muted">To place a device, open the floor plan (Lighting or the dashboard) and use Place icons.</p>
      {edit && <DeviceEditor device={edit} onClose={() => setEdit(null)} />}
      {adding && <DeviceEditor onClose={() => setAdding(false)} />}
    </section>
  );
}
