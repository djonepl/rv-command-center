import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, errorMessage, OfflineError, post } from "../../core/api";
import { useMe } from "../../core/hooks";
import { PageHeader } from "../../core/PageHeader";
import { atLeast } from "../../core/types";
import { createHold } from "./hold";
import { AwningPicture } from "./Views";
import { useAwnings, when } from "./data";
import type { Awning, CommandItem, ControlState, Key } from "./types";

const URL = "/api/awnings/control", STATE = ["awnings-control", "state"], LOG = ["awnings-control", "log"];
/** An answer that takes longer is no use to somebody holding a button. */
const quick = <T,>(path: string, json: unknown = {}) => api<T>(`${URL}${path}`, { method: "POST", json, signal: AbortSignal.timeout(1000), keepalive: true });

const PHASE: Record<ControlState["phase"], string> = {
  idle: "Standing still", starting: "Starting…", moving: "Retracting now", stopping: "Stopping…", fault: "THE MOTOR DOES NOT REPORT THAT IT STOPPED",
};
const ACTION: Record<CommandItem["action"], string> = { arm: "Watching confirmed", retract: "Retract", stop: "STOP" };
const WHY: Record<string, string> = {
  not_allowed: "not an administrator", disabled: "real motors are off", not_armed: "watching not confirmed", busy: "another press was active",
  ended: "press had already ended", just_stopped: "right after STOP",
};
export function commandText(c: CommandItem): string {
  if (c.outcome === "refused") return `Refused: ${WHY[c.why ?? ""] ?? c.why}`;
  if (c.outcome === "running") return "Running";
  const end = [c.outcome_text, c.seconds !== null && `after ${c.seconds.toFixed(1)} s`].filter(Boolean).join(" ");
  return `${end || "Done"}${c.stop_confirmed === false ? ". The motor did not confirm that it stopped" : ""}`;
}

function CommandLog({ tz }: { tz: string }) {
  const [limit, setLimit] = useState(15);
  const q = useQuery<{ items: CommandItem[]; more: boolean }>({ queryKey: [...LOG, limit], queryFn: () => api(`${URL}/log?limit=${limit}`), placeholderData: (p) => p });
  return (
    <section className="tile">
      <header className="cc-card-head"><h3>COMMAND LOG</h3></header>
      {q.isError && <p className="error small">{errorMessage(q.error)}</p>}
      {q.data?.items.length === 0 && <p className="muted">Nothing yet. Every command is recorded here, also refused ones, and is never deleted.</p>}
      <ul className="aw-history">
        {q.data?.items.map((c) => (
          <li key={c.id}>
            <span className="aw-e-main"><strong>{ACTION[c.action] ?? c.action}{c.awning === "both" ? "" : `, ${c.awning}`}</strong> {commandText(c)}<span className="muted">{c.practice ? " · practice" : " · real awning"}{c.by && ` · ${c.by}`}</span></span>
            <span className="muted small nowrap">{when(c.at, tz)}</span>
          </li>
        ))}
      </ul>
      {q.data?.more && limit < 500 && <button type="button" onClick={() => setLimit(Math.min(500, limit + 50))}>Show older</button>}
    </section>
  );
}

function Controls({ awnings, tz }: { awnings: Awning[]; tz: string }) {
  const qc = useQueryClient();
  const [key, setKey] = useState<Key>(awnings[0].key), [held, setHeld] = useState(false), [error, setError] = useState<string | null>(null);
  const q = useQuery<ControlState>({ queryKey: STATE, queryFn: () => api(URL, { signal: AbortSignal.timeout(3000) }), refetchInterval: held ? false : 700, retry: false, networkMode: "always" });
  const [cut, setCut] = useState(0);
  const s = q.data, mine = s?.awnings.find((a) => a.key === key), a = awnings.find((x) => x.key === key)!;
  const put = (d: ControlState) => qc.setQueryData(STATE, d);
  const over = () => { qc.invalidateQueries({ queryKey: ["awnings-control"] }); setTimeout(() => qc.invalidateQueries({ queryKey: LOG }), 1500); };

  const target = useRef(key);
  target.current = key;
  const [hold] = useState(() => createHold({
    start: async (press) => put(await quick<ControlState>("/hold", { awning: target.current, practice: true, press, direction: "retract" })),
    renew: async (press, seq) => put(await quick<ControlState>("/renew", { press, seq })),
    release: (press) => quick("/release", { press }),
    ended: (e) => {
      setHeld(false);
      if (e instanceof OfflineError) { setCut(Date.now()); setError("The connection was lost while the button was held. The server stops the motor by itself when it hears nothing."); }
      else if (e) setError(errorMessage(e));
      over();
    },
  }));
  useEffect(() => {
    // Whatever takes the page away from the person takes the finger off the button.
    const off = () => hold.up(), hidden = () => { if (document.hidden) hold.up(); };
    const names = ["blur", "pagehide", "pointerup", "pointercancel"] as const;
    names.forEach((n) => window.addEventListener(n, off));
    document.addEventListener("visibilitychange", hidden);
    return () => { names.forEach((n) => window.removeEventListener(n, off)); document.removeEventListener("visibilitychange", hidden); hold.up(); };
  }, [hold]);
  const down = () => { setError(null); setHeld(true); void hold.down(); };

  const stop = useMutation({ networkMode: "always", mutationFn: () => { hold.up(); return quick("/stop"); }, onSuccess: () => setError(null), onError: () => setError("STOP did not reach RVCC. With a real awning: use the factory switch now."), onSettled: over });
  const arm = useMutation({ networkMode: "always", mutationFn: () => post<ControlState>(`${URL}/arm`, { awning: key, practice: true, watching: true }), onSuccess: (d) => { setError(null); put(d); qc.invalidateQueries({ queryKey: LOG }); }, onError: (e) => setError(errorMessage(e)) });
  const scenario = useMutation({ networkMode: "always", mutationFn: (x: string) => post<ControlState>(`${URL}/scenario`, { scenario: x }), onSuccess: (d) => { setError(null); put(d); }, onError: (e) => setError(errorMessage(e)) });

  if (!s || !mine) return <p className="muted">{q.isError ? errorMessage(q.error) : "Loading…"}</p>;
  const lost = q.isError || cut > q.dataUpdatedAt, moving = s.phase === "starting" || s.phase === "moving", bad = lost || s.phase === "fault", other = s.press && s.press.awning !== key;
  return (
    <>
      <div className="aw-ctl">
        <section className="tile">
          <div className="seg">{awnings.map((x) => <button key={x.key} type="button" disabled={s.phase !== "idle" || held} className={x.key === key ? "primary" : ""} aria-pressed={x.key === key} onClick={() => setKey(x.key)}>{x.name}</button>)}</div>
          <AwningPicture a={{ ...a, name: `Simulated ${a.name}`, status: mine.position > 98 ? "extended" : "partial", position: mine.position, confidence: "estimated", motor: mine.motor }} now={0} />
          <div className={`aw-phase ${bad ? "bad" : moving ? "on" : ""}`} role="status">
            <i aria-hidden="true" />
            <span><strong>{lost ? "No connection to RVCC" : `${PHASE[s.phase]}${other && s.phase !== "idle" ? ` (${s.press!.awning} awning)` : ""}`}</strong>
              <span className="small muted">Simulated position ≈ {Math.round(mine.position)}%{s.press && ` · ${s.press.seconds.toFixed(1)} s`}</span></span>
          </div>
          {bad && <p className="error" role="alert">With a real awning: use the factory switch, or cut the power to the awning.</p>}
          <p className={`small ${lost ? "error" : "good aw-link-ok"}`}><span aria-hidden="true">●</span> {lost ? "Connection lost" : "Connected"}. The server stops the motor when it hears nothing from this device for {s.lease_seconds} seconds.</p>
        </section>
        <section className="tile">
          <label className="aw-watching"><input type="checkbox" checked={mine.armed} disabled={mine.armed || arm.isPending || s.phase !== "idle"} onChange={() => arm.mutate()} />
            <span>I can see the {key} awning, and nobody is near it.{mine.armed && s.phase === "idle" && <span className="muted small"> Holds for {s.armed_seconds} s.</span>}</span></label>
          <button type="button" className={`aw-hold ${held ? "held" : ""}`} disabled={!held && (!mine.armed || s.phase !== "idle" || lost)}
            onPointerDown={(e) => { if (e.button === 0 && e.isPrimary) { try { e.currentTarget.setPointerCapture(e.pointerId); } catch { /* released already */ } down(); } }} onPointerUp={() => hold.up()} onPointerCancel={() => hold.up()} onLostPointerCapture={() => hold.up()}
            onKeyDown={(e) => { if ((e.key === " " || e.key === "Enter") && !e.repeat) { e.preventDefault(); down(); } }} onKeyUp={() => hold.up()} onBlur={() => hold.up()} onContextMenu={(e) => e.preventDefault()}>
            {held ? "Retracting. Let go to stop" : "Press and hold to retract"}
          </button>
          <button type="button" className="aw-stop" onPointerDown={() => stop.mutate()} onClick={(e) => { if (e.detail === 0) stop.mutate(); }}>STOP</button>
          {error && <p className="error" role="alert">{error}</p>}
          {!held && s.press?.end_text && <p className="notice small">{s.press.end_text}.</p>}
          <p className="small muted">There is no limit switch. Let go when you see that the awning is all the way in: RVCC cannot tell.</p>
        </section>
      </div>
      <section className="tile">
        <header className="cc-card-head"><h3>TRY WHAT GOES WRONG</h3></header>
        <label className="field"><span>What the simulated motor does</span>
          <select value={s.scenario} disabled={moving || scenario.isPending} onChange={(e) => scenario.mutate(e.target.value)}>{s.scenarios.map((x) => <option key={x.id} value={x.id}>{x.text}</option>)}</select></label>
        <button type="button" disabled={moving || scenario.isPending} onClick={() => scenario.mutate(s.scenario)}>Put both awnings back out</button>
      </section>
      <section className="tile">
        <header className="cc-card-head"><h3>BEFORE REAL MOTORS</h3></header>
        <ul className="aw-gates">{s.gates.map((g) => <li key={g.id}><span className={g.ok ? "good" : "notice"}>{g.ok ? "✓ Shown" : "○ Not shown yet"}</span> · {g.text}</li>)}</ul>
        <p className="muted small">These cannot be ticked in the app. Real control needs a new version of RVCC after the tests at the RV.</p>
      </section>
      <CommandLog tz={tz} />
    </>
  );
}

/** Supervised retraction, with simulated awnings. The server has no way to a real motor. */
export function ControlPage() {
  const me = useMe().data, q = useAwnings(), d = q.data;
  return (
    <section className="aw-page">
      <p><Link to="/awnings">← Awnings</Link></p>
      <PageHeader title="Practice awning controls" />
      <div className="aw-practice"><p><strong>Practice only. Nothing outside moves.</strong></p><p className="small">The awnings on this page are simulated. RVCC cannot move the real ones, whatever you press here.</p></div>
      {!me || !d ? <p className="muted">{q.isError ? errorMessage(q.error) : "Loading…"}</p> : !atLeast(me.role, "admin") ? <p className="tile muted">Only an administrator may use the awning controls.</p>
        : d.awnings.length === 0 ? <p className="tile muted">No awning is set up yet.</p> : <Controls awnings={d.awnings} tz={d.timezone} />}
    </section>
  );
}
