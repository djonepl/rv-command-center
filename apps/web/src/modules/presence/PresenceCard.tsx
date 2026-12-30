import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { useMe } from "../../core/hooks";
import { Icon } from "../../core/Icon";
import type { CardProps } from "../control_center/cards";
import { announcementsLine, HEADLINE, personDetail, personState, secondsAgo, setPetMode, TONE, useChange, usePresence, usePresenceLiveSync, type Pet, type Presence } from "./data";

/** Moves "12 seconds ago" along while somebody looks at it. */
export function Evaluated({ at }: { at: string | null }) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 5000); return () => clearInterval(t); }, []);
  return <>Last evaluated {secondsAgo(at, now)}</>;
}

export function Headline({ d }: { d: Presence }) {
  return <p className={`pr-head ${TONE[d.state]}`}><span aria-hidden="true">{d.state === "home" ? "●" : d.state === "away" ? "○" : "?"}</span> {HEADLINE[d.state]}
    {d.override && <span className="badge">Set by hand</span>}</p>;
}

export function People({ d, sources = false }: { d: Presence; sources?: boolean }) {
  return (
    <ul className="pr-people">
      {d.people.map((p) => (
        <li key={p.id} className="row">
          <span className="grow"><strong>{p.name}</strong><small className="muted">{personDetail(p)}{sources && !p.hidden && p.last_seen_at && p.source ? ` · last seen ${secondsAgo(p.last_seen_at)} · ${p.source}` : ""}</small></span>
          <span className={p.hidden ? "muted" : TONE[p.state ?? "unknown"]}>{personState(p)}</span>
        </li>
      ))}
    </ul>
  );
}

/** Turning it off takes a second tap, because it may be what keeps somebody safe. */
export function PetSwitch({ pet, disabled }: { pet: Pet; disabled: boolean }) {
  const [sure, setSure] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const change = useChange(setPetMode, setMsg, () => setSure(false));
  return (
    <>
      <div className="row pr-pet">
        <Icon name="paw" /><span className="grow"><strong>Pet Mode</strong> <span className={pet.on ? (pet.problems.length ? "error" : "good") : "muted"}>{pet.on ? (pet.problems.length ? "Needs attention" : "On") : "Off"}</span></span>
        {sure ? <><button type="button" className="danger" disabled={change.isPending} onClick={() => change.mutate(false)}>Really turn off</button><button type="button" onClick={() => setSure(false)}>Keep on</button></>
          : <button type="button" disabled={disabled || change.isPending} onClick={() => (pet.on ? setSure(true) : change.mutate(true))}>{pet.on ? "Turn off" : "Turn on"}</button>}
      </div>
      {msg && <p className="error small" role="alert">{msg}</p>}
    </>
  );
}

export function PresenceCard({ kiosk }: CardProps) {
  usePresenceLiveSync();
  const q = usePresence(), d = q.data;
  const admin = useMe().data?.role === "admin";
  if (d && d.state === "unset" && !d.people.length && !d.pet.on && !(admin && !kiosk)) return null;
  const where = d && announcementsLine(d);
  return (
    <section className="tile cc-card pr-card">
      <header className="cc-card-head"><h3><Link to="/presence">HOUSEHOLD PRESENCE</Link></h3><Link to="/presence" className="cc-more" aria-label="Open Presence">›</Link></header>
      {!d || !where ? <p className="muted cc-empty">{q.isError ? "Presence unavailable." : "Loading…"}</p> : (
        <>
          {d.state === "unset" ? <p className="muted">Tell RVCC whose phones count, and Atlas stays quiet on the speakers while nobody is home. {admin && <Link to="/settings/presence">Set up</Link>}</p> : (
            <>
              <Headline d={d} />
              <People d={d} />
              <p className="pr-where"><span className="muted">Atlas announcements:</span> <strong>{where.where}</strong>{where.note && <><br /><small className="muted">{where.note}</small></>}</p>
              {!d.health.ok && <p className="small notice">{d.health.text}.</p>}
            </>
          )}
          <PetSwitch pet={d.pet} disabled={!d.can_change} />
          {d.pet.on && d.pet.problems.map((p) => <p key={p.kind} className={`small ${p.severity === "warning" ? "notice" : "error"}`}>{p.text}</p>)}
          {d.pet.on && !d.pet.problems.length && d.pet.rooms.length > 0 && <p className="small muted">{d.pet.rooms.map((r) => `${r.name} ${r.temperature}`).join(" · ")}</p>}
          {d.state !== "unset" && <p className="small muted pr-when"><Evaluated at={d.evaluated_at} /></p>}
        </>
      )}
    </section>
  );
}
