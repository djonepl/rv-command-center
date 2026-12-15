import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, put } from "../../core/api";

interface Device { name: string; mac: string; kind: "phone" | "tablet" | "laptop" | "watch" | "other" }
interface Client { mac: string; name: string; ap: string | null; ip: string | null; signal_dbm: number | null; wired: boolean }

const KINDS: Device["kind"][] = ["phone", "tablet", "laptop", "watch", "other"];

/**
 * Wi-Fi settings: the family devices to show as Nearby. Pick from what is connected right now,
 * or type a MAC address. MAC addresses only appear here, for admins.
 */
export function NearbySettings() {
  const qc = useQueryClient();
  const settings = useQuery<{ values: { presence?: Device[] } }>({ queryKey: ["module-settings", "unifi"], queryFn: () => api("/api/modules/unifi/settings") });
  const clients = useQuery<{ clients: Client[]; observed_at: string | null }>({ queryKey: ["unifi", "clients"], queryFn: () => api("/api/unifi/clients") });
  const [draft, setDraft] = useState<Device[] | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const list = draft ?? settings.data?.values.presence ?? [];
  const set = (next: Device[]) => { setDraft(next); setMsg(null); };
  const known = new Set(list.map((d) => d.mac.toLowerCase()));
  const save = async () => {
    try {
      const r = await put<{ values: { presence: Device[] } }>("/api/modules/unifi/settings", { presence: list });
      qc.setQueryData(["module-settings", "unifi"], r);
      setDraft(null);
      setMsg("Saved. Nearby updates on the next Wi-Fi check.");
    } catch (err) {
      setMsg(errorMessage(err));
    }
  };
  return (
    <div className="settings nearby-settings">
      <h4>Nearby devices</h4>
      <p className="muted small">
        Show family phones and tablets as <strong>Nearby</strong> on the Wi-Fi card while they are connected. On iPhone and iPad,
        open the Wi-Fi network's settings and set <em>Private Wi-Fi Address</em> to <em>Off</em> (Android: <em>Use device MAC</em>),
        or the address changes and the device won't be recognised.
      </p>
      {list.map((d, i) => (
        <div key={i} className="row nearby-edit">
          <input aria-label="Name" value={d.name} maxLength={60} onChange={(e) => set(list.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))} />
          <input aria-label="MAC address" className="mono" value={d.mac} onChange={(e) => set(list.map((x, j) => (j === i ? { ...x, mac: e.target.value } : x)))} />
          <select aria-label="Kind" value={d.kind} onChange={(e) => set(list.map((x, j) => (j === i ? { ...x, kind: e.target.value as Device["kind"] } : x)))}>
            {KINDS.map((k) => <option key={k} value={k}>{k}</option>)}
          </select>
          <button type="button" aria-label={`Remove ${d.name}`} onClick={() => set(list.filter((_, j) => j !== i))}>✕</button>
        </div>
      ))}
      <div className="row">
        <button type="button" onClick={() => set([...list, { name: "", mac: "", kind: "phone" }])}>+ Add by MAC address</button>
        <button type="button" className="primary" disabled={draft === null} onClick={save}>Save Nearby devices</button>
      </div>
      {msg && <p className="small">{msg}</p>}
      <details>
        <summary>Pick from devices on the Wi-Fi now ({clients.data?.clients.length ?? 0})</summary>
        {(clients.data?.clients ?? []).length === 0 ? <p className="muted small">No devices seen yet. The list fills after the next Wi-Fi check.</p> : (
          <ul className="cc-sensors">
            {clients.data!.clients.filter((c) => !c.wired).map((c) => (
              <li key={c.mac} className="row">
                <span className="grow">{c.name}<br /><span className="muted small mono">{c.mac}{c.ap ? ` · ${c.ap}` : ""}{c.ip ? ` · ${c.ip}` : ""}</span></span>
                {known.has(c.mac) ? <span className="muted small">Added</span> : (
                  <button type="button" onClick={() => set([...list, { name: c.name, mac: c.mac, kind: /ipad|tab/i.test(c.name) ? "tablet" : "phone" }])}>Add</button>
                )}
              </li>
            ))}
          </ul>
        )}
      </details>
    </div>
  );
}
