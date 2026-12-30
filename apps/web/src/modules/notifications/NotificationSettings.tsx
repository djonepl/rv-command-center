import { useState } from "react";
import { Link } from "react-router-dom";
import { api, post, put } from "../../core/api";
import { useUsers } from "../../core/hooks";
import { PageHeader } from "../../core/PageHeader";
import { Choice, Switch } from "../atlas/AtlasPage";
import { ago } from "../control_center/format";
import {
  LEVELS, outcome, phoneName, useAction, useCatalog, useNotificationSettings, useNotificationsLiveSync, useRecipients, useStatus,
  type Delivery, type Device, type Recipient, type RecipientDraft, type Settings,
} from "./data";
import { CategoryLevels, QuietHours } from "./parts";

type Save = (patch: Partial<Settings>) => void;

/** Settings › Notifications: is it working, who gets what, and how insistent it may be. */
export function NotificationSettings() {
  const [msg, setMsg] = useState<string | null>(null);
  const { settings: s, failed, save } = useNotificationSettings(setMsg);
  const catalog = useCatalog().data?.categories ?? [];
  useNotificationsLiveSync();
  if (!s) return <p className="muted">{failed ? "The notification settings are not available." : "Loading…"}</p>;
  return (
    <section className="nt-page">
      <PageHeader title="Notifications"><Link to="/notifications" className="button-link">History</Link></PageHeader>
      {msg && <p className="notice small" role="status">{msg}</p>}
      <Now s={s} save={save} />
      <People onMessage={setMsg} />
      <div className="tile">
        <h3>WHERE ATLAS TELLS YOU</h3>
        <Switch label="On phones" hint="Through the Home Assistant app, also when you are away from the RV." checked={s.push} onChange={(v) => save({ push: v })} />
        <Switch label="In RVCC" hint="On top of every page and on the wall display." checked={s.in_app} onChange={(v) => save({ in_app: v })} />
        <Switch label="On the speakers" hint="Progress and warnings from modules such as Water. Alerts are spoken as set under Announcements." checked={s.speech} onChange={(v) => save({ speech: v })} />
        {s.speech && <Choice label="Spoken from this priority" value={s.speech_level} options={LEVELS} onChange={(v) => save({ speech_level: v })} />}
        <Switch label="In Atlas's words" hint="Info and warnings use his library, as on the speakers. Urgent and critical messages always keep plain words." checked={s.personality} onChange={(v) => save({ personality: v })} />
        <Switch label="Say it in the RV when a phone can't be reached" hint="Warnings and up, for example without internet." checked={s.local_fallback} onChange={(v) => save({ local_fallback: v })} />
        <Switch label="Also when an alert is over" hint="A short message to the phones that got the alert." checked={s.push_recovery} onChange={(v) => save({ push_recovery: v })} />
      </div>
      <div className="tile">
        <h3>CATEGORIES ON PHONES AND SCREENS</h3>
        <p className="muted small">The lowest priority that is sent. Every person can choose differently.</p>
        <CategoryLevels catalog={catalog} values={s.categories} onChange={(categories) => save({ categories })} />
      </div>
      <Urgency s={s} save={save} />
    </section>
  );
}

function Now({ s, save }: { s: Settings; save: Save }) {
  const st = useStatus().data;
  const here = window.location.origin;
  return (
    <div className="tile">
      <h3>ATLAS NOTIFICATIONS</h3>
      <Switch label="Atlas notifications" hint="When this is off, nothing is sent. Alerts are still shown and spoken." checked={s.active} onChange={(v) => save({ active: v })} />
      {st && (st.problem ? <p className="notice">{st.problem}</p> : <p><span className="good">● Ready</span></p>)}
      {st && (
        <dl className="an-facts small">
          <div><dt>Home Assistant</dt><dd className={st.homeassistant === "connected" ? "good" : "error"}>{st.homeassistant === "connected" ? "Connected" : "Not connected"}</dd></div>
          <div><dt>Phones it knows</dt><dd>{st.phones === null ? "Not checked yet" : st.phones.length}</dd></div>
          <div><dt>Speakers</dt><dd>{!st.speech.module ? "Announcements are off" : !st.speech.on ? "Off" : st.speech.speakers.join(", ") || "None"}</dd></div>
          <div><dt>Last accepted</dt><dd>{st.last_success ? <>{ago(st.last_success.at)}, {st.last_success.to}{st.last_success.opened_at && <span className="good"> (opened)</span>}</> : "Never"}</dd></div>
          <div className="wide"><dt>Last failure</dt><dd>{st.last_failure ? <>{ago(st.last_failure.at)}, {st.last_failure.to}: {st.last_failure.detail}</> : "None"}</dd></div>
        </dl>
      )}
      <p className="muted small">“Accepted” means Home Assistant took the message. Only opening it proves that the phone got it.</p>
      <Address value={s.public_url} here={here} save={(v) => save({ public_url: v })} />
    </div>
  );
}

function Address({ value, here, save }: { value: string; here: string; save: (v: string) => void }) {
  const [draft, setDraft] = useState<string | null>(null);
  return (
    <>
      <label className="field"><span>Address that opens when you tap a notification</span>
        <input type="url" value={draft ?? value} placeholder={here} onChange={(e) => setDraft(e.target.value)}
          onBlur={() => { if (draft !== null && draft !== value) save(draft); setDraft(null); }} /></label>
      {!value && <div className="row"><p className="muted small grow">Without it a tap opens Home Assistant, and RVCC can't tell that a message arrived.</p>
        <button type="button" onClick={() => save(here)}>Use {here}</button></div>}
    </>
  );
}

function Urgency({ s, save }: { s: Settings; save: Save }) {
  const number = (key: keyof Settings, label: string, hint: string, min: number, max: number) =>
    <NumberSetting label={label} hint={hint} min={min} max={max} value={s[key] as number} save={(v) => save({ [key]: v })} />;
  return (
    <div className="tile">
      <h3>PRIORITIES AND REPEATS</h3>
      <dl className="at-behavior">
        <div><dt>Info, warning</dt><dd className="muted">An ordinary notification. Held back in quiet hours.</dd></div>
        <div><dt>Urgent</dt><dd className="muted">Time-sensitive: also shown during an iPhone Focus that allows it.</dd></div>
        <div><dt>Critical</dt><dd className="muted">An iOS critical alert on phones where it is turned on: it sounds even when the phone is silent.</dd></div>
      </dl>
      <Switch label="iOS critical alerts" hint="The Home Assistant app also needs permission: iPhone Settings › Notifications › Home Assistant › Critical Alerts." checked={s.critical_alerts} onChange={(v) => save({ critical_alerts: v })} />
      {s.critical_alerts && number("critical_volume", "Volume of critical alerts (%)", "", 10, 100)}
      {number("repeat_seconds", "Repeat urgent warnings every (seconds)", "For warnings that go on until something is over, such as water running past the target.", 30, 3600)}
      {number("alert_repeat_minutes", "Repeat critical alerts until somebody has seen them, every (minutes)", "0 = send them once.", 0, 240)}
      {number("cooldown_minutes", "Not the same again within (minutes)", "Urgent and critical progress messages wait one minute at most.", 0, 1440)}
      {number("max_attempts", "Attempts per phone", "Each time a little later, and never once it is outdated.", 1, 20)}
      {number("history_days", "Keep the history (days)", "", 7, 730)}
    </div>
  );
}

export function NumberSetting({ label, hint, value, min, max, save }: { label: string; hint: string; value: number; min: number; max: number; save: (v: number) => void }) {
  const [draft, setDraft] = useState<string | null>(null);
  const commit = () => {
    const v = Math.round(Number(draft));
    if (draft !== null && draft !== "" && Number.isFinite(v)) { const ok = Math.min(max, Math.max(min, v)); if (ok !== value) save(ok); }
    setDraft(null);
  };
  return (
    <label className="at-setting"><span className="grow"><span>{label}</span>{hint && <small className="muted">{hint}</small>}</span>
      <input className="nt-number" type="number" inputMode="numeric" min={min} max={max} value={draft ?? value} onChange={(e) => setDraft(e.target.value)} onBlur={commit} /></label>
  );
}

const EMPTY: RecipientDraft = { id: null, name: "", user_id: null, devices: [], enabled: true, push: true, in_app: true, categories: {}, quiet_hours: false, quiet_start: "22:00", quiet_end: "07:00", quiet_allow: "urgent" };

function People({ onMessage }: { onMessage: (m: string | null) => void }) {
  const q = useRecipients();
  const [edit, setEdit] = useState<RecipientDraft | null>(null);
  const [result, setResult] = useState<string | null>(null);
  const say = (list: Delivery[]) => setResult(list.map((d) => `${d.device}: ${outcome(d).text}.`).join(" "));
  const test = useAction((b: { recipient_id: string; critical: boolean }) => post<{ deliveries: Delivery[]; critical_allowed: boolean }>("/api/notifications/test", b), setResult, (r) => say(r.deliveries));
  const speech = useAction(() => post<{ deliveries: { destination_name: string; status: string; detail: string | null }[] }>("/api/notifications/test-speech"), setResult,
    (r) => setResult(r.deliveries.map((d) => `${d.destination_name}: ${d.status === "accepted" ? "Home Assistant accepted it. Did you hear it?" : `${d.detail ?? d.status}.`}`).join(" ")));
  const people = q.data?.items;
  return (
    <div className="tile">
      <h3>PEOPLE AND PHONES</h3>
      {!people ? <p className="muted">{q.isError ? "Not available." : "Loading…"}</p> : people.length === 0 && !edit ? <p className="muted">Nobody yet. Add yourself and choose your iPhone.</p>
        : people.map((r) => edit?.id === r.id ? null : (
          <div key={r.id} className="list-item row nt-person">
            <span className="grow"><strong>{r.name}</strong> {!r.enabled && <span className="badge">Off</span>}<br />
              <span className="small muted">{r.devices.length ? r.devices.map((d) => `${d.name}${d.enabled ? "" : " (off)"}${d.available === false ? ", unknown to Home Assistant" : ""}`).join(", ") : "No phone"}
                {r.quiet_hours && ` · quiet ${r.quiet_start} to ${r.quiet_end}`}</span></span>
            <button type="button" disabled={!r.devices.length || test.isPending} onClick={() => test.mutate({ recipient_id: r.id, critical: false })}>Test notification</button>
            <button type="button" disabled={!r.devices.some((d) => d.critical_alerts) || test.isPending} onClick={() => test.mutate({ recipient_id: r.id, critical: true })}>Test critical</button>
            <button type="button" onClick={() => setEdit(r)}>Edit</button>
          </div>
        ))}
      {edit && <Editor key={edit.id ?? "new"} start={edit} taken={(people ?? []).filter((r) => r.id !== edit.id).map((r) => r.user_id)} close={() => setEdit(null)} onMessage={onMessage} />}
      <div className="row nt-actions">
        {!edit && <button type="button" className={people?.length === 0 ? "primary" : ""} onClick={() => setEdit(EMPTY)}>Add a person</button>}
        <button type="button" disabled={speech.isPending} onClick={() => speech.mutate(undefined)}>{speech.isPending ? "Speaking…" : "Test spoken announcement"}</button>
      </div>
      {result && <p className="small" role="status">{result}</p>}
    </div>
  );
}

function Editor({ start, taken, close, onMessage }: { start: RecipientDraft; taken: (string | null)[]; close: () => void; onMessage: (m: string | null) => void }) {
  const [r, setR] = useState(start);
  const [sure, setSure] = useState(false);
  const users = useUsers().data ?? [];
  const phones = useStatus().data?.phones;
  const catalog = useCatalog().data?.categories ?? [];
  const set = (patch: Partial<RecipientDraft>) => setR((old) => ({ ...old, ...patch }));
  const device = (n: number, patch: Partial<Device>) => set({ devices: r.devices.map((d, i) => (i === n ? { ...d, ...patch } : d)) });
  const save = useAction(() => {
    const { id, ...rest } = r;
    const body = { ...rest, devices: r.devices.map(({ available: _a, ...d }) => d) };
    return id ? put<Recipient>(`/api/notifications/recipients/${id}`, body) : post<Recipient>("/api/notifications/recipients", body);
  }, onMessage, close);
  const remove = useAction(() => api(`/api/notifications/recipients/${r.id}`, { method: "DELETE" }), onMessage, close);
  const refresh = useAction(() => post<{ error: string | null }>("/api/notifications/phones/refresh"), onMessage, (x) => { if (x.error) onMessage(x.error); });
  const free = (phones ?? []).filter((p) => !r.devices.some((d) => d.service === p));
  const add = (service: string) => set({ devices: [...r.devices, { service, name: phoneName(service), platform: /android|pixel|galaxy|samsung|^mobile_app_sm_/.test(service) ? "android" : "ios", enabled: true, critical_alerts: false }] });
  return (
    <form className="at-profile" onSubmit={(e) => { e.preventDefault(); save.mutate(undefined); }}>
      <div className="at-fields">
        <label className="field"><span>User</span>
          <select value={r.user_id ?? ""} onChange={(e) => { const u = users.find((x) => x.id === e.target.value); set({ user_id: u?.id ?? null, name: r.name || u?.display_name || "" }); }}>
            <option value="">Nobody (a shared phone)</option>
            {users.filter((u) => u.is_active && (u.id === r.user_id || !taken.includes(u.id))).map((u) => <option key={u.id} value={u.id}>{u.display_name}</option>)}
          </select></label>
        <label className="field"><span>Name</span><input required maxLength={80} value={r.name} onChange={(e) => set({ name: e.target.value })} /></label>
      </div>
      <h4>Phones</h4>
      {r.devices.map((d, n) => (
        <fieldset key={d.service} className="nt-phone">
          <legend>notify.{d.service}</legend>
          <div className="at-fields">
            <label className="field"><span>Name</span><input required maxLength={80} value={d.name} onChange={(e) => device(n, { name: e.target.value })} /></label>
            <label className="field"><span>Kind</span><select value={d.platform} onChange={(e) => device(n, { platform: e.target.value as Device["platform"] })}><option value="ios">iPhone or iPad</option><option value="android">Android</option></select></label>
          </div>
          <Switch label="Send to this phone" checked={d.enabled} onChange={(v) => device(n, { enabled: v })} />
          <Switch label="Critical alerts sound even when it is silent" hint="Allow it on the phone as well." checked={d.critical_alerts} onChange={(v) => device(n, { critical_alerts: v })} />
          <button type="button" onClick={() => set({ devices: r.devices.filter((_, i) => i !== n) })}>Remove this phone</button>
        </fieldset>
      ))}
      <div className="row">
        {free.map((p) => <button key={p} type="button" onClick={() => add(p)}>Add {phoneName(p)}</button>)}
        {free.length === 0 && <span className="muted small grow">{phones ? "Home Assistant knows no other phone. Sign in to the Home Assistant app on the phone and allow notifications." : "The list of phones is not available yet."}</span>}
        <button type="button" disabled={refresh.isPending} onClick={() => refresh.mutate(undefined)}>Look again</button>
      </div>
      <Switch label="On the phone" checked={r.push} onChange={(v) => set({ push: v })} />
      <Switch label="On the screen in RVCC" checked={r.in_app} onChange={(v) => set({ in_app: v })} />
      <Switch label="Notifications for this person" checked={r.enabled} onChange={(v) => set({ enabled: v })} />
      <QuietHours p={r} onChange={set} />
      <details><summary>Categories</summary><CategoryLevels catalog={catalog} values={r.categories} inherit onChange={(categories) => set({ categories })} /></details>
      <div className="row nt-actions">
        <button type="submit" className="primary" disabled={save.isPending}>Save</button>
        <button type="button" onClick={close}>Cancel</button>
        {r.id && (sure ? <button type="button" className="danger" disabled={remove.isPending} onClick={() => remove.mutate(undefined)}>Really remove {r.name}</button> : <button type="button" onClick={() => setSure(true)}>Remove</button>)}
      </div>
    </form>
  );
}
