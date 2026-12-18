import { useMemo, useState } from "react";
import { PageHeader } from "../../core/PageHeader";
import { errorMessage } from "../../core/api";
import { BatteryGauge } from "./SmartIcon";
import { AVAIL_LABEL, batteryClass, useBatteries, when } from "./data";
import type { BatteryItem } from "./types";

type Sort = "lowest" | "name" | "room";
const RANK: Record<string, number> = { critical: 0, low: 0, warning: 1, unknown: 2, normal: 3 };

/** Every battery powered device in one list: lowest first, filter by room and type. */
export function DeviceHealthPage() {
  const q = useBatteries();
  const [sort, setSort] = useState<Sort>("lowest");
  const [room, setRoom] = useState("");
  const [type, setType] = useState("");
  const items = q.data?.items ?? [];
  const rooms = useMemo(() => [...new Set(items.map((i) => i.room).filter(Boolean))].sort(), [items]);
  const types = useMemo(() => [...new Set(items.map((i) => i.type_label).filter(Boolean))].sort(), [items]);
  const rows = items
    .filter((i) => (!room || i.room === room) && (!type || i.type_label === type))
    .sort((a: BatteryItem, b: BatteryItem) => {
      if (sort === "name") return a.name.localeCompare(b.name);
      if (sort === "room") return (a.room || "~").localeCompare(b.room || "~") || a.name.localeCompare(b.name);
      return (RANK[a.battery_status] ?? 9) - (RANK[b.battery_status] ?? 9) || (a.battery_percent ?? 101) - (b.battery_percent ?? 101);
    });
  const t = q.data?.thresholds;
  const attention = items.filter((i) => ["critical", "low", "warning"].includes(i.battery_status)).length;
  return (
    <section className="sd-page">
      <PageHeader title="Device health" />
      {!q.data ? <p className="muted">{q.isError ? errorMessage(q.error) : "Loading…"}</p> : (
        <>
          <p className="muted small">
            {attention ? `${attention} need${attention === 1 ? "s" : ""} attention. ` : "All batteries fine. "}
            Normal above {t?.warning}%, warning {(t?.critical ?? 15) + 1}–{t?.warning}%, critical at {t?.critical}% or below. A device's own low-battery flag always wins.
          </p>
          <div className="row pt-filters" role="toolbar" aria-label="Sort and filter">
            <label className="small">Sort <select value={sort} onChange={(e) => setSort(e.target.value as Sort)}>
              <option value="lowest">Lowest battery first</option><option value="name">Name</option><option value="room">Room</option>
            </select></label>
            <label className="small">Room <select value={room} onChange={(e) => setRoom(e.target.value)}>
              <option value="">All</option>{rooms.map((r) => <option key={r}>{r}</option>)}
            </select></label>
            <label className="small">Type <select value={type} onChange={(e) => setType(e.target.value)}>
              <option value="">All</option>{types.map((r) => <option key={r}>{r}</option>)}
            </select></label>
          </div>
          {rows.length === 0 ? <p className="muted">No battery powered devices{room || type ? " match" : ""}.</p> : (
            <div className="tile">
              <table className="pt-table small sd-table">
                <thead><tr><th>Battery</th><th>Device</th><th>Room</th><th>Type</th><th>Batteries</th><th>Status</th><th>Last HA report</th><th>Firmware</th></tr></thead>
                <tbody>
                  {rows.map((i) => (
                    <tr key={`${i.source}:${i.key}`}>
                      <td className={`nowrap ${batteryClass(i.battery_status)}`}>
                        <BatteryGauge percent={i.battery_percent} status={i.battery_status} size={22} /> {i.battery_percent !== null ? `${Math.round(i.battery_percent)}%` : "—"}
                        <div className="small">{i.battery_label}{i.battery_voltage != null ? ` · ${i.battery_voltage.toFixed(2)} V` : ""}</div>
                      </td>
                      <td><strong>{i.name}</strong>{i.manufacturer || i.model ? <div className="muted">{[i.manufacturer, i.model].filter(Boolean).join(" ")}</div> : null}</td>
                      <td>{i.room || "—"}</td>
                      <td>{i.type_label}</td>
                      <td>{[i.battery_quantity ? `${i.battery_quantity} ×` : "", i.battery_type ?? ""].join(" ").trim() || "—"}</td>
                      <td>{AVAIL_LABEL[i.availability] ?? i.availability}</td>
                      <td className="nowrap">{when(i.last_reported)}</td>
                      <td>{i.firmware ? `${i.firmware.installed_version ?? "—"}${i.firmware.update_available ? ` (update ${i.firmware.latest_version})` : ""}` : "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <p className="small muted">{q.data.note}</p>
        </>
      )}
    </section>
  );
}
