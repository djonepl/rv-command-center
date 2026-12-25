import { useState } from "react";
import { Link } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { post } from "../../core/api";
import { useMe, useModules } from "../../core/hooks";
import { atLeast } from "../../core/types";
import type { CardProps } from "../control_center/cards";
import { useAlerts } from "../control_center/data";
import { BatteryText, DeviceDetail } from "./DeviceViews";
import { SmartIcon } from "./SmartIcon";
import { duration, fmt1, humText, isStale, safetyGroups, tempText, useSmart, wetLeaks } from "./data";
import type { SmartDevice, SmartNow } from "./types";

function Head({ title, to, badge }: { title: string; to: string; badge?: React.ReactNode }) {
  return (
    <header className="cc-card-head">
      <h3><Link to={to}>{title.toUpperCase()}</Link></h3>
      {badge ?? <Link to={to} className="cc-more" aria-label={`Open ${title}`}>›</Link>}
    </header>
  );
}

export const READINESS_LABEL: Record<string, string> = {
  ready: "Ready: everything closed",
  not_ready: "Not ready: something is open",
  unverified: "Unable to verify: a sensor is offline",
  none: "No sensors included",
};

/** Room temperatures and humidity, one line per sensor, with the interior average when turned on. */
export function SmartClimateCard({ kiosk }: CardProps) {
  const q = useSmart();
  const [open, setOpen] = useState<SmartDevice | null>(null);
  const rooms = (q.data?.devices ?? []).filter((d) => d.climate && d.dashboard);
  const avg = q.data?.average;
  return (
    <section className={`tile cc-card sd-card ${kiosk ? "sd-card-kiosk" : ""}`}>
      <Head title="Climate" to="/sensors" />
      {!q.data ? <p className="muted cc-empty">{q.isError ? "Sensors unavailable." : "Loading…"}</p>
        : rooms.length === 0 ? <p className="muted cc-empty">No temperature sensors on the dashboard.</p> : (
          <>
            {avg && avg.used > 0 && (
              <div className="sd-avg">
                <span className="muted small">Inside average</span>
                <strong>{avg.temperature !== null ? `${fmt1(avg.temperature)}${avg.unit}` : "—"}</strong>
                {avg.humidity !== null && <span>{fmt1(avg.humidity)}% RH</span>}
                {avg.used < avg.count && <span className="small muted">{avg.used} of {avg.count} sensors</span>}
              </div>
            )}
            <ul className="sd-list">
              {rooms.map((d) => (
                <li key={d.key}>
                  <button type="button" className={`sd-line ${d.availability !== "online" ? "sd-tile-off" : ""}`} onClick={() => setOpen(d)}>
                    <span className="grow sd-line-name">{d.name}</span>
                    <span className={`sd-line-val ${isStale(d) ? "sd-stale" : ""}`}>
                      {d.capabilities.includes("temperature") && <strong>{tempText(d)}</strong>}
                      {d.capabilities.includes("humidity") && <span>{humText(d)}</span>}
                    </span>
                    {d.battery && d.battery.status !== "normal" && <BatteryText d={d} />}
                  </button>
                </li>
              ))}
            </ul>
          </>
        )}
      {open && <DeviceDetail d={q.data?.devices.find((x) => x.key === open.key) ?? open} onClose={() => setOpen(null)} />}
    </section>
  );
}

/** Leaks, doors and hatches, and travel readiness at a glance. */
export function SafetyCard({ kiosk }: CardProps) {
  const q = useSmart();
  const [open, setOpen] = useState<SmartDevice | null>(null);
  const groups = safetyGroups(q.data?.devices ?? []);
  const r = q.data?.readiness;
  return (
    <section className={`tile cc-card sd-card ${kiosk ? "sd-card-kiosk" : ""}`}>
      <Head title="Leaks & doors" to="/sensors" />
      {!q.data ? <p className="muted cc-empty">{q.isError ? "Sensors unavailable." : "Loading…"}</p>
        : groups.length === 0 ? <p className="muted cc-empty">No leak or door sensors on the dashboard.</p> : (
          <>
            {r && r.status !== "none" && <p className={`sd-ready sd-ready-${r.status}`}>{READINESS_LABEL[r.status]}</p>}
            {groups.map((g) => (
              <div key={g.title} className="sd-group">
                <h4>{g.title}</h4>
                <ul className="sd-list">
                  {g.items.map((d) => {
                    const wet = d.leak?.active;
                    const open = d.contact?.state === "open";
                    const off = d.leak ? (!wet && d.leak.state !== "dry") : d.contact?.state !== "open" && d.contact?.state !== "closed";
                    return (
                      <li key={d.key}>
                        <button type="button" className={`sd-line ${wet ? "sd-wet" : open ? "sd-open" : off ? "sd-tile-off" : ""}`} onClick={() => setOpen(d)}>
                          <SmartIcon name={wet ? "leak" : d.icon} open={open} size={18} />
                          <span className="grow sd-line-name">{d.name}</span>
                          <strong className="sd-line-val">
                            {d.leak ? (wet ? "WATER DETECTED" : d.leak.label) : `${d.contact!.label}${open && d.contact!.open_seconds ? ` · ${duration(d.contact!.open_seconds)}` : ""}`}
                          </strong>
                          {d.battery && d.battery.status !== "normal" && <BatteryText d={d} />}
                        </button>
                      </li>
                    );
                  })}
                </ul>
              </div>
            ))}
          </>
        )}
      {open && <DeviceDetail d={q.data?.devices.find((x) => x.key === open.key) ?? open} onClose={() => setOpen(null)} />}
    </section>
  );
}

const leakAlertKey = (key: string) => `smart:leak:${key}`;

/**
 * Red banner over the dashboard and wall tablet for as long as any leak sensor reads wet (or went offline
 * while wet). Acknowledging marks the alert seen and stops repeated announcements; the banner itself only
 * goes away when the sensor reports dry.
 */
export function LeakBanner({ kiosk = false }: { kiosk?: boolean }) {
  const on = !!useModules().data?.find((m) => m.id === "smart_devices")?.enabled;
  const q = useSmart(on);
  const wetNow = q.data ? wetLeaks(q.data) : [];
  const alerts = useAlerts(on && wetNow.length > 0).data ?? [];
  const me = useMe().data;
  const qc = useQueryClient();
  const data: SmartNow | undefined = q.data;
  // leaks.count is how many leak sensors there are; only an active (wet or wet-then-offline) leak shows the banner.
  if (!on || !data || wetNow.length === 0) return null;
  const wet = wetNow;
  return (
    <div className={`sd-banner ${kiosk ? "sd-banner-kiosk" : ""}`} role="alert">
      <SmartIcon name="leak" size={kiosk ? 40 : 30} />
      <div className="grow">
        <strong>WATER LEAK DETECTED</strong>
        <ul>
          {wet.map((d) => {
            const a = alerts.find((x) => x.key === leakAlertKey(d.key) && !x.cleared_at);
            return (
              <li key={d.key}>
                {d.name}{d.room ? ` (${d.room})` : ""} · {duration(d.leak!.duration_seconds)}
                {d.leak!.latched_offline && " · sensor offline, last reading was wet"}
                {a && !a.acknowledged_at && me && atLeast(me.role, "member") && (
                  <button type="button" onClick={async () => { await post(`/api/alerts/${a.id}/ack`).catch(() => undefined); qc.invalidateQueries({ queryKey: ["cc", "alerts"] }); }}>
                    Acknowledge
                  </button>
                )}
                {a?.acknowledged_at && <span className="small"> · acknowledged, stays until it reads dry</span>}
              </li>
            );
          })}
        </ul>
      </div>
      <Link to="/sensors#leaks" className="button-link">Details</Link>
    </div>
  );
}
