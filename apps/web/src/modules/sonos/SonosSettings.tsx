import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, put } from "../../core/api";
import type { SpeakerConfig } from "./types";

interface Entity { entity_id: string; name: string | null; state: string | null }

/** The speakers on the Now Playing card. Only these are shown; TVs and other media players stay off the card. */
export function SonosSettingsEditor() {
  const qc = useQueryClient();
  const settings = useQuery<{ values: { speakers: SpeakerConfig[] } }>({
    queryKey: ["module-settings", "sonos"], queryFn: () => api("/api/modules/sonos/settings"),
  });
  const players = useQuery<{ items: Entity[] }>({ queryKey: ["ha-entities", "media_player"], queryFn: () => api("/api/homeassistant/entities?domain=media_player&limit=500") });
  const [draft, setDraft] = useState<SpeakerConfig[] | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const list = draft ?? settings.data?.values.speakers;
  if (!list) return <p className="muted small">Loading…</p>;
  const set = (next: SpeakerConfig[]) => { setDraft(next); setMsg(null); };
  const upd = (i: number, patch: Partial<SpeakerConfig>) => set(list.map((s, j) => (j === i ? { ...s, ...patch } : s)));
  const save = async () => {
    try {
      const r = await put<{ values: { speakers: SpeakerConfig[] } }>("/api/modules/sonos/settings", { speakers: list });
      qc.setQueryData(["module-settings", "sonos"], r);
      qc.invalidateQueries({ queryKey: ["sonos"] });
      setDraft(null);
      setMsg("Saved.");
    } catch (err) {
      setMsg(errorMessage(err));
    }
  };

  return (
    <div className="settings">
      <datalist id="sn-players">{(players.data?.items ?? []).map((e) => <option key={e.entity_id} value={e.entity_id}>{e.name ?? ""}{e.state ? ` (${e.state})` : ""}</option>)}</datalist>
      <h4>Speakers on the Now Playing card</h4>
      <p className="muted small">Each is a Sonos media player in Home Assistant. Only listed speakers are shown, so TVs and other players stay off the card.
        The card never plays media or groups speakers, and announcements are not affected.</p>
      {list.map((s, i) => (
        <div key={i} className="row">
          <label className="check small"><input type="checkbox" role="switch" checked={s.enabled} onChange={(e) => upd(i, { enabled: e.target.checked })} /> Show</label>
          <label className="field"><span>Name</span><input value={s.name} maxLength={60} onChange={(e) => upd(i, { name: e.target.value })} /></label>
          <label className="field grow"><span>Media player</span><input className="mono" list="sn-players" value={s.entity_id} placeholder="media_player.kitchen_kitchen" onChange={(e) => upd(i, { entity_id: e.target.value.trim() })} /></label>
          <button type="button" onClick={() => set(list.filter((_, j) => j !== i))}>Remove</button>
        </div>
      ))}
      <button type="button" onClick={() => set([...list, { entity_id: "", name: "", enabled: true }])}>Add speaker</button>
      <div className="row sticky-save">
        <button type="button" className="primary" disabled={draft === null} onClick={save}>Save speakers</button>
        {draft && <button type="button" onClick={() => { setDraft(null); setMsg(null); }}>Discard changes</button>}
        {msg && <span className="small" role="status">{msg}</span>}
      </div>
    </div>
  );
}
