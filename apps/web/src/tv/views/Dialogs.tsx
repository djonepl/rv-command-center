import { useState } from "react";
import { batteryLabel, imageAge, imageUrl, useCameras, useCapture } from "../../modules/cameras/data";
import { ago } from "../../modules/control_center/format";
import { useOutlets } from "../../modules/outlets/data";
import { AVAIL_LABEL, duration, fmt1, useDeviceHistory, useSmart, when } from "../../modules/smart_devices/data";
import { useAct, useOn, useTick, useTv, type Dialog } from "../context";
import { Door, Drop, Thermometer } from "../icons";
import { pct } from "../model";
import { DialogFrame, Empty, Fact, Tile } from "../ui";
import { useOutletPress } from "./Details";
import { LightDialog } from "./Lights";
import { ChoiceDialog } from "./Settings";

export function TvDialog({ dialog, onClose }: { dialog: Dialog; onClose: () => void }) {
  switch (dialog.type) {
    case "light": return <LightDialog key={dialog.key} id={dialog.key} onClose={onClose} />;
    case "sensor": return <SensorDialog id={dialog.key} onClose={onClose} />;
    case "camera": return <CameraDialog id={dialog.key} onClose={onClose} />;
    case "outlet": return <OutletDialog id={dialog.key} onClose={onClose} />;
    case "choice": return <ChoiceDialog key={dialog.id} id={dialog.id} onClose={onClose} />;
  }
}

const Close = ({ onClose, first = true }: { onClose: () => void; first?: boolean }) => (
  <Tile fid="dialog:close" first={first} className="tv-choice-tile tv-button" onPress={onClose}><strong>Close</strong></Tile>
);

function SensorDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const now = useSmart(useOn()("smart_devices"));
  const d = now.data?.devices.find((x) => x.key === id);
  const history = useDeviceHistory(id, "24h", !!d?.climate).data?.series;
  if (!d) return <DialogFrame title="Sensor" onClose={onClose}><Empty>{now.data ? "This sensor is no longer set up." : "Loading…"}</Empty><Close onClose={onClose} /></DialogFrame>;
  const c = d.climate, l = d.leak, k = d.contact, gone = d.availability !== "online";
  const span = (s: NonNullable<typeof history>["temperature"], unit: string) => (s && s.count ? `${fmt1(s.min)} – ${fmt1(s.max)}${unit}` : "—");
  return (
    <DialogFrame title={d.name} note={[d.room, d.type_label].filter(Boolean).join(" · ")} onClose={onClose}>
      <div className="tv-sensor">
        <span className="tv-sensor-art">{l ? <Drop hue={l.active ? "red" : l.state === "dry" ? "sage" : "dim"} /> : k ? <Door open={k.state === "open"} hue={k.state === "open" ? "amber" : k.state === "closed" ? "sage" : "dim"} /> : <Thermometer hue={gone ? "dim" : "cream"} />}</span>
        <div className="tv-facts">
          {c && <><Fact label="Temperature" value={c.temperature !== null ? `${fmt1(c.temperature)}${c.unit}` : c.last_known_temperature !== null ? `${fmt1(c.last_known_temperature)}${c.unit}, ${ago(c.last_known_temperature_at)}` : "—"} tone={c.temperature === null ? "warn" : "normal"} />
            <Fact label="Humidity" value={c.humidity !== null ? pct(c.humidity) : c.last_known_humidity !== null ? `${pct(c.last_known_humidity)}, ${ago(c.last_known_humidity_at)}` : "—"} tone={c.humidity === null ? "warn" : "normal"} />
            <Fact label="Last 24 hours" value={span(history?.temperature, c.unit)} /><Fact label="Humidity, 24 hours" value={span(history?.humidity, "%")} /></>}
          {l && <><Fact label="State" value={l.active ? "Water detected" : l.label} tone={l.active ? "bad" : l.state === "dry" ? "ok" : "warn"} /><Fact label="Last water" value={l.active ? `Since ${when(l.since)}` : l.last_detected_at ? when(l.last_detected_at) : "Never recorded"} /></>}
          {k && <><Fact label="State" value={k.label} tone={k.state === "open" ? "warn" : k.state === "closed" ? "ok" : "warn"} />{k.state === "open" && <Fact label="Open for" value={duration(k.open_seconds)} />}<Fact label="Last opened" value={when(k.last_opened_at)} /><Fact label="Last closed" value={when(k.last_closed_at)} /></>}
          <Fact label="Sensor" value={AVAIL_LABEL[d.availability]} tone={gone ? "warn" : "ok"} />
          {d.battery && <Fact label="Battery" value={d.battery.percent !== null ? pct(d.battery.percent) : d.battery.label} tone={d.battery.status === "normal" ? "normal" : d.battery.status === "unknown" ? "muted" : "warn"} />}
          <Fact label="Last report" value={ago(d.last_reported)} />
        </div>
      </div>
      <Close onClose={onClose} />
    </DialogFrame>
  );
}

function CameraDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const { toast, prefs } = useTv();
  const act = useAct();
  const now = useTick(15_000);
  const q = useCameras(useOn()("cameras"));
  const capture = useCapture((m) => m && toast(m, "bad"));
  const [failed, setFailed] = useState<string | null>(null);
  const c = q.data?.cameras.find((x) => x.key === id);
  if (!c) return <DialogFrame title="Camera" onClose={onClose}><Empty>{q.data ? "This camera is no longer set up." : "Loading…"}</Empty><Close onClose={onClose} /></DialogFrame>;
  const url = imageUrl(c);
  return (
    <DialogFrame title={c.name} note={`${imageAge(c, ago, now)} · battery ${batteryLabel(c)}`} onClose={onClose} className="tv-camera-dialog">
      <div className="tv-camera">{c.image.available && failed !== url ? <img src={url} alt={`Latest picture from ${c.name}`} onError={() => setFailed(url)} /> : <Empty>No picture yet.</Empty>}</div>
      <div className="tv-dialog-row" data-group="camera-actions">
        {!prefs.viewOnly && <Tile fid="camera:capture" first off={!c.capture.can_capture} className="tv-choice-tile" onPress={() => act(c.capture.can_capture, c.capture.blocked_reason ?? c.capture.message, () => { if (!c.capture.pending) capture.one.mutate(c.key); })}>
          <strong>{c.capture.pending ? "Taking a picture…" : "New picture"}</strong></Tile>}
        <Close onClose={onClose} first={prefs.viewOnly} />
      </div>
    </DialogFrame>
  );
}

/** Only for outlets marked critical: turning one off is asked once more, as on the dashboard. */
function OutletDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const o = useOutlets(useOn()("outlets")).data?.devices.flatMap((d) => d.outlets).find((x) => x.key === id);
  const { press } = useOutletPress();
  return (
    <DialogFrame title={o ? `Turn off ${o.name}?` : "Outlet"} note="It powers critical equipment" onClose={onClose}>
      <div className="tv-dialog-row" data-group="outlet-actions">
        <Close onClose={onClose} />
        <Tile fid="outlet:off" off={!o?.can_control || o.state !== "on"} className="tv-choice-tile" onPress={() => { if (o?.state === "on") press(o, true); onClose(); }}><strong>Turn off</strong></Tile>
      </div>
    </DialogFrame>
  );
}
