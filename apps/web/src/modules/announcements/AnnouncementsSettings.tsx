import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, put } from "../../core/api";
import { useModules } from "../../core/hooks";
import { AtlasVoice } from "./AtlasVoice";
import { ATLAS_VOLUME, newDestination, useTestDestination } from "./data";
import type { DestinationConfig, Severity, Voice } from "./types";

interface Entity { entity_id: string; name: string | null; state: string | null }
const SEVERITIES: Severity[] = ["info", "warning", "critical"];
const PLACEHOLDERS = "{title} {detail} {severity} {module} {entity} {destination}";

/**
 * Announcement destinations (speakers), each with its own volume, filters, quiet hours, cool-down, repeats and
 * message. Speakers and TTS engines are picked from the Home Assistant entity cache; nothing is added automatically.
 */
export function AnnouncementsSettingsEditor() {
  const qc = useQueryClient();
  const settings = useQuery<{ values: { destinations: DestinationConfig[] } }>({
    queryKey: ["module-settings", "announcements"], queryFn: () => api("/api/modules/announcements/settings"),
  });
  const players = useQuery<{ items: Entity[] }>({ queryKey: ["ha-entities", "media_player"], queryFn: () => api("/api/homeassistant/entities?domain=media_player&limit=500") });
  const tts = useQuery<{ items: Entity[] }>({ queryKey: ["ha-entities", "tts"], queryFn: () => api("/api/homeassistant/entities?domain=tts&limit=100") });
  const modules = useModules();
  const [draft, setDraft] = useState<DestinationConfig[] | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const test = useTestDestination(setMsg);
  const list = draft ?? settings.data?.values.destinations;
  if (!list) return <p className="muted small">Loading…</p>;
  const set = (next: DestinationConfig[]) => { setDraft(next); setMsg(null); };
  const upd = (i: number, patch: Partial<DestinationConfig>) => set(list.map((d, j) => (j === i ? { ...d, ...patch } : d)));
  const toggle = <T,>(arr: T[], v: T, on: boolean) => (on ? [...arr, v] : arr.filter((x) => x !== v));
  const alertModules = (modules.data ?? []).filter((m) => m.enabled && !m.is_app && m.id !== "announcements");
  const save = async () => {
    try {
      const r = await put<{ values: { destinations: DestinationConfig[] } }>("/api/modules/announcements/settings", { destinations: list });
      qc.setQueryData(["module-settings", "announcements"], r);
      qc.invalidateQueries({ queryKey: ["announcements"] });
      setDraft(null);
      setMsg("Saved.");
    } catch (err) {
      setMsg(errorMessage(err));
    }
  };

  return (
    <div className="settings an-settings">
      <datalist id="an-players">{(players.data?.items ?? []).map((e) => <option key={e.entity_id} value={e.entity_id}>{e.name ?? ""}{e.state ? ` (${e.state})` : ""}</option>)}</datalist>
      <datalist id="an-tts">{(tts.data?.items ?? []).map((e) => <option key={e.entity_id} value={e.entity_id}>{e.name ?? ""}</option>)}</datalist>
      <AtlasVoice speakers={settings.data?.values.destinations ?? []} />
      <h4>Speakers</h4>
      <p className="muted small">Each speaker is a Home Assistant media player. Messages are spoken with its voice (Piper and Atlas both run locally) and
        played as an announcement: music ducks and resumes. Templates may use {PLACEHOLDERS}.</p>
      {list.map((d, i) => (
        <fieldset key={i} className="an-set-dest">
          <legend>{d.name || "Speaker"}</legend>
          <div className="row">
            <label className="check small"><input type="checkbox" role="switch" checked={d.enabled} onChange={(e) => upd(i, { enabled: e.target.checked })} /> Announce here</label>
            <label className="field"><span>Name</span><input value={d.name} maxLength={60} onChange={(e) => upd(i, { name: e.target.value })} /></label>
            <label className="field"><span>Short id</span><input className="mono" value={d.key} maxLength={32} onChange={(e) => upd(i, { key: e.target.value })} /></label>
          </div>
          <div className="row">
            <label className="field grow an-player"><span>Media player</span><input className="mono" list="an-players" value={d.media_player} placeholder="media_player.kitchen_kitchen" onChange={(e) => upd(i, { media_player: e.target.value.trim() })} /></label>
            <label className="field"><span>Voice</span>
              <select value={d.voice ?? "piper"} onChange={(e) => upd(i, { voice: e.target.value as Voice })}>
                <option value="piper">Home Assistant Piper</option><option value="atlas">Atlas</option>
              </select></label>
            <label className="field"><span>{d.voice === "atlas" ? "Fallback text-to-speech" : "Text-to-speech"}</span><input className="mono" list="an-tts" value={d.tts_entity} placeholder="tts.piper" onChange={(e) => upd(i, { tts_entity: e.target.value.trim() })} /></label>
            <label className="field"><span>Language (optional)</span><input className="mono" value={d.language ?? ""} placeholder="default" style={{ width: 110 }} onChange={(e) => upd(i, { language: e.target.value.trim() || null })} /></label>
          </div>
          <div className="row">
            <label className="field"><span>Volume {d.volume === null ? "(speaker's own)" : `${d.volume}%`}</span>
              <input type="range" min={0} max={100} step={5} value={d.volume ?? 40} disabled={d.volume === null} onChange={(e) => upd(i, { volume: Number(e.target.value) })} /></label>
            <label className="check small"><input type="checkbox" checked={d.volume === null} onChange={(e) => upd(i, { volume: e.target.checked ? null : 40 })} /> Keep the speaker's volume</label>
            {d.voice === "atlas" && d.volume !== ATLAS_VOLUME && <button type="button" onClick={() => upd(i, { volume: ATLAS_VOLUME })}>Use {ATLAS_VOLUME}% (suggested for Atlas)</button>}
          </div>
          <div className="row small">
            <span>Announce</span>
            {SEVERITIES.map((s) => <label key={s} className="check"><input type="checkbox" checked={d.severities.includes(s)} onChange={(e) => upd(i, { severities: toggle(d.severities, s, e.target.checked) })} /> {s}</label>)}
          </div>
          <details>
            <summary className="small">Only alerts from some modules {d.modules.length ? `(${d.modules.length})` : "(all)"}</summary>
            <div className="row small">
              {[...alertModules.map((m) => [m.id, m.name] as const), ["manual", "Manual alerts"] as const].map(([id, name]) => (
                <label key={id} className="check"><input type="checkbox" checked={d.modules.includes(id)} onChange={(e) => upd(i, { modules: toggle(d.modules, id, e.target.checked) })} /> {name}</label>
              ))}
            </div>
            <p className="muted small">Nothing ticked = every module.</p>
          </details>
          <div className="row small">
            <label className="check"><input type="checkbox" checked={d.quiet_hours} onChange={(e) => upd(i, { quiet_hours: e.target.checked })} /> Quiet hours</label>
            {d.quiet_hours && <>
              <input type="time" aria-label="Quiet from" value={d.quiet_start} onChange={(e) => upd(i, { quiet_start: e.target.value })} />
              <span>to</span>
              <input type="time" aria-label="Quiet until" value={d.quiet_end} onChange={(e) => upd(i, { quiet_end: e.target.value })} />
              <select aria-label="During quiet hours" value={d.quiet_allow} onChange={(e) => upd(i, { quiet_allow: e.target.value as "critical" | "none" })}>
                <option value="critical">still announce critical alerts</option><option value="none">announce nothing</option>
              </select>
            </>}
          </div>
          <div className="row small">
            <label>Cool-down <input type="number" min={0} max={1440} style={{ width: 80 }} value={d.cooldown_minutes} onChange={(e) => upd(i, { cooldown_minutes: Number(e.target.value) })} /> min per alert</label>
            <label className="check"><input type="checkbox" checked={d.announce_recovery} onChange={(e) => upd(i, { announce_recovery: e.target.checked })} /> Say when an alert clears</label>
          </div>
          <div className="row small">
            <label className="check"><input type="checkbox" checked={d.repeat_critical} onChange={(e) => upd(i, { repeat_critical: e.target.checked })} /> Repeat critical alerts until acknowledged</label>
            {d.repeat_critical && <>
              <label>every <input type="number" min={1} max={240} style={{ width: 70 }} value={d.repeat_minutes} onChange={(e) => upd(i, { repeat_minutes: Number(e.target.value) })} /> min,</label>
              <label>at most <input type="number" min={1} max={50} style={{ width: 70 }} value={d.repeat_max} onChange={(e) => upd(i, { repeat_max: Number(e.target.value) })} /> times</label>
            </>}
          </div>
          <label className="field"><span>Message for this speaker (empty = the templates above)</span>
            <input value={d.message_template ?? ""} maxLength={300} placeholder="Attention. {title}. {detail}" onChange={(e) => upd(i, { message_template: e.target.value || null })} /></label>
          <div className="row">
            <button type="button" disabled={draft !== null || test.isPending} title={draft !== null ? "Save first" : undefined} onClick={() => test.mutate({ key: d.key })}>Test this speaker</button>
            <button type="button" onClick={() => set(list.filter((_, j) => j !== i))}>Remove speaker</button>
          </div>
        </fieldset>
      ))}
      <button type="button" onClick={() => set([...list, newDestination(list.map((d) => d.key))])}>Add speaker</button>
      <p className="muted small">Only Home Assistant speakers for now; a wall-tablet (Fully Kiosk) destination can be added later.</p>
      <div className="row sticky-save">
        <button type="button" className="primary" disabled={draft === null} onClick={save}>Save speakers</button>
        {draft && <button type="button" onClick={() => { setDraft(null); setMsg(null); }}>Discard changes</button>}
        {msg && <span className="small" role="status">{msg}</span>}
      </div>
    </div>
  );
}
