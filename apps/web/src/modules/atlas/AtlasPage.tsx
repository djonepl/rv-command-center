import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../core/api";
import { PageHeader } from "../../core/PageHeader";
import { AtlasVoice } from "../announcements/AtlasVoice";
import type { DestinationConfig } from "../announcements/types";
import { ago } from "../control_center/format";
import { characterLabel, heardOn, useActivity, useAtlasContext, useAtlasOverview, useAtlasSettings } from "./data";
import { TalkTab } from "./chat/TalkTab";
import { FamilyTab } from "./FamilyTab";
import { IntelligenceTab } from "./IntelligenceTab";
import { LibraryTab } from "./LibraryTab";
import type { Amount, AtlasSettings } from "./types";

const TABS: [string, string][] = [["general", "General"], ["talk", "Talk to Atlas"], ["personality", "Personality"], ["library", "Announcement library"],
  ["family", "Family profiles"], ["intelligence", "Intelligence"], ["voice", "Voice and playback"], ["activity", "Activity history"]];

/** Settings › Atlas: who Atlas is, what he may say, whom he knows, and what he said. */
export function AtlasPage() {
  const [params, setParams] = useSearchParams();
  const tab = params.get("tab") ?? "general";
  const pending = useAtlasOverview().data?.templates.pending ?? 0;
  const tabs = useRef<HTMLElement>(null);
  useEffect(() => { // on a phone the chosen tab can be outside the visible part
    const nav = tabs.current, a = nav?.querySelector<HTMLElement>(".active");
    if (nav && a) nav.scrollLeft = a.offsetLeft - nav.offsetLeft - (nav.clientWidth - a.offsetWidth) / 2;
  }, [tab]);
  return (
    <section className="at-page">
      <PageHeader title="Atlas" />
      <nav ref={tabs} className="tabs net-tabs" aria-label="Atlas sections">
        {TABS.map(([k, label]) => (
          <a key={k} href={`?tab=${k}`} className={tab === k ? "active" : ""} aria-current={tab === k ? "page" : undefined}
            onClick={(e) => { e.preventDefault(); setParams(k === "general" ? {} : { tab: k }); }}>
            {label}{k === "library" && pending > 0 ? ` (${pending})` : ""}</a>
        ))}
      </nav>
      {tab === "general" && <GeneralTab />}
      {tab === "talk" && <TalkTab />}
      {tab === "personality" && <PersonalityTab />}
      {tab === "library" && <LibraryTab />}
      {tab === "family" && <FamilyTab />}
      {tab === "intelligence" && <IntelligenceTab />}
      {tab === "voice" && <VoiceTab />}
      {tab === "activity" && <ActivityTab />}
    </section>
  );
}

type Save = (patch: Partial<AtlasSettings>) => void;

export function Switch({ label, hint, checked, onChange, disabled }: { label: string; hint?: string; checked: boolean; onChange: (on: boolean) => void; disabled?: boolean }) {
  return (
    <label className="at-setting">
      <span className="grow"><span>{label}</span>{hint && <small className="muted">{hint}</small>}</span>
      <input type="checkbox" role="switch" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} />
    </label>
  );
}

export function Choice<T extends string>({ label, hint, value, options, onChange }: { label: string; hint?: string; value: T; options: [T, string][]; onChange: (v: T) => void }) {
  return (
    <label className="at-setting">
      <span className="grow"><span>{label}</span>{hint && <small className="muted">{hint}</small>}</span>
      <select value={value} onChange={(e) => onChange(e.target.value as T)}>{options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
    </label>
  );
}

const AMOUNTS: [Amount, string][] = [["off", "Off"], ["low", "Low"], ["moderate", "Moderate"], ["high", "High"]];

/** Saves when the slider is let go, not on every step. */
function Intensity({ value, save }: { value: number; save: Save }) {
  const [draft, setDraft] = useState<number | null>(null);
  const v = draft ?? value;
  const commit = () => { if (draft !== null && draft !== value) save({ intensity: draft }); setDraft(null); };
  return (
    <label className="at-setting at-intensity">
      <span className="grow"><span>Personality intensity</span><small className="muted">How much character Atlas may show. Warnings always get less than good news.</small></span>
      <span className="at-slider"><input type="range" min={0} max={100} step={5} value={v} aria-valuetext={`${v}%, ${characterLabel(v)}`}
        onChange={(e) => setDraft(Number(e.target.value))} onPointerUp={commit} onKeyUp={commit} onBlur={commit} />
        <strong>{v}%</strong> <span className="muted small">{characterLabel(v)}</span></span>
    </label>
  );
}

function GeneralTab() {
  const [msg, setMsg] = useState<string | null>(null);
  const { settings: s, failed, save } = useAtlasSettings(setMsg);
  const o = useAtlasOverview().data;
  if (!s) return <p className="muted">{failed ? "Atlas's settings are not available." : "Loading…"}</p>;
  return (
    <>
      {msg && <p className="notice small" role="status">{msg}</p>}
      <div className="tile">
        <h3>ATLAS NOW</h3>
        {o && (s.personality
          ? o.problem ? <p className="notice">{o.problem} <Link to="?tab=voice">Voice and playback</Link></p>
            : <p><span className="good">● Active</span> on {o.speakers.join(", ")}</p>
          : <p className="muted">Personality is off. Atlas says the original words.</p>)}
        {o && (
          <dl className="an-facts small">
            <div><dt>Phrases in use</dt><dd>{o.templates.approved}</dd></div>
            <div><dt>Waiting for approval</dt><dd>{o.templates.pending ? <Link to="?tab=library">{o.templates.pending}</Link> : "None"}</dd></div>
            <div><dt>Family profiles</dt><dd>{o.family}</dd></div>
            <div className="wide"><dt>Last said</dt><dd>{o.last_spoken ? <>“{o.last_spoken.text}” <span className="muted">{ago(o.last_spoken.at)}</span></> : "Nothing yet"}</dd></div>
          </dl>
        )}
      </div>
      <div className="tile">
        <h3>PERSONALITY</h3>
        <Switch label="Personality" hint="On speakers that use Atlas's voice. Critical alerts always keep their original words." checked={s.personality} onChange={(v) => save({ personality: v })} />
        <Intensity value={s.intensity} save={save} />
        <Choice label="Humor" value={s.humor} options={AMOUNTS} onChange={(v) => save({ humor: v })} />
        <Choice label="Curiosity" value={s.curiosity} options={AMOUNTS} onChange={(v) => save({ curiosity: v })} />
        <Choice label="Enthusiasm" value={s.enthusiasm} options={AMOUNTS} onChange={(v) => save({ enthusiasm: v })} />
      </div>
      <div className="tile">
        <h3>HOW ATLAS SPEAKS TO YOU</h3>
        <Switch label="Address the household as humans" checked={s.humans} onChange={(v) => save({ humans: v })} />
        <Choice label="Use family names" hint="Contextual: only in messages for somebody, and when that person starts a conversation. Atlas never says who caused something." value={s.family_names}
          options={[["contextual", "Contextual"], ["never", "Never"]]} onChange={(v) => save({ family_names: v })} />
        <Switch label="Avoid repetitive phrases" hint="Never one of the last three variations, and few catchphrases in a row." checked={s.avoid_repetition} onChange={(v) => save({ avoid_repetition: v })} />
        <Switch label="Context-aware greetings" hint="“Good morning, humans.” with the first announcement of that part of the day. Never at night." checked={s.greetings} onChange={(v) => save({ greetings: v })} />
        <Choice label="Primary language" value={s.primary_language} options={[["en", "English"]]} onChange={(v) => save({ primary_language: v })} />
        <Choice label="Secondary language" hint="Planned. Atlas's voice speaks English only for now." value={s.secondary_language} options={[["pl", "Polish (future)"], ["none", "None"]]} onChange={(v) => save({ secondary_language: v })} />
      </div>
    </>
  );
}

const BEHAVIOR: [string, string][] = [
  ["News", "Full personality."],
  ["Good news, a problem is over", "Full personality, enthusiastic."],
  ["Warning", "Clear information with light humor."],
  ["Warning again", "More direct each time, plain from the third time on."],
  ["While driving", "Warnings are short and calm."],
  ["Critical", "The original words. Personality and AI are never involved. Piper says them, or Atlas's voice when that is turned on under Announcements."],
];

function PersonalityTab() {
  const [msg, setMsg] = useState<string | null>(null);
  const { settings: s, save } = useAtlasSettings(setMsg);
  const c = useAtlasContext().data;
  const [time, setTime] = useState<string | null>(null);
  if (!s) return <p className="muted">Loading…</p>;
  const groups = [...new Set((c?.facts ?? []).map((f) => f.group))];
  return (
    <>
      {msg && <p className="notice small" role="status">{msg}</p>}
      <div className="tile">
        <h3>MORE TO SAY</h3>
        <Switch label="Say when shore power stops and returns" hint="From the inverter's input voltage, once a change has lasted two minutes." checked={s.shore_power} onChange={(v) => save({ shore_power: v })} />
        <Switch label="Say good morning" checked={s.morning} onChange={(v) => save({ morning: v })} />
        {s.morning && (
          <label className="at-setting"><span className="grow">Good morning at</span>
            <input type="time" value={time ?? s.morning_time} onChange={(e) => setTime(e.target.value)}
              onBlur={() => { if (time && time !== s.morning_time) save({ morning_time: time }); setTime(null); }} /></label>
        )}
        <Switch label="Add a word or two to messages you wrote in rules and automations" hint="Your message itself never changes. Messages typed under Announcements stay as typed." checked={s.frame_own_messages} onChange={(v) => save({ frame_own_messages: v })} />
        <p className="muted small">These follow each speaker's quiet hours.</p>
      </div>
      <div className="tile">
        <h3>HOW MUCH CHARACTER, AND WHEN</h3>
        <dl className="at-behavior">{BEHAVIOR.map(([k, v]) => <div key={k}><dt>{k}</dt><dd className="muted">{v}</dd></div>)}</dl>
      </div>
      <div className="tile">
        <h3>WHAT ATLAS KNOWS RIGHT NOW</h3>
        {!c ? <p className="muted">Loading…</p> : (
          <dl className="an-facts small">
            {groups.map((g) => <div key={g}><dt>{g}</dt>{c.facts.filter((f) => f.group === g).map((f) => <dd key={f.label}>{f.label}: {f.value}</dd>)}</div>)}
          </dl>
        )}
        <p className="muted small">Only current readings. What is missing or old is left out, never guessed. This stays on the RV's server.</p>
      </div>
    </>
  );
}

function VoiceTab() {
  const q = useQuery<{ values: { destinations: DestinationConfig[] } }>({ queryKey: ["module-settings", "announcements"], queryFn: () => api("/api/modules/announcements/settings") });
  const speakers = q.data?.values.destinations ?? [];
  return (
    <div className="tile settings an-settings">
      <AtlasVoice speakers={speakers} />
      <h4>Speakers</h4>
      {speakers.map((d) => (
        <div key={d.key} className="row an-dest">
          <span className="grow"><strong>{d.name}</strong> {!d.enabled && <span className="badge">Off</span>}<br />
            <span className="muted small">{d.voice === "atlas" ? "Atlas, with personality" : "Piper, original words"} · {d.volume === null ? "current volume" : `volume ${d.volume}%`}
              {d.quiet_hours ? ` · quiet ${d.quiet_start} to ${d.quiet_end}` : ""}{d.announce_recovery ? " · says when alerts clear" : ""}</span></span>
        </div>
      ))}
      {q.data && speakers.length === 0 && <p className="muted small">No speakers set up yet.</p>}
      <p className="small"><Link to="/settings/modules#announcements">Change speakers, volume, quiet hours and filters</Link></p>
    </div>
  );
}

const when = (iso: string) => new Date(iso).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });

function ActivityTab() {
  const q = useActivity();
  const items = q.data?.items;
  return (
    <div className="tile">
      <h3>WHAT ATLAS CHOSE TO SAY</h3>
      {!items ? <p className="muted">{q.isError ? "Not available." : "Loading…"}</p> : items.length === 0
        ? <p className="muted">Nothing yet. Announcements in Atlas's words appear here.</p>
        : items.map((a) => (
          <div key={a.id} className={`al-row sev-${a.severity}`}>
            <div className="grow">
              <div><strong>“{a.text}”</strong></div>
              <div className="small muted">Instead of “{a.original}”</div>
              <div className="small muted">{when(a.at)} · {a.event} · {a.deliveries.length ? heardOn(a) : "not played"}</div>
            </div>
          </div>
        ))}
      <p className="muted small">Critical alerts and typed messages are not here, because Atlas doesn't choose words for them. <Link to="/announcements">All announcements</Link></p>
    </div>
  );
}
