import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { errorMessage, post } from "../../core/api";
import { ago } from "../control_center/format";
import { deviceStatusLabel, kwh, sensorText, SIGNAL_LABEL, signalBars, useEnergy } from "./data";
import { EnergyHistoryView } from "./EnergyHistory";
import { OutletControl } from "./OutletControl";
import { SignalBars } from "./OutletIcon";
import type { DeviceNow, OutletsNow } from "./types";

/** One physical plug: its outlets, shared energy, Wi-Fi signal and network details. */
export function DeviceCard({ d, data, onError }: { d: DeviceNow; data: OutletsNow; onError: (m: string) => void }) {
  const e = d.energy;
  const n = d.network;
  const live = [["Power", sensorText(e.power, 0)], ["Current", sensorText(e.current, 2)], ["Voltage", sensorText(e.voltage, 0)]]
    .filter(([, v]) => v !== null) as [string, string][];
  return (
    <section className={`tile ol-device ol-dev-${d.status}`} id={`plug-${d.key}`}>
      <header className="ol-dev-head">
        <div className="grow">
          <h2>{d.name}</h2>
          {(d.manufacturer || d.model) && <p className="muted small">{[d.manufacturer, d.model].filter(Boolean).join(" · ")}</p>}
        </div>
        <span className={`badge ${d.status === "online" ? "ds-live" : "ds-offline"}`}>{deviceStatusLabel(d)}</span>
      </header>

      <div className="ol-list">
        {d.outlets.map((o) => <OutletControl key={o.key} o={o} data={data} onError={onError} />)}
        {d.outlets.length === 0 && <p className="muted small">No outlets set up for this device.</p>}
      </div>

      {(e.configured || live.length > 0) && (
        <div className="ol-energy">
          <span className="muted small">Energy (whole device{d.outlets.length > 1 ? `, all ${d.outlets.length} outlets together` : ""})</span>
          <div className="cc-stats">
            {e.today && <div><span className="muted small">Today</span><strong>{kwh(e.today.value)}</strong></div>}
            {e.total && <div><span className="muted small">Total</span><strong>{kwh(e.total.value)}</strong></div>}
            {live.map(([label, v]) => <div key={label}><span className="muted small">{label}</span><strong>{v}</strong></div>)}
          </div>
        </div>
      )}

      <div className="ol-wifi row">
        {n.signal ? (
          <>
            <SignalBars bars={signalBars(n.signal)} />
            <span className="grow small">Wi-Fi <strong>{SIGNAL_LABEL[n.signal]}</strong> · {Math.round(n.rssi_dbm!)} dBm{n.ssid ? ` · ${n.ssid}` : ""}</span>
          </>
        ) : <span className="muted small grow">{n.available ? `Network: ${n.ssid ?? n.ip}` : "No Wi-Fi details from this device."}</span>}
      </div>
      {n.available && (
        <details className="ol-diag small">
          <summary>Network details</summary>
          <dl>
            {n.ip && <><dt>IP address</dt><dd className="mono">{n.ip}</dd></>}
            {n.ssid && <><dt>Wi-Fi network</dt><dd>{n.ssid}</dd></>}
            {n.rssi_dbm !== null && <><dt>Signal (RSSI)</dt><dd>{n.rssi_dbm} dBm{n.signal ? ` (${SIGNAL_LABEL[n.signal]})` : ""}</dd></>}
            {d.identifier && <><dt>Device id</dt><dd className="mono">{d.identifier}</dd></>}
            {n.last_updated && <><dt>Updated</dt><dd>{ago(n.last_updated)}</dd></>}
            {n.source_entity && <><dt>From</dt><dd className="mono">{n.source_entity}</dd></>}
          </dl>
        </details>
      )}
      {d.show_energy_chart && <EnergySection d={d} />}
      {e.can_reset && <EnergyReset d={d} onError={onError} />}
    </section>
  );
}

function EnergySection({ d }: { d: DeviceNow }) {
  const [open, setOpen] = useState(false);
  const q = useEnergy(d.key, open);
  return (
    <details className="ol-history" onToggle={(ev) => setOpen((ev.target as HTMLDetailsElement).open)}>
      <summary className="small">Energy history</summary>
      {!q.data ? <p className="muted small">{q.isError ? "Energy history unavailable." : "Loading…"}</p> : <EnergyHistoryView h={q.data} />}
    </details>
  );
}

/** Advanced, admins only: press the plug's energy counter reset button after typing RESET. */
function EnergyReset({ d, onError }: { d: DeviceNow; onError: (m: string) => void }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const go = async () => {
    setBusy(true);
    try {
      await post(`/api/outlets/devices/${encodeURIComponent(d.key)}/energy-reset`, { confirm: text });
      setOpen(false);
      setText("");
      qc.invalidateQueries({ queryKey: ["outlets"] });
    } catch (err) {
      onError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };
  return !open ? (
    <button type="button" className="ol-reset-link small" onClick={() => setOpen(true)}>Reset energy counters…</button>
  ) : (
    <div className="ol-confirm small">
      <span className="grow">This resets {d.name}'s energy counters in the plug. History already recorded stays. Type RESET to confirm.</span>
      <input aria-label="Type RESET" value={text} onChange={(ev) => setText(ev.target.value)} style={{ width: 110 }} />
      <button type="button" className="danger" disabled={text !== "RESET" || busy} onClick={go}>Reset</button>
      <button type="button" onClick={() => { setOpen(false); setText(""); }}>Cancel</button>
    </div>
  );
}
