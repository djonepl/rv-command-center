import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ConnectionHistory, DataPlans, DeviceUsage, UsageDiagnostics, UsageHistory, UsageOverview } from "./UsagePanels";
import { useOverview } from "./tracking";
import { useMe } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { PageHeader, SettingsButton } from "../../core/PageHeader";
import { DataBadge } from "../control_center/DataBadge";
import { useNetwork } from "../control_center/data";
import type { Wan } from "../control_center/types";
import { gb, moved, toTop, useNetworkUsage, useSetPriority } from "./data";
import type { NetworkUsage } from "./types";

const STATE: Record<string, string> = { up: "Standby", down: "Down", no_internet: "No internet", unknown: "Not found" };
const COLORS = ["#72c5b3", "#6ea8fe", "#e8c58b", "#c49cf0", "#f08a8a", "#9aacc1"];
const keyOf = (w: Wan) => w.interface ?? w.name;
const dayLabel = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString([], { month: "short", day: "numeric" });

const TABS: [string, string][] = [["overview", "Overview"], ["history", "Usage history"], ["devices", "Devices"], ["plans", "Data plans"], ["connections", "Connections"], ["diagnostics", "Diagnostics"]];

/** Internet: live connection and priority, then usage tracking from the network archive:
 * history per provider, device usage, data plans and collection diagnostics. */
export function InternetPage() {
  const me = useMe().data!;
  const admin = atLeast(me.role, "admin");
  const adult = atLeast(me.role, "adult");
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") ?? "overview";
  const tracked = useOverview().data?.has_data ?? false;
  const tabs = TABS.filter(([k]) => k !== "diagnostics" || admin);

  return (
    <section className="net-page">
      <PageHeader title="Internet">
        {admin && <SettingsButton to="/settings/modules#network" />}
      </PageHeader>
      <nav className="tabs net-tabs" aria-label="Internet sections">
        {tabs.map(([k, label]) => (
          <a key={k} href={`?tab=${k}`} className={tab === k ? "active" : ""} aria-current={tab === k ? "page" : undefined}
            onClick={(e) => { e.preventDefault(); setParams(k === "overview" ? {} : { tab: k }); }}>{label}</a>
        ))}
      </nav>
      {tab === "overview" && (
        <>
          <UsageOverview />
          <Connections admin={admin} />
          {!tracked && <LegacyUsage />}
        </>
      )}
      {tab === "history" && <UsageHistory />}
      {tab === "devices" && <DeviceUsage canEdit={adult} />}
      {tab === "plans" && <DataPlans admin={admin} />}
      {tab === "connections" && <ConnectionHistory />}
      {tab === "diagnostics" && admin && <UsageDiagnostics />}
    </section>
  );
}

/** The earlier estimate from the router's admin API (device counters while a link is in use), shown
 * until the network archive has been imported. */
function LegacyUsage() {
  const [days, setDays] = useState(30);
  const usage = useNetworkUsage(days).data;
  const net = useNetwork().data;
  return (
    <>
      <UsageTable usage={usage} meter={net?.usage_meter} />
      <DailyChart usage={usage} days={days} setDays={setDays} colorOf={colorMap(usage)} />
    </>
  );
}

function colorMap(usage: NetworkUsage | undefined): (key: string) => string {
  const keys = (usage?.connections ?? []).map((c) => c.key);
  return (key) => COLORS[Math.max(0, keys.indexOf(key)) % COLORS.length];
}

function Connections({ admin }: { admin: boolean }) {
  const q = useNetwork();
  const d = q.data;
  const wans = d?.wans ?? [];
  const [draft, setDraft] = useState<Wan[] | null>(null);
  const [msg, setMsg] = useState<{ text: string; ok: boolean } | null>(null);
  const save = useSetPriority((text, ok) => { setMsg({ text, ok }); if (ok) setDraft(null); });
  const canChange = admin && !!d?.can_change_priority;
  const list = draft ?? wans;
  const serverOrder = wans.map(keyOf).join("|");
  useEffect(() => { setDraft(null); }, [serverOrder]);
  const changed = draft !== null && draft.map(keyOf).join("|") !== serverOrder;

  return (
    <div className="tile">
      <div className="row">
        <h3 className="grow">CONNECTIONS{d?.load_balance ? " · LOAD BALANCING" : " · PRIORITY ORDER"}</h3>
        {d && <DataBadge status={d.status} observedAt={d.observed_at} />}
      </div>
      {!d || !wans.length ? <p className="muted">{q.isLoading ? "Loading…" : "No connection data yet."}</p> : (
        <>
          <ol className="net-wans">
            {list.map((w, i) => {
              const inUse = !draft && (w.in_use ?? w.name === d.active_wan);
              return (
                <li key={keyOf(w)} className={inUse ? "active" : ""}>
                  <span className="net-rank">{i + 1}</span>
                  <span className={`dot st-${w.state}`} aria-hidden="true" />
                  <span className="grow">
                    <strong>{w.name}</strong>
                    {w.carrier && w.carrier !== w.name && <span className="muted small"> · {w.carrier}{w.technology ? ` ${w.technology}` : ""}</span>}
                    <br />
                    <span className="small muted">
                      {inUse ? "In use" : STATE[w.state] ?? w.state}
                      {inUse && w.latency_ms !== null ? ` · ${w.latency_ms} ms` : ""}
                      {w.signal_dbm !== null ? ` · ${w.signal_dbm} dBm` : ""}
                    </span>
                  </span>
                  {canChange && (
                    <span className="net-move">
                      {i > 0 && !draft && (
                        <button type="button" disabled={save.isPending} onClick={() => save.mutate(toTop(wans, i).map(keyOf))}>Use first</button>
                      )}
                      <button type="button" aria-label={`Move ${w.name} up`} disabled={i === 0 || save.isPending} onClick={() => setDraft(moved(list, i, -1))}>▲</button>
                      <button type="button" aria-label={`Move ${w.name} down`} disabled={i === list.length - 1 || save.isPending} onClick={() => setDraft(moved(list, i, 1))}>▼</button>
                    </span>
                  )}
                </li>
              );
            })}
          </ol>
          {changed && (
            <div className="row">
              <button type="button" className="primary" disabled={save.isPending} onClick={() => save.mutate(draft!.map(keyOf))}>
                {save.isPending ? "Saving…" : "Save order"}
              </button>
              <button type="button" disabled={save.isPending} onClick={() => setDraft(null)}>Cancel</button>
              <span className="small muted">The router restarts its multi-WAN, which can pause the internet for a few seconds.</span>
            </div>
          )}
          {msg && <p className={`small ${msg.ok ? "good" : "error"}`} role="status">{msg.text}</p>}
          {admin && !d.can_change_priority && (
            <p className="small muted">
              {d.load_balance ? "The router is load balancing, so every link is used at once and there is no order to change."
                : "The order can't be changed from here right now (turned off in Modules › Network, or the router did not share its Multi-WAN settings). Change it in the router's admin page."}
            </p>
          )}
          {!admin && <p className="small muted">The router uses the first working connection. An admin can change the order.</p>}
        </>
      )}
    </div>
  );
}

function UsageTable({ usage, meter }: { usage: NetworkUsage | undefined; meter?: { method: string; devices: number } }) {
  if (!usage) return <div className="tile"><h3>DATA USED</h3><p className="muted">Loading…</p></div>;
  const conns = usage.connections;
  return (
    <div className="tile">
      <h3>DATA USED</h3>
      {!conns.length ? (
        <p className="muted small">Nothing counted yet. Usage is counted from the router's counters on every update, starting now.</p>
      ) : (
        <table className="pt-table net-usage">
          <thead>
            <tr><th>Connection</th><th>Today</th><th>7 days</th><th>This cycle<span className="muted small"> since {dayLabel(usage.cycle_start)}</span></th></tr>
          </thead>
          <tbody>
            {conns.map((c) => (
              <tr key={c.key}>
                <td>
                  {c.name}
                  {c.source === "estimate" && <span className="muted small"> · estimated</span>}
                </td>
                <td>{gb(c.today_gb)}</td>
                <td>{gb(c.week_gb)}</td>
                <td>
                  <strong>{gb(c.cycle_gb)}</strong>
                  {c.limit_gb ? <span className="muted small"> of {gb(c.limit_gb)}</span> : null}
                  {c.cycle_down_gb !== null && c.cycle_gb > 0 && (
                    <div className="muted small">↓ {gb(c.cycle_down_gb)} · ↑ {gb(c.cycle_up_gb)}</div>
                  )}
                  {c.limit_pct !== null && (
                    <div className={`net-limit ${c.limit_pct >= 100 ? "over" : c.limit_pct >= 80 ? "near" : ""}`} title={`${c.limit_pct}% of the plan`}>
                      <i style={{ width: `${Math.min(100, c.limit_pct)}%` }} />
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
          {conns.length > 1 && (
            <tfoot>
              <tr><th>Total</th><th>{gb(usage.total.today_gb)}</th><th>{gb(usage.total.week_gb)}</th><th>{gb(usage.total.cycle_gb)}</th></tr>
            </tfoot>
          )}
        </table>
      )}
      {meter?.method === "none" && (
        <p className="notice small">The router is not reporting device traffic, so nothing can be counted. Send the output of Show raw device data (Modules › Network).</p>
      )}
      <p className="muted small">
        Counted from every connected device's traffic and credited to the connection in use at the time; on cellular, to the SIM in use.
        {meter?.method === "device rates" && " This router gives no byte totals, so amounts are estimated from current speeds."}
        {" "}The router's own traffic (updates, health checks) is not included, so the carrier's number will be a little higher.
        {usage.tracking_since && ` Counting since ${new Date(usage.tracking_since).toLocaleDateString([], { month: "short", day: "numeric", year: "numeric" })}.`}
      </p>
    </div>
  );
}

function DailyChart({ usage, days, setDays, colorOf }: {
  usage: NetworkUsage | undefined; days: number; setDays: (d: number) => void; colorOf: (key: string) => string;
}) {
  const daily = usage?.daily ?? [];
  const max = Math.max(0.001, ...daily.map((d) => d.total_gb));
  return (
    <div className="tile">
      <div className="row">
        <h3 className="grow">PER DAY</h3>
        <div className="seg" role="group" aria-label="Range">
          {[7, 30, 90].map((n) => (
            <button key={n} type="button" className={n === days ? "primary" : ""} onClick={() => setDays(n)}>{n} days</button>
          ))}
        </div>
      </div>
      {!usage ? <p className="muted">Loading…</p> : (
        <>
          <div className="net-bars" role="img" aria-label={`Data used per day, last ${days} days`}>
            {daily.map((d) => (
              <div key={d.date} className="net-bar" title={`${dayLabel(d.date)}: ${gb(d.total_gb)}`}>
                <div className="net-stack" style={{ height: `${(100 * d.total_gb) / max}%` }}>
                  {(usage.connections).filter((c) => d.by[c.key]).map((c) => (
                    <i key={c.key} style={{ flexGrow: d.by[c.key], background: colorOf(c.key) }} />
                  ))}
                </div>
              </div>
            ))}
          </div>
          <div className="row small muted net-axis">
            <span className="grow">{daily[0] && dayLabel(daily[0].date)}</span>
            <span>Most in a day: {gb(Math.max(0, ...daily.map((d) => d.total_gb)))}</span>
            <span>{daily.length > 0 && dayLabel(daily[daily.length - 1].date)}</span>
          </div>
          <div className="row small net-legend">
            {usage.connections.map((c) => (
              <span key={c.key}><i style={{ background: colorOf(c.key) }} /> {c.name} {gb(c.range_gb)}</span>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
