import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { post, put } from "../../core/api";
import { useMe } from "../../core/hooks";
import { PageHeader, SettingsButton } from "../../core/PageHeader";
import { atLeast } from "../../core/types";
import { Switch } from "../atlas/AtlasPage";
import { acknowledge, latest, outcome, PRIORITY, useAction, useCatalog, useItems, useMyPreferences, useNotificationsLiveSync, type Item, type Preferences } from "./data";
import { CategoryLevels, QuietHours } from "./parts";

const when = (iso: string) => new Date(iso).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
const CHANNEL = { push: "Phone", speech: "Speakers", in_app: "RVCC" } as const;

/** What Atlas told the household, how each message got there, and what this person wants to get. */
export function NotificationsPage() {
  const me = useMe().data!;
  const [params, setParams] = useSearchParams();
  const [category, setCategory] = useState("");
  const [limit, setLimit] = useState(30);
  const [msg, setMsg] = useState<string | null>(null);
  const [opened, setOpened] = useState<Item | null>(null);
  useNotificationsLiveSync();
  const catalog = useCatalog().data?.categories ?? [];
  const q = useItems(category, limit);
  const tapped = params.get("open");
  const open = useAction((id: string) => post<Item>(`/api/notifications/opened/${id}`), setMsg, setOpened);
  useEffect(() => { // a tap on a phone's notification leads here
    if (!tapped) return;
    open.mutate(tapped);
    setParams({}, { replace: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tapped]);
  const label = (id: string) => catalog.find((c) => c.id === id)?.label ?? id;
  const items = q.data?.items;
  return (
    <section className="nt-page">
      <PageHeader title="Notifications">{atLeast(me.role, "admin") && <SettingsButton to="/settings/notifications" />}</PageHeader>
      {msg && <p className="notice small" role="status">{msg}</p>}
      {opened && <div className="tile nt-opened"><h3>FROM YOUR PHONE</h3><Row i={items?.find((x) => x.id === opened.id) ?? opened} label={label} onMessage={setMsg} /></div>}
      <div className="tile">
        <div className="row nt-head"><h3 className="grow">HISTORY</h3>
          <select aria-label="Category" value={category} onChange={(e) => setCategory(e.target.value)}>
            <option value="">All categories</option>
            {catalog.filter((c) => !c.future).map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
          </select></div>
        {!items ? <p className="muted">{q.isError ? "Not available." : "Loading…"}</p> : items.length === 0 ? <p className="muted">Nothing yet.</p>
          : items.map((i) => <Row key={i.id} i={i} label={label} onMessage={setMsg} />)}
        {q.data?.more && limit < 200 && <button type="button" onClick={() => setLimit(Math.min(200, limit + 50))}>Show more</button>}
      </div>
      <Mine onMessage={setMsg} />
    </section>
  );
}

function Row({ i, label, onMessage }: { i: Item; label: (id: string) => string; onMessage: (m: string | null) => void }) {
  const me = useMe().data!;
  const seen = useAction(() => acknowledge(i.id), onMessage);
  const waits = i.state === "active" && !i.acknowledged_at && i.source === "module";
  return (
    <div className={`al-row sev-${i.severity === "urgent" ? "critical" : i.severity}`}>
      <span className="al-sev" aria-hidden="true">{i.severity === "info" ? "i" : i.severity === "warning" ? "⚠" : "!"}</span>
      <div className="grow">
        <div><strong>{i.message}</strong></div>
        <div className="small muted">{when(i.last_at ?? i.created_at)} · {i.source === "test" ? "Test" : label(i.category)} · {PRIORITY[i.severity]}
          {i.rounds > 1 && ` · sent ${i.rounds} times`}{i.repeating && " · repeats until it is over"}</div>
        {i.deliveries && (
          <ul className="nt-deliveries small">
            {latest(i.deliveries).map((d) => {
              const o = outcome(d);
              return <li key={d.id}><span>{d.device ?? CHANNEL[d.channel]}</span> <span className={o.tone}>{o.text}</span></li>;
            })}
            {i.rounds === 0 && i.state !== "active" && <li className="muted">Not sent. {i.end_reason}</li>}
          </ul>
        )}
        {i.acknowledged_at && <div className="small muted">Seen{i.acknowledged_by ? ` by ${i.acknowledged_by}` : ""}{!i.ack_stops && i.repeating ? ". Reminders go on until it is over." : ""}</div>}
        {i.url && i.url !== "/notifications" && <Link className="small" to={i.url}>Open</Link>}
      </div>
      {waits && atLeast(me.role, "member") && <button type="button" disabled={seen.isPending} onClick={() => seen.mutate(undefined)}>Seen</button>}
    </div>
  );
}

function Mine({ onMessage }: { onMessage: (m: string | null) => void }) {
  const q = useMyPreferences();
  const catalog = useCatalog().data?.categories ?? [];
  const save = useAction((p: Preferences) => put("/api/notifications/me", p), onMessage);
  const p = q.data;
  if (!p) return null;
  const set = (patch: Partial<Preferences>) => save.mutate({
    enabled: p.enabled, push: p.push, in_app: p.in_app, categories: p.categories, quiet_hours: p.quiet_hours, quiet_start: p.quiet_start, quiet_end: p.quiet_end, quiet_allow: p.quiet_allow, ...patch });
  return (
    <div className="tile">
      <h3>WHAT YOU GET</h3>
      <Switch label="Notifications for you" checked={p.enabled} onChange={(v) => set({ enabled: v })} />
      <Switch label="On your phone" hint={p.devices.length ? p.devices.map((d) => d.name).join(", ") : "No phone is set up for you yet. An admin adds it under Settings › Notifications."} checked={p.push} disabled={!p.devices.length} onChange={(v) => set({ push: v })} />
      <Switch label="On the screen while you use RVCC" checked={p.in_app} onChange={(v) => set({ in_app: v })} />
      <QuietHours p={p} onChange={set} />
      <details><summary>Categories</summary><CategoryLevels catalog={catalog} values={p.categories} inherit onChange={(categories) => set({ categories })} /></details>
    </div>
  );
}
