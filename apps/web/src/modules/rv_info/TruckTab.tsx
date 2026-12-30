import { useState } from "react";
import { api, errorMessage } from "../../core/api";
import { PICTURES, upload } from "../../core/upload";
import type { Units } from "../control_center/format";
import { useMaintenance } from "../maintenance/data";
import { MaintenancePage } from "../maintenance/MaintenancePage";
import { size, volume, weight } from "./data";
import { ConfirmButton, FileButton, SpecTile, type SpecRow } from "./parts";
import { day, linkMaintenance, useCan, useSave, type Equipment, type TruckSpecs } from "./rig";
import { TruckEditor } from "./TruckEditor";

type Key = keyof TruckSpecs;

export function TruckTab({ e, units }: { e: Equipment; units: Units }) {
  const admin = useCan("admin");
  const [editing, setEditing] = useState(false);
  const { specs: t, sources, photo_id } = e.truck;
  const photo = useSave((f: File) => upload("/api/equipment/truck/photo", f)), noPhoto = useSave(() => api("/api/equipment/truck/photo", { method: "DELETE" }));
  if (editing) return <div className="tile"><TruckEditor truck={e.truck} onDone={() => setEditing(false)} /></div>;

  const num = (k: Key, label: string, show: (v: number, u: Units) => string, note?: string): SpecRow => {
    const v = t[k] as number | null;
    return { label, value: v === null ? null : show(v, units), source: sources[k] ?? null, note };
  };
  const text = (k: Key, label: string): SpecRow => ({ label, value: (t[k] as string | null) || null });
  const psi = (v: number) => `${v} psi`;
  const name = [t.year, t.manufacturer, t.model, t.trim].filter(Boolean).join(" ") || "Truck";
  const m = e.mileage;
  const error = photo.error ?? noPhoto.error;
  return (
    <>
      <section className="tile eq-truck">
        {photo_id && <img src={`/api/equipment/truck/photo?v=${photo_id}`} alt={name} />}
        <div className="grow">
          <div className="row eq-title"><h2 className="ri-name grow">{name}</h2>{admin && <button onClick={() => setEditing(true)}>Edit</button>}</div>
          <div className="ri-hero">
            <div><span>Mileage</span><strong>{m?.odometer != null ? `${Math.round(m.odometer).toLocaleString()} ${m.unit ?? ""}` : "—"}</strong></div>
            <div><span>Height</span><strong>{size(t.height_in, units)}</strong></div>
            <div><span>GVWR</span><strong>{weight(t.gvwr_lb, units)}</strong></div>
          </div>
          <p className="muted small">{m?.odometer != null ? `Mileage from Maintenance${m.on ? `, ${day(m.on)}` : ""}. ` : "Enter the mileage under Maintenance below. "}Nothing here is assumed: what nobody has entered says so.</p>
          {admin && (
            <div className="row">
              <FileButton accept={PICTURES} label={photo.isPending ? "Uploading…" : photo_id ? "Replace photo" : "Add a photo"} disabled={photo.isPending} onPick={(f) => photo.mutate(f)} />
              {photo_id && <ConfirmButton label="Remove photo" sure="Remove it" onConfirm={() => noPhoto.mutate(undefined)} />}
            </div>
          )}
          {error && <p className="error" role="alert">{errorMessage(error)}</p>}
        </div>
      </section>
      <div className="ri-grid eq-grid">
        <SpecTile title="Weight and towing ratings" rows={[
          num("gvwr_lb", "GVWR", weight, "most the loaded truck may weigh"), num("gcwr_lb", "GCWR", weight, "truck and RV together"),
          num("gawr_front_lb", "Front GAWR", weight), num("gawr_rear_lb", "Rear GAWR", weight), num("payload_lb", "Payload on the sticker", weight),
          num("curb_lb", "Curb weight", weight), num("max_fifth_wheel_lb", "Fifth-wheel towing capacity", weight),
        ]} />
        <SpecTile title="Hitch" rows={[
          { label: "Hitch", value: [t.hitch_make, t.hitch_model].filter(Boolean).join(" ") || null }, num("hitch_rating_lb", "Weight rating", weight),
          num("hitch_vertical_lb", "Maximum vertical load", weight), num("hitch_weight_lb", "Installed weight", weight),
        ]} />
        <SpecTile title="Dimensions" rows={[
          num("height_in", "Height", size), num("length_in", "Length", size), num("width_in", "Width", size), num("width_mirrors_in", "Width with mirrors", size),
          num("wheelbase_in", "Wheelbase", size), num("bed_length_in", "Bed length", size),
        ]} />
        <SpecTile title="Powertrain" rows={[
          text("engine", "Engine"), text("transmission", "Transmission"), text("drivetrain", "Drivetrain"), text("axle_ratio", "Axle ratio"),
          { label: "Rear wheels", value: t.rear_wheels === "dual" ? "Dual" : t.rear_wheels === "single" ? "Single" : null },
          num("fuel_gal", "Fuel capacity", volume), num("def_gal", "DEF capacity", volume),
        ]} />
        <SpecTile title="Tires" rows={[
          text("tire_front", "Front size"), text("tire_rear", "Rear size"), num("tire_front_psi", "Front pressure, recommended", psi), num("tire_rear_psi", "Rear pressure, recommended", psi),
        ]} />
        {!e.truck.private_hidden && (
          <SpecTile title="Vehicle" rows={[
            text("vin", "VIN"), text("plate", "License plate"), text("plate_state", "Registration state"),
            { label: "Purchased", value: t.purchased_on && day(t.purchased_on) },
          ]}><p className="muted small">Only adults see this part.</p></SpecTile>
        )}
      </div>
      {t.notes && <section className="tile"><h3>Notes</h3><p className="ri-notes">{t.notes}</p></section>}
      {e.maintenance_on && <TruckMaintenance linked={e.truck.maintenance_id} admin={admin} />}
    </>
  );
}

function TruckMaintenance({ linked, admin }: { linked: string | null; admin: boolean }) {
  const vehicles = useMaintenance().data?.vehicles;
  const [pick, setPick] = useState("");
  const link = useSave(linkMaintenance);
  if (!vehicles) return null;
  const found = linked && vehicles.some((v) => v.id === linked);
  return (
    <section className="eq-maint">
      <h2 className="eq-h">Maintenance</h2>
      {found ? (
        <>
          <MaintenancePage only={linked} />
          {admin && <p className="muted small">Also on the Maintenance page. <button type="button" className="linkish" onClick={() => link.mutate({ vehicle_id: null })}>This is not the truck</button></p>}
        </>
      ) : (
        <div className="tile">
          <p>The truck's mileage, service intervals, reminders and documents are kept in Maintenance.{!admin && " An admin can connect it here."}</p>
          {admin && (
            <div className="row">
              {vehicles.length > 0 && (
                <>
                  <select aria-label="Vehicle in Maintenance" value={pick} onChange={(ev) => setPick(ev.target.value)}>
                    <option value="">Already there? Pick it…</option>
                    {vehicles.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}
                  </select>
                  <button type="button" disabled={!pick || link.isPending} onClick={() => link.mutate({ vehicle_id: pick })}>Use this one</button>
                </>
              )}
              <button type="button" className={vehicles.length ? "" : "primary"} disabled={link.isPending} onClick={() => link.mutate({ create: true })}>Add the truck to Maintenance</button>
            </div>
          )}
        </div>
      )}
      {link.error && <p className="error" role="alert">{errorMessage(link.error)}</p>}
    </section>
  );
}
