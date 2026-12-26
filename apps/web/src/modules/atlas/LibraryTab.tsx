import { useState } from "react";
import { api, patch, post } from "../../core/api";
import { ago } from "../control_center/format";
import { resultText } from "../announcements/data";
import type { Delivery } from "../announcements/types";
import { SOURCE_LABEL, characterLabel, fillExample, groupEvents, useAtlasAction, useEvents, useIntelligence, useTemplates } from "./data";
import type { EventInfo, EventList, Template, Trait } from "./types";

const enc = encodeURIComponent;

/** Every phrase Atlas may use, per event: edit, turn off, listen, add, generate, approve. */
export function LibraryTab() {
  const events = useEvents().data;
  const [picked, setPicked] = useState<string | null>(null);
  const [filter, setFilter] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const restore = useAtlasAction((_: void) => post<{ restored: number }>("/api/atlas/templates/restore", {}), setMsg,
    (r) => setMsg(r.restored ? `${r.restored} built-in phrase${r.restored === 1 ? " is" : "s are"} back as shipped.` : "All built-in phrases were already as shipped."));
  if (!events) return <p className="muted">Loading…</p>;
  const event = events.items.find((e) => e.id === picked);
  if (event) return <EventPhrases key={event.id} event={event} events={events} onBack={() => setPicked(null)} />;
  const pending = events.items.some((e) => e.counts.pending > 0);
  return (
    <>
      {msg && <p className="notice small" role="status">{msg}</p>}
      {pending && <Pending events={events} />}
      <div className="row at-tools">
        <input className="grow" type="search" aria-label="Find an event" placeholder="Find an event" value={filter} onChange={(e) => setFilter(e.target.value)} />
        <button type="button" disabled={restore.isPending} onClick={() => window.confirm("Put every built-in phrase back as shipped? Your changes to built-in phrases are lost. Your own and generated phrases stay.") && restore.mutate()}>Restore built-in phrases</button>
      </div>
      <div className="at-events">
        {groupEvents(events, filter).map(([label, items]) => (
          <div key={label} className="tile">
            <h3>{label.toUpperCase()}</h3>
            {items.map((e) => (
              <button key={e.id} type="button" className="at-event" onClick={() => { setPicked(e.id); setMsg(null); }}>
                <span className="grow">{e.label}{!e.builtin && <span className="badge">New</span>}</span>
                <span className="muted small">{e.counts.active || (e.builtin ? 0 : "general phrases")}{e.counts.pending > 0 && <span className="notice"> · {e.counts.pending} to approve</span>}</span>
              </button>
            ))}
          </div>
        ))}
      </div>
    </>
  );
}

function Pending({ events }: { events: EventList }) {
  const q = useTemplates("status=pending");
  const [msg, setMsg] = useState<string | null>(null);
  return (
    <div className="tile notice-box">
      <h3>WAITING FOR YOUR APPROVAL</h3>
      <p className="muted small">Generated phrases are never spoken before you approve them.</p>
      {msg && <p className="notice small" role="status">{msg}</p>}
      {q.data?.items.map((t) => <Phrase key={t.id} t={t} event={events.items.find((e) => e.id === t.event_id)} events={events} onMessage={setMsg} named />)}
    </div>
  );
}

function EventPhrases({ event, events, onBack }: { event: EventInfo; events: EventList; onBack: () => void }) {
  const q = useTemplates(`event_id=${enc(event.id)}`);
  const ai = useIntelligence().data;
  const [msg, setMsg] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [about, setAbout] = useState("");
  const generate = useAtlasAction((_: void) => post<{ created: Template[]; rejected: { text: string; why: string }[] }>("/api/atlas/templates/generate",
    { event_id: event.id, description: about.trim() || null }), setMsg, (r) => setMsg(`${r.created.length} new phrase${r.created.length === 1 ? "" : "s"} waiting for your approval.`
      + (r.rejected.length ? ` ${r.rejected.length} didn't pass the checks: ${r.rejected[0].why}` : "")));
  const items = q.data?.items;
  return (
    <>
      <div className="row at-tools"><button type="button" onClick={onBack}>‹ All events</button><h2 className="grow">{event.label}</h2></div>
      <div className="tile">
        <p>{event.about}</p>
        <details className="small"><summary>Placeholders for this event</summary>
          <ul className="at-placeholders">{event.placeholders.map((p) => <li key={p.name}><code>{`{${p.name}}`}</code> {p.meaning}{p.required && <strong> (required)</strong>}</li>)}</ul></details>
        {event.private && <label className="field"><span>Description for OpenAI</span>
          <input value={about} maxLength={300} placeholder="In neutral words, for example: A storage compartment is getting too warm." onChange={(e) => setAbout(e.target.value)} />
          <small className="muted">You named this event yourself, so only this description is sent. Leave out names, places and numbers.</small></label>}
        <div className="row">
          <button type="button" className="primary" onClick={() => { setAdding(true); setMsg(null); }}>Add a phrase</button>
          <button type="button" disabled={!ai?.ready || generate.isPending || event.id === "own.message" || (event.private && !about.trim())} onClick={() => { setMsg(null); generate.mutate(); }}>
            {generate.isPending ? "Generating…" : "Generate more with AI"}</button>
          {ai && !ai.ready && <span className="muted small">{ai.blocked?.message}</span>}
        </div>
        {msg && <p className="notice small" role="status">{msg}</p>}
      </div>
      {adding && <div className="tile"><h3>NEW PHRASE</h3><Editor event={event} events={events} onMessage={setMsg} onClose={() => setAdding(false)} /></div>}
      <div className="tile list">
        {!items ? <p className="muted">Loading…</p> : items.length === 0
          ? <p className="muted">No phrases of its own yet. Atlas uses general ones for this event.</p>
          : items.map((t) => <Phrase key={t.id} t={t} event={event} events={events} onMessage={setMsg} />)}
      </div>
    </>
  );
}

function useListen(onMessage: (m: string | null) => void) {
  return useAtlasAction((b: { event_id: string; text: string }) => post<{ deliveries: Delivery[] }>("/api/atlas/listen", b), onMessage, (r) => onMessage(resultText(r.deliveries)));
}

function Phrase({ t, event, events, onMessage, named = false }: { t: Template; event: EventInfo | undefined; events: EventList; onMessage: (m: string | null) => void; named?: boolean }) {
  const [editing, setEditing] = useState(false);
  const url = `/api/atlas/templates/${t.id}`;
  const change = useAtlasAction((b: { enabled: boolean }) => patch(url, b), onMessage);
  const review = useAtlasAction((approve: boolean) => post(`${url}/review`, { approve }), onMessage);
  const remove = useAtlasAction((_: void) => api(url, { method: "DELETE" }), onMessage);
  const restore = useAtlasAction((_: void) => post("/api/atlas/templates/restore", { template_id: t.id }), onMessage);
  const listen = useListen(onMessage);
  if (editing && event) return <div className="at-phrase"><Editor event={event} events={events} template={t} onMessage={onMessage} onClose={() => setEditing(false)} /></div>;
  const off = !t.enabled || t.status === "rejected";
  const facts = [named ? event?.label : null, SOURCE_LABEL[t.source] + (t.edited ? ", edited" : ""), characterLabel(t.intensity),
    ...t.conditions.map((c) => events.conditions[c] ?? c), t.usage_count ? `said ${t.usage_count}×, last ${ago(t.last_used_at)}` : "not said yet"].filter(Boolean);
  return (
    <div className="at-phrase">
      <div className={off ? "muted" : ""}>“{t.example ?? t.text}”</div>
      <div className="muted small">{t.status === "pending" && <span className="badge lvl-warning">Waiting for approval</span>}{t.status === "rejected" && <span className="badge">Rejected</span>} {facts.join(" · ")}</div>
      <div className="row small">
        {t.source === "ai" && t.status !== "approved" && <button type="button" className="primary" disabled={review.isPending} onClick={() => review.mutate(true)}>Approve</button>}
        {t.source === "ai" && t.status === "pending" && <button type="button" disabled={review.isPending} onClick={() => review.mutate(false)}>Reject</button>}
        <button type="button" disabled={listen.isPending} onClick={() => listen.mutate({ event_id: t.event_id, text: t.text })}>Listen</button>
        <button type="button" onClick={() => setEditing(true)}>Edit</button>
        {t.source === "builtin" && t.edited && <button type="button" disabled={restore.isPending} onClick={() => restore.mutate()}>Restore</button>}
        {t.source !== "builtin" && <button type="button" disabled={remove.isPending} onClick={() => window.confirm("Delete this phrase?") && remove.mutate()}>Delete</button>}
        {t.status === "approved" && <label className="check at-use"><input type="checkbox" role="switch" checked={t.enabled} disabled={change.isPending} onChange={(e) => change.mutate({ enabled: e.target.checked })} /> In use</label>}
      </div>
    </div>
  );
}

const TRAIT_LABEL: Record<Trait, string> = { humor: "Humor", curiosity: "Curiosity", enthusiasm: "Enthusiasm" };

function Editor({ event, events, template, onMessage, onClose }: { event: EventInfo; events: EventList; template?: Template; onMessage: (m: string | null) => void; onClose: () => void }) {
  const required = event.placeholders.filter((p) => p.required).map((p) => `{${p.name}} `).join("");
  const [text, setText] = useState(template?.text ?? required);
  const [intensity, setIntensity] = useState(template?.intensity ?? 50);
  const [traits, setTraits] = useState<Trait[]>(template?.traits ?? []);
  const [conditions, setConditions] = useState<string[]>(template?.conditions ?? []);
  const body = { text, intensity, traits, conditions };
  const save = useAtlasAction((_: void) => (template ? patch(`/api/atlas/templates/${template.id}`, body)
    : post("/api/atlas/templates", { event_id: template ? undefined : event.id, ...body })), onMessage, onClose);
  const listen = useListen(onMessage);
  const flip = <T,>(list: T[], v: T, on: boolean) => (on ? [...list, v] : list.filter((x) => x !== v));
  return (
    <form className="at-editor" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
      <label className="field"><span>Text</span><textarea rows={3} maxLength={240} value={text} onChange={(e) => setText(e.target.value)} /></label>
      <div className="row small">{event.placeholders.map((p) => <button key={p.name} type="button" title={p.meaning} onClick={() => setText(`${text.trimEnd()} {${p.name}}`)}>{`{${p.name}}`}</button>)}</div>
      <p className="at-preview">“{fillExample(text, event)}”</p>
      <label className="field"><span>Character: {intensity}% ({characterLabel(intensity)})</span>
        <input type="range" min={0} max={100} step={5} value={intensity} onChange={(e) => setIntensity(Number(e.target.value))} /></label>
      <div className="row small">{events.traits.map((t) => <label key={t} className="check"><input type="checkbox" checked={traits.includes(t)} onChange={(e) => setTraits(flip(traits, t, e.target.checked))} /> {TRAIT_LABEL[t]}</label>)}</div>
      <details className="small"><summary>Only use it in some situations{conditions.length ? ` (${conditions.length})` : ""}</summary>
        <div className="at-conditions">{Object.entries(events.conditions).map(([k, label]) => <label key={k} className="check"><input type="checkbox" checked={conditions.includes(k)} onChange={(e) => setConditions(flip(conditions, k, e.target.checked))} /> {label}</label>)}</div></details>
      <div className="row">
        <button className="primary" disabled={!text.trim() || save.isPending}>Save</button>
        <button type="button" disabled={!text.trim() || listen.isPending} onClick={() => listen.mutate({ event_id: event.id, text })}>Listen</button>
        <button type="button" onClick={onClose}>Cancel</button>
      </div>
    </form>
  );
}
