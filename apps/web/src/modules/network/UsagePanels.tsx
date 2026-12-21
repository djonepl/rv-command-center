import { Fragment, useMemo, useState } from "react";
import { LineChart } from "../propane/Charts";
import { HBars, PROVIDER_COLOR, StackedDays } from "./UsageCharts";
import {
  ARCHIVE_REASON, lagText,
  DEVICE_ICONS, PERIODS, PROVIDERS, ago, bytes, deviceEmoji, deviceExportUrl, duration, editDevice, exportUrl, gbText, mbps,
  mergeDevice, refreshArchive, savePlan, unmergeDevice, useDevice, useDevices, useDiagnostics, useHistory, useOverview, usePlans,
  useUsageMutation, KIND_LABEL, PRESENCE_LABEL, useConnections, type ConnectionChange, type DeviceRow, type Health, type HealthItem,
  type Overview, type PeriodSel, type Plan, type Presence, type Provider,
} from "./tracking";

// Times are stored in UTC and shown in the RV's time zone (the API's tz), whatever the viewing device's zone is.
const fmtTime = (iso: string | null | undefined, tz?: string) => {
  if (!iso) return "—";
  const opts: Intl.DateTimeFormatOptions = { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" };
  try {
    return new Date(iso).toLocaleString([], tz ? { ...opts, timeZone: tz, timeZoneName: "short" } : opts);
  } catch {
    return new Date(iso).toLocaleString([], opts);
  }
};

// ---- shared ------------------------------------------------------------------------------------
export function PeriodPicker({ value, onChange, options = PERIODS }: { value: PeriodSel; onChange: (p: PeriodSel) => void; options?: [string, string][] }) {
  return (
    <div className="net-period">
      <div className="seg net-seg" role="group" aria-label="Period">
        {options.map(([k, label]) => (
          <button key={k} type="button" className={value.period === k ? "primary" : ""} aria-pressed={value.period === k}
            onClick={() => onChange({ ...value, period: k })}>{label}</button>
        ))}
      </div>
      {value.period === "custom" && (
        <div className="row small">
          <label className="row">From <input type="date" value={value.start ?? ""} onChange={(e) => onChange({ ...value, start: e.target.value })} /></label>
          <label className="row">to <input type="date" value={value.end ?? ""} onChange={(e) => onChange({ ...value, end: e.target.value })} /></label>
        </div>
      )}
    </div>
  );
}

const STATE_LABEL: Record<string, string> = { ok: "OK", stale: "Stale", error: "Problem", unknown: "Unknown" };

function HealthDot({ label, item, detail }: { label: string; item: HealthItem; detail?: string }) {
  return (
    <div className={`net-health h-${item.state}`} title={item.error ?? undefined}>
      <span className="dot" aria-hidden="true" />
      <span className="grow">
        <span className="small">{label}</span><br />
        <strong className="small">{STATE_LABEL[item.state]}</strong>
        <span className="muted small"> · {detail ?? (item.at ? ago(item.at) : "no data")}</span>
      </span>
    </div>
  );
}

export function HealthStrip({ h }: { h: Health }) {
  return (
    <div className="net-health-strip" role="list" aria-label="Data collection health">
      <HealthDot label="WAN collection" item={h.wan_collection} />
      <HealthDot label="Device collection" item={h.device_collection} />
      <HealthDot label="Archive database" item={h.archive} detail={h.archive.state === "ok" ? `readable${h.archive.read_mode === "immutable" ? " (immutable)" : ""}` : `${ARCHIVE_REASON[h.archive.reason ?? "unknown"] ?? "Unavailable"}: ${h.archive.error ?? "not read yet"}`} />
      <HealthDot label="PostgreSQL sync" item={h.sync} detail={h.sync.state === "error" ? h.sync.error ?? "failing" : undefined} />
      <HealthDot label="Last import" item={h.last_import} />
      <HealthDot label="Latest traffic interval" item={h.latest_interval} detail={h.latest_interval.at ? fmtTime(h.latest_interval.at) : "none yet"} />
    </div>
  );
}

// ---- overview ----------------------------------------------------------------------------------
/** One line about data collection; the six indicators open on click. Loud only when something is wrong. */
function MonitoringHealth({ o }: { o: Overview }) {
  const [open, setOpen] = useState(false);
  const sum = o.health_summary;
  const text = sum.state === "ok" ? "Monitoring healthy" : sum.state === "unknown" ? "Monitoring not started"
    : `Monitoring: ${sum.problems.map((p) => p.name.toLowerCase()).join(", ")} ${sum.problems.length === 1 ? "needs" : "need"} attention`;
  return (
    <div className={`net-monitor m-${sum.state}`}>
      {sum.state !== "ok" && sum.state !== "unknown" && (
        <p className={`${sum.state === "error" ? "error" : "notice"} small`} role="status">
          ⚠ {sum.problems.map((p) => `${p.name}: ${p.detail ?? STATE_LABEL[p.state] ?? p.state}`).join(" · ")}.{" "}
          {o.health.archive.state === "error" ? "History stays visible; new usage appears once the archive is readable again." : ""}
        </p>
      )}
      <button type="button" className="net-monitor-btn small" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span className="dot" aria-hidden="true" /> {text} · last import {ago(o.health.last_import.at)} {open ? "▴" : "▾"}
      </button>
      {open && <HealthStrip h={o.health} />}
    </div>
  );
}

export function UsageOverview() {
  const q = useOverview();
  const o = q.data;
  if (!o) return <div className="tile"><p className="muted">{q.isLoading ? "Loading…" : "Usage tracking is not available."}</p></div>;
  if (!o.has_data) {
    return (
      <div className="tile">
        <h3>USAGE TRACKING</h3>
        <p className="muted small">Nothing imported from the network archive yet. Once the archive database is mounted into RV Command Center
          (see docs/NETWORK-USAGE.md), Starlink and Cellular consumption, device usage and plans appear here within a minute.</p>
      </div>
    );
  }
  const liveEnd = new Date(o.live.to).getTime();
  const liveStart = new Date(o.live.from).getTime();
  const liveLines = (idx: 1 | 2) => PROVIDERS.map((p) => ({ key: p, name: o.providers[p].name, color: PROVIDER_COLOR[p],
    points: (o.live.series[p] ?? []).map((r) => [r[0], r[idx]] as [number, number]) }));
  const liveMax = (idx: 1 | 2) => Math.max(1, ...PROVIDERS.flatMap((p) => (o.live.series[p] ?? []).map((r) => r[idx]))) * 1.15;
  return (
    <>
      <MonitoringHealth o={o} />
      <div className="net-ov">
        <div className="tile net-ov-main">
          <h3>INTERNET NOW</h3>
          <div className="net-big">{o.active_wan ?? "—"}</div>
          <div className="muted small">{o.failover_active ? "Backup connection in use" : o.active_wan ? "Connection in use" : "No live router status"}
            {o.connection.uptime_s != null && <> · for {duration(o.connection.uptime_s)}</>}</div>
          <dl className="net-facts">
            <dt>Speed now</dt><dd>↓ {mbps(o.speed.down_mbps)} · ↑ {mbps(o.speed.up_mbps)}</dd>
            <dt>Today</dt><dd><strong>{bytes(o.today_total)}</strong> <span className="muted small">Starlink + Cellular</span></dd>
            <dt>Billing cycles</dt><dd>{gbText(o.cycle_total_gb)} <span className="muted small">combined</span></dd>
            <dt>Connected devices</dt><dd>{o.connected.count ?? "—"}{o.connected.recent ? <span className="muted small"> · {o.connected.recent} recently active</span> : null}
              <span className="muted small"> ({o.connected.source === "router" ? "router" : "from traffic"})</span></dd>
            <dt>Router uptime</dt><dd>{duration(o.router_uptime_s)}</dd>
          </dl>
        </div>
        {PROVIDERS.map((p) => <ProviderTile key={p} p={p} o={o.providers[p]} />)}
      </div>
      <div className="pt-charts">
        <div className="tile"><LineChart label="Download, last 15 minutes (Mbps)" series={liveLines(1)} start={liveStart} end={liveEnd}
          yMin={0} yMax={liveMax(1)} format={(v) => v.toFixed(v >= 10 ? 0 : 1)} gapMs={150_000} height={150} /></div>
        <div className="tile"><LineChart label="Upload, last 15 minutes (Mbps)" series={liveLines(2)} start={liveStart} end={liveEnd}
          yMin={0} yMax={liveMax(2)} format={(v) => v.toFixed(v >= 10 ? 0 : 1)} gapMs={150_000} height={150} /></div>
      </div>
      <div className="net-ov net-ov-3">
        <div className="tile">
          <HBars label="Top devices today (estimated)" rows={o.top_devices.map((d) => ({
            key: String(d.id ?? d.name), name: `${deviceEmoji(d.icon, d.category)} ${d.name}`, value: d.total_bytes }))} />
          <a className="small" href="?tab=devices">All devices ›</a>
        </div>
        <div className="tile">
          <h3>THIS STAY</h3>
          {o.current_stay && o.current_stay.started ? (
            <>
              <div className="net-big">{bytes(o.current_stay.combined ?? 0)}</div>
              <div className="muted small">{o.current_stay.name} · since {fmtTime(o.current_stay.from, o.tz)}</div>
              <dl className="net-facts small">
                {PROVIDERS.map((p) => <Fragment key={p}><dt>{o.providers[p].name}</dt><dd>{bytes(o.current_stay?.[p]?.total ?? 0)}</dd></Fragment>)}
                <dt>Per day</dt><dd>{bytes(o.current_stay.daily_avg ?? 0)}</dd>
              </dl>
            </>
          ) : <p className="muted small">No current stay. Add one under Stays to see its internet use here.</p>}
        </div>
        <div className="tile">
          <h3>RECENT CONNECTION CHANGES</h3>
          {o.recent_changes.length === 0 ? <p className="muted small">No changes in the last 7 days{o.connection.observed_since ? `, watched since ${fmtTime(o.connection.observed_since, o.tz)}` : ""}.</p> : (
            <ul className="net-changes small">
              {o.recent_changes.map((c) => (
                <li key={c.id}><strong>{c.from ?? "—"} → {c.to ?? "none"}</strong> <span className="muted">{ago(c.at)}</span><br />
                  <span className={`net-kind k-${c.kind}`}>{KIND_LABEL[c.kind]}</span> {c.reason}</li>
              ))}
            </ul>
          )}
          <a className="small" href="?tab=connections">Connection history ›</a>
        </div>
      </div>
      {o.info.length > 0 && (
        <p className="muted small">
          Informational, not internet use: {o.info.map((i) => `${i.name} ${bytes(i.today_down + i.today_up)} today`).join(" · ")}.
        </p>
      )}
    </>
  );
}

function ProviderTile({ p, o }: { p: Provider; o: import("./tracking").ProviderOverview }) {
  const state = o.link ? (o.link.in_use ? "In use" : o.link.state === "up" ? "Standby" : o.link.state === "down" ? "Down" : o.link.state)
    : o.state === "up" ? "Interface up" : o.state ?? "Not seen";
  const c = o.cycle;
  return (
    <div className="tile net-prov">
      <h3><i className="net-swatch" style={{ background: PROVIDER_COLOR[p] }} />{o.name.toUpperCase()}</h3>
      <div className="row"><strong className="grow">{state}</strong>
        {o.link?.latency_ms != null && <span className="muted small">{o.link.latency_ms} ms</span>}
        {o.link?.signal_dbm != null && <span className="muted small">{o.link.signal_dbm} dBm</span>}
      </div>
      <dl className="net-facts">
        <dt>Now</dt><dd>↓ {mbps(o.down_mbps)} · ↑ {mbps(o.up_mbps)}</dd>
        <dt>Today</dt><dd><strong>{bytes(o.today_total)}</strong> <span className="muted small">↓ {bytes(o.today_down)} · ↑ {bytes(o.today_up)}</span></dd>
        <dt>This cycle</dt><dd>{gbText(c.used_gb)}{!c.unlimited && c.allowance_gb ? ` of ${gbText(c.allowance_gb)}` : c.unlimited ? " · unlimited" : ""}</dd>
      </dl>
      {c.pct !== null && <PlanBar pct={c.pct} />}
      <div className="muted small">Cycle {c.cycle_start} to {c.cycle_end} · {Math.ceil(c.days_remaining)} days left</div>
    </div>
  );
}

function PlanBar({ pct }: { pct: number }) {
  return (
    <div className={`net-limit ${pct >= 100 ? "over" : pct >= 80 ? "near" : ""}`} title={`${pct}% of the plan`} role="meter"
      aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100} aria-label="Plan used">
      <i style={{ width: `${Math.min(100, pct)}%` }} />
    </div>
  );
}

// ---- history -----------------------------------------------------------------------------------
export function UsageHistory() {
  const [sel, setSel] = useState<PeriodSel>({ period: "30d" });
  const [table, setTable] = useState(false);
  const q = useHistory(sel);
  const h = q.data;
  const series = PROVIDERS.map((p) => ({ key: p, name: h?.names[p] ?? p, color: PROVIDER_COLOR[p] }));
  const tp = h?.throughput;
  const start = h ? (h.period.start_at ? new Date(h.period.start_at).getTime() : new Date(`${h.period.start}T00:00:00`).getTime()) : 0;
  const end = h ? Math.min(Date.now(), h.period.end_at ? new Date(h.period.end_at).getTime() : new Date(`${h.period.end}T23:59:59`).getTime()) : 0;
  const daily = h?.resolution === "1 day";
  const bucketLabel = (d: { date: string; start: string }) => daily ? d.date
    : new Date(d.start).toLocaleTimeString([], { hour: "numeric", minute: "2-digit", timeZone: h?.tz });
  const lines = (idx: 1 | 2) => PROVIDERS.map((p) => ({ key: p, name: h?.names[p] ?? p, color: PROVIDER_COLOR[p],
    points: (tp?.series[p] ?? []).map((r) => [r[0], r[idx]] as [number, number]) }));
  const maxOf = (idx: 1 | 2) => Math.max(1, ...PROVIDERS.flatMap((p) => (tp?.series[p] ?? []).map((r) => r[idx]))) * 1.1;
  return (
    <>
      <div className="row net-toolbar">
        <PeriodPicker value={sel} onChange={setSel} />
        <span className="grow" />
        <a className="button-link" href={exportUrl("history", sel)} download>Export CSV</a>
      </div>
      {!h ? <div className="tile"><p className="muted">{q.isLoading ? "Loading…" : q.error ? String(q.error) : "Pick a period."}</p></div> : (
        <>
          <div className="net-ov">
            {PROVIDERS.map((p) => (
              <div key={p} className="tile net-prov">
                <h3><i className="net-swatch" style={{ background: PROVIDER_COLOR[p] }} />{h.names[p].toUpperCase()}</h3>
                <div className="net-big">{bytes(h.totals[p].total)}</div>
                <div className="muted small">↓ {bytes(h.totals[p].down)} · ↑ {bytes(h.totals[p].up)}</div>
              </div>
            ))}
            <div className="tile net-prov">
              <h3>COMBINED</h3>
              <div className="net-big">{bytes(h.combined.total)}</div>
              <div className="muted small">↓ {bytes(h.combined.down)} · ↑ {bytes(h.combined.up)} · {h.period.label}{h.period.start_at ? "" : `, ${h.period.start} to ${h.period.end}`}</div>
            </div>
          </div>
          <p className="muted small">
            Internet use measured on the router's Starlink and Cellular interfaces. Device numbers (Devices tab) are separate estimates and are not added here.
            {" "}Monitored {h.coverage_pct}% of this period{h.partial ? " (partial: " + (h.monitoring_start && new Date(h.monitoring_start).getTime() > start
              ? `monitoring began ${fmtTime(h.monitoring_start, h.tz)}` : "gaps in collection") + "). Hatched bars had no monitoring, which is not the same as no use." : "."}
          </p>
          <div className="tile">
            <HBars label="Provider comparison" rows={PROVIDERS.map((p) => ({
              key: p, name: h.names[p], value: h.totals[p].total, color: PROVIDER_COLOR[p],
              note: h.combined.total ? `${Math.round((100 * h.totals[p].total) / h.combined.total)}%` : undefined }))} />
          </div>
          <div className="tile">
            <StackedDays label={daily ? "Data used per day" : `Data used per ${h.resolution}`} series={series}
              tickLabel={daily ? undefined : (iso) => new Date(iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit", timeZone: h.tz })}
              days={h.days.map((d) => ({ date: daily ? d.date : d.start, missing: d.missing || d.coverage_pct === 0,
                coverage: d.coverage_pct, values: { starlink: d.starlink.total, cellular: d.cellular.total } }))} />
            <div className="row small"><button type="button" onClick={() => setTable(!table)} aria-expanded={table}>{table ? "Hide table" : "Show as table"}</button></div>
            {table && (
              <table className="pt-table net-usage">
                <thead><tr><th>{daily ? "Day" : "From"}</th>{PROVIDERS.map((p) => <th key={p}>{h.names[p]} ↓ / ↑</th>)}<th>Combined</th><th>Monitored</th></tr></thead>
                <tbody>
                  {h.days.map((d) => (
                    <tr key={d.start} className={d.coverage_pct === 0 ? "muted" : undefined}><td>{bucketLabel(d)}</td>
                      {d.coverage_pct === 0 && d.combined === 0
                        ? <td colSpan={PROVIDERS.length + 1}>not monitored</td>
                        : <>{PROVIDERS.map((p) => <td key={p}>{bytes(d[p].down)} / {bytes(d[p].up)}</td>)}
                          <td><strong>{bytes(d.combined)}</strong></td></>}
                      <td>{d.coverage_pct}%</td></tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
          <div className="pt-charts">
            <div className="tile"><LineChart label={`Download speed (Mbps, ${tp?.resolution ?? ""} averages)`} series={lines(1)} start={start} end={end}
              yMin={0} yMax={maxOf(1)} format={(v) => v.toFixed(v >= 10 ? 0 : 1)} gapMs={tp?.resolution === "5 min" ? 15 * 60_000 : 3 * 3600_000} /></div>
            <div className="tile"><LineChart label={`Upload speed (Mbps, ${tp?.resolution ?? ""} averages)`} series={lines(2)} start={start} end={end}
              yMin={0} yMax={maxOf(2)} format={(v) => v.toFixed(v >= 10 ? 0 : 1)} gapMs={tp?.resolution === "5 min" ? 15 * 60_000 : 3 * 3600_000} /></div>
          </div>
          {h.info.length > 0 && (
            <p className="muted small">Not counted as internet use: {h.info.map((i) => `${i.name} ${bytes(i.down + i.up)}`).join(" · ")}.</p>
          )}
        </>
      )}
    </>
  );
}

// ---- devices -----------------------------------------------------------------------------------
type SortKey = "name" | "ip" | "download_bytes" | "upload_bytes" | "total_bytes" | "last_activity_at";
type GroupBy = "device" | "owner" | "category" | "group";
type StatusFilter = "all" | Presence | "used";

export function DeviceUsage({ canEdit }: { canEdit: boolean }) {
  const [sel, setSel] = useState<PeriodSel>({ period: "today" });
  const [hidden, setHidden] = useState(false);
  const [q, setQ] = useState("");
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({ key: "total_bytes", desc: true });
  const [open, setOpen] = useState<number | null>(null);
  const [by, setBy] = useState<GroupBy>("device");
  const [filter, setFilter] = useState<StatusFilter>("all");
  const [hideZero, setHideZero] = useState(false);
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({});
  const [groupFilter, setGroupFilter] = useState("");
  const [editing, setEditing] = useState<number | null>(null);
  const data = useDevices(sel, hidden);
  const d = data.data;
  const rows = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const list = (d?.devices ?? []).filter((r) => (!needle || [r.name, r.hostname, r.ip, r.mac, r.category, r.owner, r.group, r.vendor, r.notes]
      .some((v) => (v ?? "").toLowerCase().includes(needle)))
      && (filter === "all" || (filter === "used" ? r.total_bytes > 0 : r.status === filter))
      && (!hideZero || r.total_bytes > 0)
      && (!groupFilter || (groupFilter === UNGROUPED ? !r.group : r.group === groupFilter)));
    const dir = sort.desc ? -1 : 1;
    return [...list].sort((a, b) => {
      const av = a[sort.key] ?? "", bv = b[sort.key] ?? "";
      if (sort.key === "ip") return dir * ipNum(a.ip).localeCompare(ipNum(b.ip));
      return (typeof av === "number" && typeof bv === "number" ? av - bv : String(av).localeCompare(String(bv))) * dir;
    });
  }, [d, q, sort, filter, hideZero, groupFilter]);
  const groups = useMemo(() => {
    if (by === "device") return null;
    const key = (r: DeviceRow) => (by === "owner" ? r.owner : by === "category" ? r.category : r.group) ?? "";
    const m = new Map<string, DeviceRow[]>();
    rows.forEach((r) => m.set(key(r), [...(m.get(key(r)) ?? []), r]));
    const none = by === "owner" ? "No owner" : by === "category" ? "No category" : UNGROUPED;
    return [...m.entries()].map(([k, list]) => ({
      key: k, name: k || none, list, down: list.reduce((a, r) => a + r.download_bytes, 0), up: list.reduce((a, r) => a + r.upload_bytes, 0),
      total: list.reduce((a, r) => a + r.total_bytes, 0), online: list.filter((r) => r.status === "online").length,
    })).sort((x, y) => y.total - x.total || x.name.localeCompare(y.name));
  }, [rows, by]);
  const th = (key: SortKey, label: string) => (
    <th aria-sort={sort.key === key ? (sort.desc ? "descending" : "ascending") : "none"}>
      <button type="button" className="net-sort" onClick={() => setSort({ key, desc: sort.key === key ? !sort.desc : key !== "name" && key !== "ip" })}>
        {label}{sort.key === key ? (sort.desc ? " ▼" : " ▲") : ""}
      </button>
    </th>
  );
  if (open !== null) return <DeviceDetailView id={open} sel={sel} canEdit={canEdit} people={d?.people ?? []} categories={d?.categories ?? []}
    groups={d?.groups ?? []} others={(d?.devices ?? []).filter((x) => x.id && x.id !== open)} onClose={() => setOpen(null)} />;
  const tracked = d?.tracked_bytes ?? 0;
  const row = (r: DeviceRow, indent = false) => (
    <tr key={r.key} className={r.hidden ? "muted" : ""}>
      <td className={indent ? "net-indent" : undefined}>
        {r.id ? <button type="button" className="net-devname" onClick={() => setOpen(r.id)}>
          <span aria-hidden="true">{deviceEmoji(r.icon, r.category)}</span> {r.name}</button>
          : <span><span aria-hidden="true">❔</span> {r.name}</span>}
        <div className="muted small">{[r.vendor ?? (r.randomized_mac ? "Private (randomized) MAC" : null), r.category, r.owner, r.group].filter(Boolean).join(" · ")}</div>
      </td>
      <td className="nowrap">{r.ip ?? "—"}</td>
      <td className="small nowrap"><code>{r.mac ?? "—"}</code>{r.macs.length > 1 && <span className="muted"> +{r.macs.length - 1}</span>}</td>
      <td><StatusChip s={r.status} title={r.status_reason} /></td>
      <td className="nowrap">{bytes(r.download_bytes)}</td>
      <td className="nowrap">{bytes(r.upload_bytes)}</td>
      <td className="nowrap"><strong>{bytes(r.total_bytes)}</strong></td>
      <td className="nowrap">{r.pct}%</td>
      <td className="small">{r.last_activity_at ? ago(r.last_activity_at) : "none recorded"}
        <div className="muted">seen {r.last_identity_at ? ago(r.last_identity_at) : "—"}</div></td>
      {canEdit && <td className="nowrap">{r.id ? <button type="button" className="small nowrap" aria-expanded={editing === r.id}
        onClick={() => setEditing(editing === r.id ? null : r.id)}>Edit</button> : null}</td>}
    </tr>
  );
  const rowWithEdit = (r: DeviceRow, indent = false) => (
    <Fragment key={r.key}>
      {row(r, indent)}
      {editing !== null && r.id === editing && (
        <tr className="net-edit-row"><td colSpan={canEdit ? 10 : 9}>
          <QuickEdit r={r} groups={d?.groups ?? []} onDone={() => setEditing(null)} />
        </td></tr>
      )}
    </Fragment>
  );
  const FILTERS: [StatusFilter, string][] = [["all", "All"], ["online", "Online"], ["recent", "Recently active"], ["offline", "Offline"],
    ["unknown", "Unknown"], ["used", "With usage"]];
  return (
    <>
      <div className="row net-toolbar">
        <PeriodPicker value={sel} onChange={setSel} />
        <span className="grow" />
        <a className="button-link" href={exportUrl("devices", sel)} download>Export CSV</a>
      </div>
      {!d ? <div className="tile"><p className="muted">{data.isLoading ? "Loading…" : data.error ? String(data.error) : "No device data."}</p></div> : (
        <>
          <div className="tile">
            <HBars label="Top consumers (estimated)" onPick={(k) => { const r = d.devices.find((x) => x.key === k); if (r?.id) setOpen(r.id); }}
              rows={d.devices.filter((x) => x.total_bytes > 0).slice(0, 8).map((x) => ({ key: x.key, name: x.name, value: x.total_bytes, note: `${x.pct}%` }))} />
          </div>
          <div className="tile">
            <div className="row net-dev-filters">
              <input type="search" placeholder="Search name, IP, MAC, vendor, owner…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search devices" className="grow" />
              <label className="row small">Group by
                <select value={by} onChange={(e) => setBy(e.target.value as GroupBy)}>
                  <option value="device">Device</option><option value="owner">Owner</option><option value="category">Category</option><option value="group">Group</option>
                </select></label>
              <label className="row small">Group
                <select value={groupFilter} onChange={(e) => setGroupFilter(e.target.value)} aria-label="Filter by group">
                  <option value="">All groups</option>
                  {(d.groups ?? []).map((g) => <option key={g} value={g}>{g}</option>)}
                  <option value={UNGROUPED}>{UNGROUPED}</option>
                </select></label>
              <label className="check"><input type="checkbox" role="switch" checked={hideZero} onChange={(e) => setHideZero(e.target.checked)} /> Hide zero usage</label>
              <label className="check"><input type="checkbox" role="switch" checked={hidden} onChange={(e) => setHidden(e.target.checked)} /> Show hidden ({d.hidden_count})</label>
            </div>
            <div className="seg net-seg small" role="group" aria-label="Filter by status">
              {FILTERS.map(([k, label]) => (
                <button key={k} type="button" className={filter === k ? "primary" : ""} aria-pressed={filter === k} onClick={() => setFilter(k)}>
                  {label}{k !== "all" && k !== "used" ? ` (${d.status_counts?.[k] ?? 0})` : ""}</button>
              ))}
            </div>
            <div className="net-table-wrap">
              <table className="pt-table net-usage net-devices">
                <thead><tr>{th("name", by === "device" ? "Device" : "Group / device")}{th("ip", "IP")}<th>MAC</th><th>Status</th>{th("download_bytes", "Download")}
                  {th("upload_bytes", "Upload")}{th("total_bytes", "Total")}<th>Share</th>{th("last_activity_at", "Last activity")}{canEdit && <th><span className="sr-only">Edit</span></th>}</tr></thead>
                <tbody>
                  {groups === null ? rows.map((r) => rowWithEdit(r)) : groups.map((g) => (
                    <Fragment key={g.key || "_none"}>
                      <tr className="net-group-row">
                        <td colSpan={4}>
                          <button type="button" className="net-devname" aria-expanded={!collapsed[g.key]}
                            onClick={() => setCollapsed({ ...collapsed, [g.key]: !collapsed[g.key] })}>
                            {collapsed[g.key] ? "▸" : "▾"} <strong>{g.name}</strong></button>
                          <span className="muted small"> {g.list.length} device{g.list.length === 1 ? "" : "s"} · {g.online} online</span>
                        </td>
                        <td>{bytes(g.down)}</td><td>{bytes(g.up)}</td><td><strong>{bytes(g.total)}</strong></td>
                        <td>{tracked ? Math.round((1000 * g.total) / tracked) / 10 : 0}%</td><td />{canEdit && <td />}
                      </tr>
                      {!collapsed[g.key] && g.list.map((r) => rowWithEdit(r, true))}
                    </Fragment>
                  ))}
                  {rows.length === 0 && <tr><td colSpan={canEdit ? 10 : 9} className="muted">No devices match.</td></tr>}
                </tbody>
              </table>
            </div>
            <p className="muted small">{d.estimate_note} Tracked device traffic this period: {bytes(d.tracked_bytes)}.
              {" "}Status: Online = reachable in the router's neighbor table in the last 150 seconds (or listed by the router's client list).
              Recently active = traffic in the last 7 minutes without live reachability. Offline = the router failed to reach it.
              Unknown = not enough current evidence (a STALE neighbor entry alone isn't offline). "Seen" is the last identity observation, which doesn't count as activity.</p>
          </div>
        </>
      )}
    </>
  );
}

const UNGROUPED = "Ungrouped";

/** Alias, group and notes, edited in place in the device list. */
function QuickEdit({ r, groups, onDone }: { r: DeviceRow; groups: string[]; onDone: () => void }) {
  const [alias, setAlias] = useState(r.custom_name ?? "");
  const [group, setGroup] = useState(r.group ?? "");
  const [notes, setNotes] = useState(r.notes ?? "");
  const [msg, setMsg] = useState<string | null>(null);
  const save = useUsageMutation((body: Record<string, unknown>) => editDevice(r.id!, body), (text, ok) => { if (ok) onDone(); else setMsg(text); });
  const listId = `net-qe-groups-${r.id}`;
  return (
    <form className="net-quick-edit" onSubmit={(e) => { e.preventDefault(); save.mutate({ name: alias, group, notes }); }}>
      <label className="field"><span>Alias</span>
        <input value={alias} maxLength={80} placeholder={r.hostname ?? r.mac ?? ""} onChange={(e) => setAlias(e.target.value)} autoFocus /></label>
      <label className="field"><span>Group</span>
        <input value={group} maxLength={60} list={listId} placeholder={UNGROUPED} onChange={(e) => setGroup(e.target.value)} />
        <datalist id={listId}>{[...groups, UNGROUPED].map((g) => <option key={g} value={g} />)}</datalist></label>
      <label className="field net-qe-notes"><span>Notes</span><textarea rows={1} maxLength={2000} value={notes} onChange={(e) => setNotes(e.target.value)} /></label>
      <div className="row">
        <button type="submit" className="primary" disabled={save.isPending}>{save.isPending ? "Saving…" : "Save"}</button>
        <button type="button" onClick={onDone}>Cancel</button>
      </div>
      <p className="muted small net-qe-host">Hostname: {r.hostname ?? "unknown"}{r.mac ? ` · ${r.mac}` : ""}. Leave the alias empty to use the hostname.</p>
      {msg && <p className="small error" role="status">{msg}</p>}
    </form>
  );
}

const ipNum = (ip: string | null) => (ip ?? "").split(".").map((p) => p.padStart(3, "0")).join(".");

function StatusChip({ s, title }: { s: Presence; title?: string }) {
  return <span className={`badge net-st-${s}`} title={title}>{PRESENCE_LABEL[s] ?? s}</span>;
}

function DeviceDetailView({ id, sel: initial, canEdit, people, categories, groups, others, onClose }: {
  id: number; sel: PeriodSel; canEdit: boolean; people: { id: string; name: string }[]; categories: string[]; groups: string[];
  others: DeviceRow[]; onClose: () => void;
}) {
  const [sel, setSel] = useState<PeriodSel>(initial.period === "today" ? { period: "30d" } : initial);
  const q = useDevice(id, sel);
  const d = q.data;
  const [msg, setMsg] = useState<{ text: string; ok: boolean } | null>(null);
  const [draft, setDraft] = useState<Record<string, unknown> | null>(null);
  const [mergeTarget, setMergeTarget] = useState("");
  const save = useUsageMutation((body: Record<string, unknown>) => editDevice(id, body), (text, ok) => { setMsg({ text, ok }); if (ok) setDraft(null); });
  const merge = useUsageMutation((into: number) => mergeDevice(id, into), (text, ok) => { setMsg({ text: ok ? "Merged." : text, ok }); if (ok) onClose(); });
  const unmerge = useUsageMutation((other: number) => unmergeDevice(other), (text, ok) => setMsg({ text: ok ? "Separated again." : text, ok }));
  if (!d) return <div className="tile"><button type="button" onClick={onClose}>← Devices</button><p className="muted">{q.isLoading ? "Loading…" : "Device not found."}</p></div>;
  const dev = d.device;
  const f = draft ?? { name: dev.custom_name ?? "", icon: dev.icon ?? "", category: dev.category ?? "", owner_id: dev.owner_id ?? "", group: dev.group ?? "", hidden: dev.hidden, notes: dev.notes };
  const set = (k: string, v: unknown) => setDraft({ ...f, [k]: v });
  return (
    <>
      <div className="row net-toolbar">
        <button type="button" onClick={onClose}>← Devices</button>
        <h2 className="grow net-devtitle"><span aria-hidden="true">{deviceEmoji(dev.icon, dev.category)}</span> {dev.name}</h2>
        <StatusChip s={dev.status} title={dev.status_reason} />
      </div>
      <div className="row net-toolbar">
        <PeriodPicker value={sel} onChange={setSel} options={PERIODS.filter(([k]) => k !== "today")} />
        <span className="grow" />
        <a className="button-link" href={deviceExportUrl(id, sel)} download>Export CSV</a>
      </div>
      <div className="net-ov">
        <div className="tile net-prov"><h3>TOTAL</h3><div className="net-big">{bytes(d.total_bytes)}</div>
          <div className="muted small">↓ {bytes(d.download_bytes)} · ↑ {bytes(d.upload_bytes)}</div></div>
        <div className="tile net-prov"><h3>DAILY AVERAGE</h3><div className="net-big">{bytes(d.daily_avg_bytes)}</div>
          <div className="muted small">{bytes(d.active_day_avg_bytes)} on days it was used</div></div>
        <div className="tile net-prov"><h3>DEVICE</h3>
          <dl className="net-facts small">
            <dt>IP</dt><dd>{dev.ip ?? "—"}</dd><dt>MAC</dt><dd><code>{dev.mac ?? "—"}</code></dd>
            <dt>Vendor</dt><dd>{dev.vendor ?? (dev.randomized_mac ? "Private (randomized) address: no vendor, may change" : "unknown")}</dd>
            <dt>Hostname</dt><dd>{dev.hostname ?? "unknown"}{dev.router_name ? ` · router: ${dev.router_name}` : ""}</dd>
            <dt>Status</dt><dd>{dev.status_label} <span className="muted">({dev.status_reason})</span></dd>
            <dt>Last network activity</dt><dd>{dev.last_activity_at ? `${fmtTime(dev.last_activity_at)} (${ago(dev.last_activity_at)})` : "none recorded"}</dd>
            <dt>Last identity seen</dt><dd>{dev.last_identity_at ? `${fmtTime(dev.last_identity_at)} (${ago(dev.last_identity_at)})` : "—"} <span className="muted">lease / neighbor entry</span></dd>
            {dev.router_seen_at && <><dt>Router last listed it</dt><dd>{ago(dev.router_seen_at)}</dd></>}
            <dt>First seen</dt><dd>{fmtTime(dev.first_seen)}</dd>
          </dl></div>
      </div>
      <div className="tile">
        <StackedDays label="Estimated usage per day" series={[{ key: "down", name: "Download", color: "var(--net-starlink)" }, { key: "up", name: "Upload", color: "var(--net-cellular)" }]}
          days={d.days.map((x) => ({ date: x.date, values: { down: x.download_bytes, up: x.upload_bytes } }))} />
      </div>
      {canEdit && (
        <div className="tile">
          <h3>DEVICE INFORMATION</h3>
          <div className="grid">
            <label className="field"><span>Alias</span><input value={String(f.name)} placeholder={dev.hostname ?? dev.mac ?? ""} onChange={(e) => set("name", e.target.value)} /></label>
            <label className="field"><span>Category</span>
              <select value={String(f.category)} onChange={(e) => set("category", e.target.value)}>
                <option value="">—</option>{categories.map((c) => <option key={c} value={c}>{c}</option>)}
              </select></label>
            <label className="field"><span>Icon</span>
              <select value={String(f.icon)} onChange={(e) => set("icon", e.target.value)}>
                <option value="">From category</option>{DEVICE_ICONS.map(([k, e]) => <option key={k} value={k}>{e} {k}</option>)}
              </select></label>
            <label className="field"><span>Family member</span>
              <select value={String(f.owner_id)} onChange={(e) => set("owner_id", e.target.value)}>
                <option value="">Nobody in particular</option>{people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </select></label>
            <label className="field"><span>Group</span><input value={String(f.group)} placeholder={UNGROUPED} list="net-groups" onChange={(e) => set("group", e.target.value)} />
              <datalist id="net-groups">{[...groups, UNGROUPED].map((g) => <option key={g} value={g} />)}</datalist></label>
            <label className="check"><input type="checkbox" role="switch" checked={!!f.hidden} onChange={(e) => set("hidden", e.target.checked)} /> Hide from the default list</label>
          </div>
          <label className="field"><span>Notes</span><textarea rows={2} value={String(f.notes)} onChange={(e) => set("notes", e.target.value)} /></label>
          <div className="row">
            <button type="button" className="primary" disabled={!draft || save.isPending}
              onClick={() => save.mutate({ ...f, owner_id: f.owner_id || null, category: f.category || null, icon: f.icon || null })}>
              {save.isPending ? "Saving…" : "Save"}</button>
            {draft && <button type="button" onClick={() => setDraft(null)}>Cancel</button>}
          </div>
          <h3 className="net-sub">MERGE</h3>
          <p className="muted small">Phones and tablets can switch to a new private MAC address. Merge the old identity into this one, or this one into another device, to keep one history.</p>
          <div className="row">
            <select value={mergeTarget} onChange={(e) => setMergeTarget(e.target.value)} aria-label="Merge into">
              <option value="">Merge this device into…</option>
              {others.map((o) => <option key={o.id!} value={o.id!}>{o.name} ({o.mac ?? o.ip})</option>)}
            </select>
            <button type="button" disabled={!mergeTarget || merge.isPending} onClick={() => merge.mutate(Number(mergeTarget))}>Merge</button>
          </div>
          {d.merged.length > 0 && (
            <ul className="small">{d.merged.map((m) => (
              <li key={m.id}>Includes {m.name} (<code>{m.mac}</code>) <button type="button" onClick={() => unmerge.mutate(m.id)}>Separate</button></li>
            ))}</ul>
          )}
          {msg && <p className={`small ${msg.ok ? "good" : "error"}`} role="status">{msg.text}</p>}
        </div>
      )}
      <div className="tile">
        <h3>IP HISTORY</h3>
        {d.ip_history.length === 0 ? <p className="muted small">No address history yet.</p> : (
          <table className="pt-table small">
            <thead><tr><th>IP</th><th>MAC</th><th>From</th><th>Until</th><th>Seen by</th></tr></thead>
            <tbody>{d.ip_history.map((h) => (
              <tr key={`${h.ip}-${h.mac}`}><td>{h.ip}</td><td><code>{h.mac}</code></td><td>{fmtTime(h.first_seen)}</td><td>{fmtTime(h.last_seen)}</td><td>{h.source}</td></tr>
            ))}</tbody>
          </table>
        )}
      </div>
    </>
  );
}

// ---- plans -------------------------------------------------------------------------------------
export function DataPlans({ admin }: { admin: boolean }) {
  const q = usePlans();
  const [editing, setEditing] = useState<Provider | null>(null);
  if (!q.data) return <div className="tile"><p className="muted">{q.isLoading ? "Loading…" : "Plans unavailable."}</p></div>;
  return (
    <div className="net-plans">
      {q.data.plans.map((p) => editing === p.provider
        ? <PlanForm key={p.provider} p={p} onDone={() => setEditing(null)} />
        : <PlanCard key={p.provider} p={p} admin={admin} onEdit={() => setEditing(p.provider)} />)}
    </div>
  );
}

function PlanCard({ p, admin, onEdit }: { p: Plan; admin: boolean; onEdit: () => void }) {
  const limited = !p.unlimited && !!p.allowance_gb;
  const money = (v: number | null) => (v == null ? "—" : `$${v.toFixed(2)}`);
  return (
    <div className="tile net-plan">
      <div className="row"><h3 className="grow"><i className="net-swatch" style={{ background: PROVIDER_COLOR[p.provider] }} />{p.display_name.toUpperCase()}</h3>
        {admin && <button type="button" onClick={onEdit}>Edit plan</button>}</div>
      <div className="net-big">{gbText(p.used_gb)}<span className="muted small"> {limited ? `of ${gbText(p.allowance_gb)}` : p.unlimited ? "· unlimited plan" : "· no allowance set"}</span></div>
      {p.offset_gb > 0 && <div className="muted small">{gbText(p.measured_gb)} measured + {gbText(p.offset_gb)} entered as used before monitoring began</div>}
      {p.pct !== null && <PlanBar pct={p.pct} />}
      {(p.partial || p.insufficient_history) && (
        <p className="notice small">
          {p.insufficient_history
            ? `Not enough history yet: ${p.monitored_hours} of the 24 monitored hours needed for averages and a projection.`
            : "Partial billing period:"}{" "}
          Monitoring of this cycle began {fmtTime(p.monitoring_start, p.billing_tz_effective)}, {p.coverage_pct}% of the cycle so far is covered.
          {p.initial_used_gb == null && p.partial ? " Enter what the provider already counted (Edit plan) to include it." : ""}
        </p>
      )}
      <dl className="net-facts">
        {limited && <><dt>Remaining</dt><dd>{gbText(Math.max(0, p.remaining_gb ?? 0))}{(p.remaining_gb ?? 0) < 0 ? ` (over by ${gbText(-(p.remaining_gb ?? 0))})` : ""}</dd></>}
        {p.pct !== null && <><dt>Used</dt><dd>{p.pct}%</dd></>}
        <dt>Days remaining</dt><dd>{p.days_remaining.toFixed(1)} of {p.days_in_cycle} <span className="muted small">(resets day {p.cycle_day}, next {nextDay(p.cycle_end)}{p.billing_tz ? `, ${p.billing_tz}` : ""})</span></dd>
        <dt>Monitored daily average</dt><dd>{p.daily_avg_gb == null ? <span className="muted">not enough history</span> : gbText(p.daily_avg_gb)}</dd>
        <dt>7-day average</dt><dd>{p.rolling7_avg_gb == null ? <span className="muted">not enough history</span> : `${gbText(p.rolling7_avg_gb)} a day`}</dd>
        <dt>Projected</dt><dd>{p.projected_gb == null ? <span className="muted">after 24 monitored hours</span> : <>{gbText(p.projected_gb)} by {p.cycle_end}</>}
          {p.projected_overage_gb ? <span className="error"> · {gbText(p.projected_overage_gb)} over</span> : null}
          {p.projected_overage_cost ? <span className="error"> (about ${p.projected_overage_cost.toFixed(2)})</span> : null}</dd>
        {limited && <><dt>To stay under</dt><dd>at most {gbText(p.recommended_daily_gb)} a day</dd></>}
        <dt>Peak day</dt><dd>{p.peak_day ? `${gbText(p.peak_day.gb)} on ${p.peak_day.date}` : "—"}</dd>
        <dt>In use</dt><dd>{p.active_pct == null ? <span className="muted">no connection history yet</span> : `${p.active_pct}% of the time (${p.active_hours} h)`}</dd>
        {p.monthly_cost != null && <><dt>Monthly cost</dt><dd>{money(p.monthly_cost)}{p.overage_cost_per_gb ? ` · overage $${p.overage_cost_per_gb}/GB` : ""}</dd>
          <dt>Cost per GB</dt><dd>{money(p.cost_per_gb)} so far{p.projected_cost_per_gb != null ? ` · ${money(p.projected_cost_per_gb)} projected` : ""}</dd></>}
        {p.warn_pcts.length > 0 && limited && <><dt>Alerts at</dt><dd>{p.warn_pcts.map((x) => `${x}%`).join(", ")}{p.daily_alert_gb ? ` · over ${p.daily_alert_gb} GB in a day` : ""}</dd></>}
      </dl>
      <p className="muted small">Counted from the router's {p.interface} interface (WAN counters). {p.overage_note}</p>
    </div>
  );
}

const nextDay = (iso: string) => { const d = new Date(`${iso}T12:00:00`); d.setDate(d.getDate() + 1); return d.toLocaleDateString([], { month: "short", day: "numeric" }); };

function PlanForm({ p, onDone }: { p: Plan; onDone: () => void }) {
  const [f, setF] = useState({
    display_name: p.display_name, cycle_day: String(p.cycle_day), allowance_gb: p.allowance_gb?.toString() ?? "", unlimited: p.unlimited,
    warn_pcts: p.warn_pcts.join(", "), monthly_cost: p.monthly_cost?.toString() ?? "", overage_cost_per_gb: p.overage_cost_per_gb?.toString() ?? "",
    overage_note: p.overage_note, daily_alert_gb: p.daily_alert_gb?.toString() ?? "",
    initial_used_gb: p.initial_used_cycle === p.cycle_start ? p.initial_used_gb?.toString() ?? "" : "", billing_tz: p.billing_tz ?? "",
  });
  const [err, setErr] = useState<string | null>(null);
  const save = useUsageMutation((body: Record<string, unknown>) => savePlan(p.provider, body), (text, ok) => { if (ok) onDone(); else setErr(text); });
  const num = (v: string) => (v.trim() === "" ? null : Number(v));
  const t = (k: keyof typeof f, label: string, extra: Record<string, string> = {}) => (
    <label className="field"><span>{label}</span><input value={String(f[k])} onChange={(e) => setF({ ...f, [k]: e.target.value })} {...extra} /></label>
  );
  return (
    <div className="tile net-plan">
      <h3>EDIT {p.provider.toUpperCase()} PLAN</h3>
      <div className="grid">
        {t("display_name", "Provider name")}
        {t("cycle_day", "Billing cycle resets on day (1–31)", { inputMode: "numeric" })}
        <label className="check"><input type="checkbox" role="switch" checked={f.unlimited} onChange={(e) => setF({ ...f, unlimited: e.target.checked })} /> Unlimited plan</label>
        {!f.unlimited && t("allowance_gb", "Monthly allowance (GB)", { inputMode: "decimal" })}
        {!f.unlimited && t("warn_pcts", "Warn at (% of allowance, comma separated)")}
        {t("daily_alert_gb", "Warn above this many GB in one day (optional)", { inputMode: "decimal" })}
        {t("monthly_cost", "Monthly cost ($, optional)", { inputMode: "decimal" })}
        {t("overage_cost_per_gb", "Overage cost per GB ($, optional)", { inputMode: "decimal" })}
        {t("overage_note", "Note (e.g. speeds reduced after allowance)")}
        {t("initial_used_gb", `Already used this cycle before monitoring (GB, from the provider, cycle from ${p.cycle_start})`, { inputMode: "decimal" })}
        {t("billing_tz", "Billing time zone (IANA name, blank = the RV's time zone)", { placeholder: "e.g. America/Chicago" })}
      </div>
      {err && <p className="error small">{err}</p>}
      <div className="row">
        <button type="button" className="primary" disabled={save.isPending} onClick={() => save.mutate({
          display_name: f.display_name, cycle_day: Number(f.cycle_day), unlimited: f.unlimited,
          allowance_gb: f.unlimited ? null : num(f.allowance_gb),
          warn_pcts: f.warn_pcts.split(",").map((x) => Number(x.trim())).filter((x) => x > 0),
          monthly_cost: num(f.monthly_cost), overage_cost_per_gb: num(f.overage_cost_per_gb), overage_note: f.overage_note,
          daily_alert_gb: num(f.daily_alert_gb), initial_used_gb: num(f.initial_used_gb),
          initial_used_cycle: num(f.initial_used_gb) ? p.cycle_start : null, billing_tz: f.billing_tz.trim(),
        })}>{save.isPending ? "Saving…" : "Save plan"}</button>
        <button type="button" onClick={onDone}>Cancel</button>
      </div>
    </div>
  );
}

// ---- connection history ------------------------------------------------------------------------
export function ConnectionHistory() {
  const [sel, setSel] = useState<PeriodSel>({ period: "30d" });
  const q = useConnections(sel);
  const d = q.data;
  const tz = useOverview().data?.tz;
  return (
    <>
      <div className="row net-toolbar"><PeriodPicker value={sel} onChange={setSel} /></div>
      {!d ? <div className="tile"><p className="muted">{q.isLoading ? "Loading…" : q.error ? String(q.error) : "No history."}</p></div> : (
        <>
          <div className="net-ov">
            {(["starlink", "cellular", "other"] as const).filter((k) => k !== "other" || d.active_share.other).map((k) => (
              <div key={k} className="tile net-prov">
                <h3>{k === "other" ? "OTHER" : k.toUpperCase()} IN USE</h3>
                <div className="net-big">{d.active_share[k] ? `${d.active_share[k].pct}%` : "—"}</div>
                <div className="muted small">{d.active_share[k] ? duration(d.active_share[k].seconds) : "not in use"} in this period</div>
              </div>
            ))}
            <div className="tile net-prov"><h3>CHANGES</h3>
              <div className="net-big">{(d.counts.automatic ?? 0) + (d.counts.manual ?? 0) + (d.counts.unknown ?? 0)}</div>
              <div className="muted small">{d.counts.automatic ?? 0} automatic · {d.counts.manual ?? 0} manual · {d.counts.unknown ?? 0} unknown</div></div>
          </div>
          <div className="tile">
            <h3>CONNECTION CHANGES</h3>
            {d.changes.length === 0 ? <p className="muted small">No changes recorded in this period. Recording starts with this version.</p> : (
              <div className="net-table-wrap">
                <table className="pt-table net-usage">
                  <thead><tr><th>When</th><th>From</th><th>To</th><th>Duration</th><th>Type</th><th>Reason</th><th>Stay</th></tr></thead>
                  <tbody>{d.changes.map((c: ConnectionChange) => (
                    <tr key={c.id}>
                      <td className="small">{fmtTime(c.at, tz)}</td><td>{c.from ?? "—"}</td>
                      <td><strong>{c.to ?? "none"}</strong>{c.carrier ? <span className="muted small"> ({c.carrier})</span> : null}</td>
                      <td>{duration(c.duration_s)}{c.ongoing ? <span className="muted small"> so far</span> : null}</td>
                      <td><span className={`net-kind k-${c.kind}`}>{KIND_LABEL[c.kind]}</span></td>
                      <td className="small">{c.reason || "—"}</td><td className="small">{c.stay?.name ?? "—"}</td>
                    </tr>
                  ))}</tbody>
                </table>
              </div>
            )}
            <p className="muted small">From the router's live status. Manual means the priority order changed (in RVCC, or on the router); automatic means
              the router failed over because a link went down or lost internet, or returned to a higher-priority link.</p>
          </div>
        </>
      )}
    </>
  );
}

// ---- diagnostics -------------------------------------------------------------------------------
type Src = { state: string; last_success_at: string | null; last_error: string | null; last_error_at: string | null; consecutive_failures: number;
  runs: number; imported: number; duplicates: number; malformed: number; stale_skipped: number; missing_intervals: number;
  latest_interval_ts: string | null; last_duration_ms: number | null; meta: Record<string, unknown>; raw?: string | null } | null;

export function UsageDiagnostics() {
  const q = useDiagnostics(true);
  const [msg, setMsg] = useState<{ text: string; ok: boolean } | null>(null);
  const refresh = useUsageMutation(() => refreshArchive(), (text, ok) => setMsg({ text, ok }));
  const d = q.data as (Record<string, unknown> & { wan: Src; devices: Src; archive: Src; sync: Src; health: Health }) | undefined;
  if (!d) return <div className="tile"><p className="muted">{q.isLoading ? "Loading…" : "Diagnostics unavailable."}</p></div>;
  const arcMeta = (d.archive?.meta ?? {}) as Record<string, unknown>;
  const tz = String(d.tz ?? "") || undefined;
  const t = (iso: string | null | undefined) => fmtTime(iso, tz);
  const sm = d.summary as Summary | undefined;
  const zones = (d.zones ?? []) as { from: string; tz: string; source: string }[];
  const reason = d.health.archive.reason ?? "unknown";
  return (
    <>
      <div className="row net-toolbar">
        <button type="button" className="primary" disabled={refresh.isPending} onClick={() => refresh.mutate(undefined)}>{refresh.isPending ? "Importing…" : "Import now"}</button>
        {msg && <span className={`small ${msg.ok ? "good" : "error"}`} role="status">{msg.text}</span>}
      </div>
      <HealthStrip h={d.health} />
      {sm && (
        <div className="tile">
          <h3>IMPORT STATUS</h3>
          <dl className="net-facts small">
            <dt>Archive</dt><dd className={reason === "ok" ? "good" : reason === "stale" ? "notice" : "error"}>{ARCHIVE_REASON[reason] ?? reason}</dd>
            <dt>Last successful import</dt><dd>{t(sm.last_successful_import)} ({ago(sm.last_successful_import)})</dd>
            <dt>Latest imported WAN sample</dt><dd>{t(sm.latest_wan_ts)}</dd>
            <dt>Latest imported device interval</dt><dd>{t(sm.latest_device_interval_ts)}</dd>
            <dt>Synchronization lag</dt><dd>WAN {lagText(sm.lag_s?.wan)} · devices {lagText(sm.lag_s?.devices)}</dd>
            <dt>Stored in RVCC</dt><dd>{sm.stored.wan_samples} WAN samples · {sm.stored.device_intervals} device intervals · {sm.stored.devices} devices · {sm.stored.ip_history} IP history · {sm.stored.checkpoints} checkpoints</dd>
            <dt>Rows in the archive</dt><dd>WAN {sm.archive_rows.wan ?? "—"} · traffic {sm.archive_rows.traffic ?? "—"} · identities {sm.archive_rows.identities ?? "—"}</dd>
            <dt>Imported (all time)</dt><dd>{Object.entries(sm.imported).map(([k, v]) => `${k === "wan" ? "WAN" : "devices"} ${v.total}${v.last_run != null ? ` (last run ${v.last_run})` : ""}`).join(" · ") || "—"}</dd>
          </dl>
          {(d.health.archive.warnings ?? []).map((w) => <p key={w} className="small notice">⚠ {w}</p>)}
        </div>
      )}
      <div className="tile">
        <h3>ARCHIVE</h3>
        <dl className="net-facts small">
          <dt>Path (in the API container)</dt><dd><code>{String(d.archive_path)}</code></dd>
          <dt>State</dt><dd>{d.archive?.state ?? "not read yet"}{d.archive?.last_error && d.archive.state !== "ok" ? ` · ${d.archive.last_error}` : ""}</dd>
          <dt>Read mode</dt><dd>{String(arcMeta.read_mode ?? "—")} · journal {String(arcMeta.journal_mode ?? "—")}</dd>
          <dt>Size</dt><dd>{arcMeta.size_bytes != null ? bytes(Number(arcMeta.size_bytes)) : "—"} · modified {t(arcMeta.modified_at as string)}</dd>
          <dt>Collector health</dt><dd>{Object.entries((arcMeta.health ?? {}) as Record<string, number>).map(([k, v]) => `${k}: ${ago(new Date(v * 1000).toISOString())}`).join(" · ") || "—"}</dd>
          <dt>Import checkpoints</dt><dd>{Object.entries((d.checkpoints ?? {}) as Record<string, number>).map(([k, v]) => `${k} ${k === "traffic_ts" || k === "wan" || k === "identities" ? t(new Date(v * 1000).toISOString()) : v}`).join(" · ") || "—"}</dd>
        </dl>
      </div>
      <div className="pt-charts">
        <SourceTile title="WAN IMPORT" s={d.wan} t={t} extra={[["Latest WAN sample", t(d.wan?.latest_interval_ts)], ["Router boot", String(d.wan?.meta?.boot_id ?? "—")]]} />
        <SourceTile title="DEVICE IMPORT" s={d.devices} t={t} extra={[["Latest BandwidthD interval", t(d.devices?.latest_interval_ts)],
          ["Tracked devices", String(d.tracked_devices)], ["Stored intervals", String(d.stored_intervals)], ["Unattributed intervals", String(d.unattributed_intervals)]]} />
      </div>
      <div className="tile">
        <h3>INTERFACES AND TIME ZONE</h3>
        <p className="small">Internet use: {Object.entries(d.interfaces as Record<string, string>).map(([k, v]) => `${k} = ${v}`).join(", ")}. Informational only: {Object.entries(d.info_interfaces as Record<string, string>).map(([k, v]) => `${k} (${v})`).join(", ") || "none"}.</p>
        <p className="small">Times on this page are shown in the RV's time zone, {tz ?? "UTC"} (stored in UTC). Days and billing cycles follow the zone the RV was in at the time{zones.length > 1 ? ":" : "."}</p>
        {zones.length > 1 && <ul className="small">{zones.map((z) => <li key={z.from}>{z.tz} from {z.from.startsWith("1970") ? "the start" : t(z.from)} ({z.source})</li>)}</ul>}
        <p className="muted small">Change interfaces under Modules › Network (Usage tracking).</p>
      </div>
    </>
  );
}

interface Summary {
  archive: string;
  last_successful_import: string | null;
  latest_wan_ts: string | null;
  latest_device_interval_ts: string | null;
  lag_s: { wan: number | null; devices: number | null };
  stored: Record<string, number>;
  archive_rows: Record<string, number | null>;
  imported: Record<string, { total: number; duplicates: number; malformed: number; stale_skipped: number; last_run: number | null }>;
}

function SourceTile({ title, s, extra, t }: { title: string; s: Src; extra: [string, string][]; t: (iso: string | null | undefined) => string }) {
  const [raw, setRaw] = useState(false);
  return (
    <div className="tile">
      <h3>{title}</h3>
      {!s ? <p className="muted small">Not run yet.</p> : (
        <>
          <dl className="net-facts small">
            <dt>State</dt><dd>{s.state}{s.consecutive_failures ? ` · ${s.consecutive_failures} failures in a row` : ""}</dd>
            <dt>Last successful import</dt><dd>{t(s.last_success_at)} ({ago(s.last_success_at)})</dd>
            {extra.map(([k, v]) => <Fragment key={k}><dt>{k}</dt><dd>{v}</dd></Fragment>)}
            <dt>Imported records</dt><dd>{s.imported}</dd>
            <dt>Duplicates skipped</dt><dd>{s.duplicates}</dd>
            <dt>Malformed skipped</dt><dd>{s.malformed}</dd>
            {s.stale_skipped > 0 && <><dt>Too old to import</dt><dd>{s.stale_skipped}</dd></>}
            <dt>Missing intervals</dt><dd>{s.missing_intervals}</dd>
            <dt>Last error</dt><dd>{s.last_error ? `${s.last_error} (${t(s.last_error_at)})` : "none"}</dd>
          </dl>
          <button type="button" onClick={() => setRaw(!raw)} aria-expanded={raw}>{raw ? "Hide" : "Show"} sanitized raw records</button>
          {raw && <pre className="net-raw">{s.raw || "—"}</pre>}
        </>
      )}
    </div>
  );
}
