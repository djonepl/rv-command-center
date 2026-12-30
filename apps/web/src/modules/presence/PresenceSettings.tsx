import { useState } from "react";
import { Link } from "react-router-dom";
import { api, post, put } from "../../core/api";
import { useUsers } from "../../core/hooks";
import { PageHeader } from "../../core/PageHeader";
import { Choice, Switch } from "../atlas/AtlasPage";
import { NumberSetting } from "../notifications/NotificationSettings";
import { useSmart } from "../smart_devices/data";
import { secondsAgo, useChange, usePresenceLiveSync, usePresenceSettings, useSetup, type Candidates, type Mode, type Phone, type Settings, type Setup, type SetupPerson } from "./data";

type Save = (patch: Partial<Settings>) => void;
type Say = (m: string | null) => void;
const MODES: [Mode, string][] = [["enabled", "Enabled"], ["optional", "Optional"], ["off", "Not followed"]];
const MODE_HINT: Record<Mode, string> = {
  enabled: "Everyone is away only when these phones are gone.", optional: "At home counts as home. Nobody waits for this phone, for example when it is often switched off.", off: "Kept in the list, but ignored.",
};
const STATE: Record<string, string> = { home: "Home", away: "Away", unknown: "Not sure" };

export function PresenceSettings() {
  usePresenceLiveSync();
  const [msg, setMsg] = useState<string | null>(null);
  const { settings: s, failed, save } = usePresenceSettings(setMsg);
  if (!s) return <p className="muted">{failed ? "The presence settings are not available." : "Loading…"}</p>;
  const number = (key: keyof Settings, label: string, hint: string, min: number, max: number) =>
    <NumberSetting key={key} label={label} hint={hint} min={min} max={max} value={s[key] as number} save={(v) => save({ [key]: v })} />;
  return (
    <section className="nt-page">
      <PageHeader title="Presence"><Link to="/presence" className="button-link">Who is home</Link></PageHeader>
      {msg && <p className="notice small" role="status">{msg}</p>}
      <PeopleTile say={setMsg} />
      <div className="tile">
        <h3>HOW IT DECIDES</h3>
        <p className="muted small">RVCC uses the lists it already reads from the access points and the router. A phone that sleeps or does not answer is not away: it has to be gone from the Wi-Fi for the whole time, while the monitoring works.</p>
        {number("grace_minutes", "Away after (minutes)", "Without a sign of the phone on the access points.", 3, 240)}
        {number("router_grace_minutes", "Away after, when only the router can tell (minutes)", "The router notices sleeping phones less reliably.", 3, 240)}
        {number("arrival_seconds", "Home after (seconds)", "So that driving past does not count.", 0, 600)}
        {number("evaluate_seconds", "Look every (seconds)", "Only reads what is stored already. It does not ask the router more often.", 15, 300)}
        {number("override_hours", "A choice by hand ends after (hours)", "", 1, 168)}
        {number("history_days", "Keep the history (days)", "", 7, 730)}
      </div>
      <div className="tile">
        <h3>WHERE ATLAS SPEAKS</h3>
        <Switch label="Quiet speakers while nobody is home" hint="Also when it is not certain. Phones, screens and the history go on, and critical alerts are always spoken." checked={s.routing} onChange={(v) => save({ routing: v })} />
        <table className="pr-table small"><thead><tr><th>Message</th><th>Home</th><th>Away</th><th>Not sure</th></tr></thead>
          <tbody>
            <tr><td>Information, warning, urgent</td><td>Sonos + iPhone</td><td>iPhone</td><td>iPhone</td></tr>
            <tr><td>Critical</td><td>Sonos + iPhone</td><td>Sonos + iPhone</td><td>Sonos + iPhone</td></tr>
            <tr><td>Good morning and welcome</td><td>Sonos</td><td>Silent</td><td>Silent</td></tr>
          </tbody></table>
        <Switch label="While away, phones also get information" hint="Because nobody can hear it. Categories that you or somebody else set by hand stay as they are." checked={s.away_info} disabled={!s.routing} onChange={(v) => save({ away_info: v })} />
        <p className="muted small">Who gets what is set under <Link to="/settings/notifications">Settings › Notifications</Link>. Test announcements, typed messages and talking to Atlas always work.</p>
      </div>
      <div className="tile">
        <h3>WHEN EVERYONE HAS LEFT</h3>
        <Switch label="Look around the RV" hint="Awnings, wind and storms, running water, filling, leaks, doors, shore power, temperature and urgent alerts. One message if something needs attention. It never moves or switches anything." checked={s.departure_check} onChange={(v) => save({ departure_check: v })} />
        <Switch label="Also say so when all is well" hint="A message after every departure." checked={s.departure_summary} disabled={!s.departure_check} onChange={(v) => save({ departure_summary: v })} />
        <TextSetting label="Atlas may address" hint="A first name. Empty = nobody in particular." value={s.address_name} max={40} save={(v) => save({ address_name: v })} />
        {number("inside_low_f", "Too cold inside below (°F)", "", -20, 75)}
        {number("inside_high_f", "Too warm inside above (°F)", "", 60, 130)}
      </div>
      <div className="tile">
        <h3>WHEN SOMEBODY IS BACK</h3>
        <Switch label="Welcome home on the speakers" hint="Once per return, with what happened meanwhile. The speakers' quiet hours apply." checked={s.welcome} onChange={(v) => save({ welcome: v })} />
        {s.welcome && <>
          <Switch label="Also when nothing happened" checked={s.welcome_quiet} onChange={(v) => save({ welcome_quiet: v })} />
          {number("welcome_min_minutes", "Only after at least (minutes) away", "", 10, 1440)}
          {number("welcome_wait_seconds", "Wait for the others (seconds)", "So that a family arriving together is greeted once.", 0, 600)}
        </>}
      </div>
      <PetSettings s={s} save={save} number={number} />
    </section>
  );
}

function TextSetting({ label, hint, value, max, save }: { label: string; hint: string; value: string; max: number; save: (v: string) => void }) {
  const [draft, setDraft] = useState<string | null>(null);
  return <label className="at-setting"><span className="grow"><span>{label}</span>{hint && <small className="muted">{hint}</small>}</span>
    <input className="pr-text" maxLength={max} value={draft ?? value} onChange={(e) => setDraft(e.target.value)} onBlur={() => { if (draft !== null && draft !== value) save(draft); setDraft(null); }} /></label>;
}

function PetSettings({ s, save, number }: { s: Settings; save: Save; number: (key: keyof Settings, label: string, hint: string, min: number, max: number) => React.ReactNode }) {
  const rooms = (useSmart().data?.devices ?? []).filter((d) => d.climate && d.enabled);
  const [volts, setVolts] = useState<string | null>(null);
  return (
    <div className="tile">
      <h3>PET MODE</h3>
      <p className="muted small">Turned on and off on the dashboard or on the <Link to="/presence">Presence page</Link>. Use it together with an independent temperature alarm that has its own battery and cellular connection.</p>
      <TextSetting label="Who stays in the RV" hint="Used in alerts: “Please check on the dog immediately.”" value={s.pet_names} max={60} save={(v) => save({ pet_names: v })} />
      {number("pet_high_f", "Too warm (°F)", "Urgent alert.", 60, 110)}
      {number("pet_danger_high_f", "Dangerously warm (°F)", "Critical alert.", 65, 120)}
      {number("pet_low_f", "Too cold (°F)", "Urgent alert.", 0, 70)}
      {number("pet_danger_low_f", "Dangerously cold (°F)", "Critical alert.", -20, 65)}
      {rooms.length > 0 && <fieldset className="nt-phone"><legend>Temperature sensors (none ticked = all rooms)</legend>
        {rooms.map((d) => <label key={d.key} className="check"><input type="checkbox" checked={s.pet_sensors.includes(d.key)}
          onChange={(e) => save({ pet_sensors: e.target.checked ? [...s.pet_sensors, d.key] : s.pet_sensors.filter((k) => k !== d.key) })} /> {d.name}</label>)}</fieldset>}
      <TextSetting label="Air conditioner in Home Assistant" hint="Optional, only read: an entity such as climate.bedroom_ac or a power switch. Atlas warns when it is off or gone while it is warm." value={s.pet_ac_entity} max={255} save={(v) => save({ pet_ac_entity: v })} />
      <label className="at-setting"><span className="grow"><span>Battery low below (volts)</span><small className="muted">0 = don't check.</small></span>
        <input className="nt-number" type="number" step="0.1" min={0} max={60} value={volts ?? s.pet_battery_v} onChange={(e) => setVolts(e.target.value)}
          onBlur={() => { const v = Number(volts); if (volts && Number.isFinite(v) && v !== s.pet_battery_v) save({ pet_battery_v: v }); setVolts(null); }} /></label>
      {number("pet_blind_minutes", "Warn when the temperature is missing for (minutes)", "", 2, 60)}
      {number("pet_stale_minutes", "A reading is too old after (minutes)", "Without any report from the sensor.", 10, 720)}
      {number("pet_repeat_minutes", "Repeat urgent alerts every (minutes)", "Until somebody has seen them.", 1, 60)}
      {number("pet_critical_repeat_minutes", "Repeat critical alerts every (minutes)", "Until the problem is over.", 1, 60)}
      {number("pet_escalate_minutes", "Urgent becomes critical after (minutes)", "When nobody has marked it as seen.", 5, 120)}
    </div>
  );
}

const EMPTY: SetupPerson = { id: null, name: "", user_id: null, mode: "enabled", private: false, devices: [] };

function PeopleTile({ say }: { say: Say }) {
  const q = useSetup(), d = q.data;
  const [edit, setEdit] = useState<SetupPerson | null>(null);
  const body = (p: SetupPerson) => ({ ...p, devices: p.devices.map(({ id, name, macs, tracker, counts }) => ({ id, name, macs, tracker, counts })) });
  const save = useChange((p: SetupPerson) => (p.id ? put<Setup>(`/api/presence/people/${p.id}`, body(p)) : post<Setup>("/api/presence/people", body(p))), say, () => setEdit(null));
  return (
    <div className="tile">
      <h3>PEOPLE AND PHONES</h3>
      <p className="muted small">Only phones chosen here count. TVs, tablets that stay in the RV, appliances and network equipment never do.</p>
      {!d ? <p className="muted">{q.isError ? "Not available." : "Loading…"}</p> : d.people.map((p) => edit?.id === p.id ? null : (
        <div key={p.id} className="list-item">
          <div className="row nt-person"><span className="grow"><strong>{p.name}</strong> <span className="badge">{MODES.find(([m]) => m === p.mode)![1]}</span> {p.private && <span className="badge">Private</span>}</span>
            <button type="button" onClick={() => setEdit(p)}>Edit</button></div>
          {p.devices.map((x) => (
            <div key={x.id} className="small pr-phone"><span className="muted">{x.name}{!x.counts && " (doesn't count)"} · {STATE[x.state ?? "unknown"]}{x.last_seen_at && ` · seen ${secondsAgo(x.last_seen_at)} · ${x.source}`}</span>
              {x.problem && <p className="notice">{x.problem}</p>}
              {x.new_mac && <div className="row"><p className="notice grow">A phone with the same name came with the new address {x.new_mac}. It counts for now.</p>
                <button type="button" disabled={save.isPending} onClick={() => save.mutate({ ...p, devices: p.devices.map((y) => (y.id === x.id ? { ...y, macs: [...y.macs, x.new_mac!] } : y)) })}>It is this phone</button></div>}
            </div>))}
          {!p.devices.length && <p className="small notice">No phone yet.</p>}
        </div>
      ))}
      {d && edit && <Editor key={edit.id ?? "new"} start={edit} setup={d} busy={save.isPending} save={(p) => save.mutate(p)} close={() => setEdit(null)} say={say} />}
      {d && !edit && <div className="row nt-actions"><button type="button" className={d.people.length ? "" : "primary"} onClick={() => setEdit(EMPTY)}>Add a person</button></div>}
      <details><summary>iPhones and private Wi-Fi addresses</summary>
        <p className="small">An iPhone uses a made-up address for each Wi-Fi network. On <strong>Settings › Wi-Fi › (i)</strong> next to the RV's network set <strong>Private Wi-Fi Address</strong> to <strong>Fixed</strong> (or Off), not Rotating, and connect once. If you use several Wi-Fi names in the RV, add the address for each of them to the same phone. When a phone returns with a new address, RVCC recognises it by its name if that name is unique, so “Lukasz's iPhone” is better than “iPhone”.</p></details>
    </div>
  );
}

function Editor({ start, setup, busy, save, close, say }: { start: SetupPerson; setup: Setup; busy: boolean; save: (p: SetupPerson) => void; close: () => void; say: Say }) {
  const [p, setP] = useState(start);
  const [sure, setSure] = useState(false);
  const users = useUsers().data ?? [];
  const taken = setup.people.filter((x) => x.id !== p.id).map((x) => x.user_id);
  const set = (patch: Partial<SetupPerson>) => setP((old) => ({ ...old, ...patch }));
  const phone = (n: number, patch: Partial<Phone>) => set({ devices: p.devices.map((d, i) => (i === n ? { ...d, ...patch } : d)) });
  const remove = useChange(() => api(`/api/presence/people/${p.id}`, { method: "DELETE" }), say, close);
  const used = p.devices.flatMap((d) => d.macs);
  return (
    <form className="at-profile" onSubmit={(e) => { e.preventDefault(); save(p); }}>
      <div className="at-fields">
        <label className="field"><span>Name</span><input required maxLength={80} value={p.name} onChange={(e) => set({ name: e.target.value })} /></label>
        <label className="field"><span>RVCC user (optional)</span>
          <select value={p.user_id ?? ""} onChange={(e) => { const u = users.find((x) => x.id === e.target.value); set({ user_id: u?.id ?? null, name: p.name || u?.display_name || "" }); }}>
            <option value="">None</option>{users.filter((u) => u.is_active && (u.id === p.user_id || !taken.includes(u.id))).map((u) => <option key={u.id} value={u.id}>{u.display_name}</option>)}</select></label>
      </div>
      <Choice label="Presence" hint={MODE_HINT[p.mode]} value={p.mode} options={MODES} onChange={(mode) => set({ mode })} />
      <Switch label="Private" hint="No screen shows others when this person comes and goes. Admins still see the phone on this page." checked={p.private} onChange={(v) => set({ private: v })} />
      <h4>Phones</h4>
      {p.devices.map((d, n) => (
        <fieldset key={n} className="nt-phone"><legend>{d.name || "New phone"}</legend>
          <label className="field"><span>Name</span><input required maxLength={80} value={d.name} onChange={(e) => phone(n, { name: e.target.value })} /></label>
          <Addresses d={d} candidates={setup.candidates} used={used} change={(patch) => phone(n, patch)} />
          <Switch label="Counts" hint="Off for a second phone that usually stays in the RV." checked={d.counts} onChange={(v) => phone(n, { counts: v })} />
          <button type="button" onClick={() => set({ devices: p.devices.filter((_, i) => i !== n) })}>Remove this phone</button>
        </fieldset>
      ))}
      <button type="button" onClick={() => set({ devices: [...p.devices, { id: null, name: p.name ? `${p.name}'s iPhone` : "iPhone", macs: [], tracker: null, counts: true }] })}>Add a phone</button>
      <div className="row nt-actions">
        <button type="submit" className="primary" disabled={busy}>Save</button><button type="button" onClick={close}>Cancel</button>
        {p.id && (sure ? <button type="button" className="danger" disabled={remove.isPending} onClick={() => remove.mutate(undefined)}>Really remove {p.name}</button> : <button type="button" onClick={() => setSure(true)}>Remove</button>)}
      </div>
    </form>
  );
}

function Addresses({ d, candidates, used, change }: { d: Phone; candidates: Candidates; used: string[]; change: (patch: Partial<Phone>) => void }) {
  const [typed, setTyped] = useState("");
  const free = candidates.devices.filter((c) => !used.includes(c.mac));
  const add = (mac: string) => { if (mac.trim()) change({ macs: [...d.macs, mac.trim()] }); setTyped(""); };
  const option = (c: Candidates["devices"][number]) => <option key={c.mac} value={c.mac}>{c.name ?? "No name"} · {c.mac}{c.connected ? " · connected" : ""}{c.private ? " · private address" : ""}</option>;
  return (
    <>
      <div className="field"><span>Wi-Fi addresses</span>
        {d.macs.map((m) => <div key={m} className="row"><code className="grow">{m}</code><button type="button" aria-label={`Remove ${m}`} onClick={() => change({ macs: d.macs.filter((x) => x !== m) })}>Remove</button></div>)}
        <select aria-label="Add a device from the network" value="" onChange={(e) => add(e.target.value)}>
          <option value="">Add from the network…</option>
          <optgroup label="Likely phones">{free.filter((c) => c.likely).map(option)}</optgroup>
          <optgroup label="Everything else">{free.filter((c) => !c.likely).map(option)}</optgroup></select>
        <div className="row"><input className="grow" placeholder="or type it: a4:83:e7:12:34:56" value={typed} onChange={(e) => setTyped(e.target.value)} /><button type="button" disabled={!typed.trim()} onClick={() => add(typed)}>Add</button></div>
      </div>
      {(candidates.trackers.length > 0 || d.tracker) && <label className="field"><span>Home Assistant tracker (optional, only proves that the phone is home)</span>
        <select value={d.tracker ?? ""} onChange={(e) => change({ tracker: e.target.value || null })}>
          <option value="">None</option>{d.tracker && !candidates.trackers.some((t) => t.entity_id === d.tracker) && <option value={d.tracker}>{d.tracker}</option>}
          {candidates.trackers.map((t) => <option key={t.entity_id} value={t.entity_id}>{t.name} ({t.state ?? "unknown"}{t.gps ? ", by GPS: only right while the RV is at the Home Assistant home" : ""})</option>)}</select></label>}
    </>
  );
}
