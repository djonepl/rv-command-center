import { useState } from "react";
import { Link } from "react-router-dom";
import { api, post, put } from "../../core/api";
import { useMe } from "../../core/hooks";
import { PageHeader } from "../../core/PageHeader";
import { Switch } from "../atlas/AtlasPage";
import { Evaluated, Headline, People, PetSwitch } from "./PresenceCard";
import { announcementsLine, clock, secondsAgo, useChange, useHistory, usePresence, usePresenceLiveSync, type Look, type Pet, type Presence } from "./data";

export function PresencePage() {
  usePresenceLiveSync();
  const [msg, setMsg] = useState<string | null>(null);
  const q = usePresence(), d = q.data;
  const admin = useMe().data?.role === "admin";
  if (!d) return <p className="muted">{q.isError ? "Presence is not available." : "Loading…"}</p>;
  return (
    <section className="nt-page">
      <PageHeader title="Household presence">{admin && <Link to="/settings/presence" className="button-link">Settings</Link>}</PageHeader>
      {msg && <p className="notice small" role="status">{msg}</p>}
      <Now d={d} admin={admin} onMessage={setMsg} />
      <PetTile pet={d.pet} canChange={d.can_change} />
      {d.can_change && <CheckNow onMessage={setMsg} />}
      <History />
    </section>
  );
}

function Now({ d, admin, onMessage }: { d: Presence; admin: boolean; onMessage: (m: string | null) => void }) {
  const [hours, setHours] = useState<string>("");
  const set = useChange((state: "home" | "away") => post<Presence>("/api/presence/override", { state, minutes: hours ? Number(hours) * 60 : null }), onMessage);
  const clear = useChange(() => api<Presence>("/api/presence/override", { method: "DELETE" }), onMessage);
  const hide = useChange((on: boolean) => put<Presence>("/api/presence/privacy", { on }), onMessage);
  const me = d.people.find((p) => p.mine);
  const where = announcementsLine(d);
  if (d.state === "unset" && !d.people.length) return (
    <div className="tile"><h3>WHO IS HOME</h3>
      <p>Nobody's phone counts yet, so Atlas speaks as always.</p>
      {admin ? <p><Link to="/settings/presence" className="button-link">Choose phones</Link></p> : <p className="muted small">An admin can choose the phones under Settings › Presence.</p>}</div>
  );
  return (
    <div className="tile">
      <h3>WHO IS HOME</h3>
      <Headline d={d} />
      <People d={d} sources />
      <dl className="an-facts small">
        <div><dt>Atlas announcements</dt><dd>{where.where}</dd></div>
        <div><dt>{d.state === "home" ? "Home since" : d.state === "away" ? "Away since" : "Since"}</dt><dd>{d.state === "away" && d.left_at ? clock(d.left_at) : d.since ? clock(d.since) : "—"}</dd></div>
        <div><dt>Monitoring</dt><dd className={d.health.ok ? "good" : "notice"}>{d.health.text}</dd></div>
        {d.health.sources.filter((s) => s.id !== "ha").map((s) => <div key={s.id}><dt>{s.name}</dt><dd>{s.working ? `Read ${secondsAgo(s.at)}` : "No current list"}</dd></div>)}
      </dl>
      {where.note && <p className="small muted">{where.note}</p>}
      {d.can_change && (d.override ? (
        <div className="row"><p className="grow small">Set to {d.override.state === "home" ? "Home" : "Away"} by {d.override.by}{d.override.until && `, until ${clock(d.override.until)}`}.</p>
          <button type="button" disabled={clear.isPending} onClick={() => clear.mutate(undefined)}>Back to automatic</button></div>
      ) : (
        <div className="row pr-override"><span className="grow small muted">Set it by hand, for example for a guest without a phone in the list</span>
          <select aria-label="For how long" value={hours} onChange={(e) => setHours(e.target.value)}>
            <option value="">for {d.override_hours} h</option>{[1, 2, 8, 12, 24, 72].filter((h) => h !== d.override_hours).map((h) => <option key={h} value={h}>for {h} h</option>)}</select>
          <button type="button" disabled={set.isPending} onClick={() => set.mutate("home")}>Home</button>
          <button type="button" disabled={set.isPending} onClick={() => set.mutate("away")}>Away</button></div>
      ))}
      {me && <Switch label="Keep my coming and going private" hint="Others only see your name. You still count, and admins see the state of your phone under Settings." checked={me.private} disabled={hide.isPending} onChange={(v) => hide.mutate(v)} />}
      <p className="small muted pr-when"><Evaluated at={d.evaluated_at} /></p>
    </div>
  );
}

function PetTile({ pet, canChange }: { pet: Pet; canChange: boolean }) {
  return (
    <div className="tile">
      <h3>PET MODE</h3>
      <PetSwitch pet={pet} disabled={!canChange} />
      {pet.on ? (
        <>
          {pet.problems.map((p) => <p key={p.kind} className={p.severity === "warning" ? "notice" : "error"}>{p.text}</p>)}
          <dl className="an-facts small">
            {pet.rooms.map((r) => <div key={r.name}><dt>{r.name}</dt><dd>{r.temperature}</dd></div>)}
            {!pet.rooms.length && <div><dt>Temperature</dt><dd className="error">Not available</dd></div>}
            <div><dt>Shore power</dt><dd className={pet.shore === false ? "error" : ""}>{pet.shore === null ? "Not known" : pet.shore ? "On" : "Off"}</dd></div>
            <div><dt>Battery</dt><dd>{pet.battery_v === null ? "Not known" : `${pet.battery_v.toFixed(1)} V`}</dd></div>
            {pet.ac !== null && <div><dt>Air conditioner</dt><dd>{pet.ac.replace(/_/g, " ")}</dd></div>}
            <div><dt>On since</dt><dd>{pet.since ? `${clock(pet.since)}, ${pet.by}` : "—"}</dd></div>
            <div><dt>Last check</dt><dd>{secondsAgo(pet.checked_at)}</dd></div>
          </dl>
        </>
      ) : <p className="muted small">For when an animal stays in the RV. Atlas watches the temperature (alerts below {pet.limits[0]} and above {pet.limits[1]}), shore power, the inverter and the battery, and keeps alerting your phone until somebody reacts. It stays on until a person turns it off.</p>}
      {pet.gaps.map((g) => <p key={g} className="small notice">{g}</p>)}
      <p className="small muted"><strong>This does not replace an independent temperature alarm.</strong> If the RV loses its internet connection, Home Assistant or all power, no alert can get out. Use a separate monitor with its own battery and cellular connection as well.</p>
    </div>
  );
}

function CheckNow({ onMessage }: { onMessage: (m: string | null) => void }) {
  const [r, setR] = useState<Look | null>(null);
  const look = useChange(() => post<Look>("/api/presence/check"), onMessage, setR);
  return (
    <div className="tile">
      <h3>BEFORE YOU LEAVE</h3>
      <div className="row"><p className="grow small muted">The same look around that Atlas takes once everyone is away. It only reads. Nothing is moved or switched.</p>
        <button type="button" disabled={look.isPending} onClick={() => look.mutate(undefined)}>{look.isPending ? "Looking…" : "Check now"}</button></div>
      {r && (
        <div role="status">
          {r.findings.map((f) => <p key={f.text} className="notice">{f.text}</p>)}
          {!r.findings.length && <p className="good">Nothing found that needs attention.</p>}
          <p className="small muted">Checked: {r.checked.join(", ") || "nothing"}.{r.unchecked.length > 0 && <span className="notice"> Not available right now: {r.unchecked.join(", ")}.</span>}</p>
        </div>
      )}
    </div>
  );
}

function History() {
  const [limit, setLimit] = useState(15);
  const h = useHistory(limit).data;
  return (
    <div className="tile">
      <h3>HISTORY</h3>
      {!h ? <p className="muted">Loading…</p> : !h.items.length ? <p className="muted">Nothing yet.</p> : (
        <ul className="pr-history">{h.items.map((e) => (
          <li key={e.id}><small className="muted">{clock(e.at)}</small>
            <span>{e.kind === "departure" ? "Look around: " : e.kind === "welcome" ? "Welcome home: " : ""}{e.text}
              {!!e.detail.unchecked?.length && <small className="muted"> Could not check: {e.detail.unchecked.join(", ")}.</small>}</span></li>))}</ul>
      )}
      {h?.more && <button type="button" onClick={() => setLimit(limit + 40)}>Show more</button>}
    </div>
  );
}
