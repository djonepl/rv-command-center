import { useEffect, useRef, useState, type CSSProperties } from "react";
import { asLight, isDimmable, shownState, useCommand, useCompass } from "./data";
import { ColorControls, colorText, lightCss } from "./ColorControl";
import { StairControls, StairArt } from "./Stairs";
import type { DeviceNow } from "./types";

const PRESETS = [10, 25, 50, 75, 100];
/** The presets a light may use. One with a low limit gets a few more at the dim end. */
export const presetsFor = (limit: number): number[] => (limit >= 100 ? PRESETS : [...new Set([5, 10, 20, ...PRESETS, limit])].filter((p) => p <= limit).sort((a, b) => a - b));

/** Outlined light bulb: muted grey when off, warm amber when on, crossed when unavailable. */
export function Bulb({ on, unavailable, size = 30, color }: { on: boolean | null; unavailable?: boolean; size?: number; color?: string | null }) {
  return (
    <svg className={`bulb ${on ? "bulb-on" : ""} ${unavailable ? "bulb-na" : ""} ${color ? "bulb-color" : ""}`} width={size} height={size} viewBox="0 0 24 24" aria-hidden="true"
      style={color ? ({ "--bulb-color": color } as CSSProperties) : undefined}>
      <path className="bulb-glass" d="M9 17.5h6M9.5 20h5M12 3a6 6 0 0 0-3.6 10.8c.7.6 1.1 1.4 1.1 2.2v1.5h5V16c0-.8.4-1.6 1.1-2.2A6 6 0 0 0 12 3z" />
      {unavailable && <path className="bulb-x" d="M4 4l16 16" />}
    </svg>
  );
}

export function stateText(d: DeviceNow, on: boolean | null, brightness: number | null): string {
  if (!d.available) return d.found ? "Unavailable" : "Not found in Home Assistant";
  if (on === null) return "Unknown";
  if (!on) return isDimmable(d) && d.last_brightness_pct ? `Off · was ${d.last_brightness_pct}%` : "Off";
  const col = colorText(d);
  return [brightness !== null && isDimmable(d) ? `On · ${brightness}%` : "On", col].filter(Boolean).join(" · ");
}

/** Brightness slider that only sends when you let go (or pause), so dragging doesn't flood the Bluetooth link. */
export function Dimmer({ d, presets = true, onError }: { d: DeviceNow; presets?: boolean; onError: (m: string) => void }) {
  const max = d.max_brightness_pct ?? 100;
  const cmd = useCommand(onError);
  const { on, brightness } = shownState(d);
  const [drag, setDrag] = useState<number | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  // Home Assistant itself may have made a limited light brighter: the text says so, the slider ends at the limit.
  const real = drag ?? (on ? brightness : d.last_brightness_pct) ?? 50;
  const value = Math.min(max, real);
  const send = (pct: number) => {
    clearTimeout(timer.current);
    setDrag(null);
    if (on && pct === brightness) return;
    cmd.mutate({ ...asLight(d), action: "on", brightness_pct: pct });
  };
  const commit = () => { if (drag !== null) send(drag); };
  const disabled = !d.can_control;
  return (
    <div className={`dimmer ${on ? "" : "dimmer-off"}`}>
      <div className="row">
        <input type="range" min={1} max={max} step={1} value={value} disabled={disabled}
          aria-label={`${d.name} brightness`} aria-valuetext={`${value}%`}
          onChange={(e) => {
            const v = Number(e.target.value);
            setDrag(v);
            clearTimeout(timer.current);
            timer.current = setTimeout(() => send(v), 700);
          }}
          onPointerUp={commit} onKeyUp={commit} onTouchEnd={commit} />
        <strong className="dimmer-pct">{drag !== null || on ? `${real}%` : "Off"}</strong>
      </div>
      {presets && <div className="dimmer-presets" role="group" aria-label={`${d.name} presets`}>
        {presetsFor(max).map((p) => (
          <button key={p} type="button" disabled={disabled} className={on && brightness === p ? "primary" : ""} onClick={() => send(p)}>{p}%</button>
        ))}
      </div>}
    </div>
  );
}

/** Advanced: the light's own effects. Never started automatically; "Solid" goes back to a steady light. */
export function Effects({ d, onError }: { d: DeviceNow; onError: (m: string) => void }) {
  const cmd = useCommand(onError);
  const [pick, setPick] = useState(d.effect_list![0]);
  return (
    <details className="cp-adv">
      <summary className="small muted">Advanced{d.effect ? ` · effect: ${d.effect}` : ""}</summary>
      <div className="row">
        <select value={pick} onChange={(e) => setPick(e.target.value)} aria-label={`${d.name} effect`}>
          {d.effect_list!.map((e) => <option key={e} value={e}>{e}</option>)}
        </select>
        <button type="button" onClick={() => cmd.mutate({ key: d.key, action: "on", effect: pick })}>Start effect</button>
        <button type="button" onClick={() => cmd.mutate({ key: d.key, action: "on", brightness_pct: d.brightness_pct ?? d.last_brightness_pct ?? 100 })}>Solid</button>
      </div>
    </details>
  );
}

export const SCHEDULE_SHORT = { automatic: "Automatic", override: "Overridden", unknown: "Schedule unknown" };

/**
 * One light: tap to toggle. Dimmable lights show a slider and presets (always on the lighting
 * page; behind the ⋯ button on compact dashboard tiles).
 */
export function LightTile({ d, compact = false, onError }: { d: DeviceNow; compact?: boolean; onError: (m: string) => void }) {
  const cmd = useCommand(onError);
  const presets = useCompass(d.kind === "color_light").data?.light_presets;
  const [open, setOpen] = useState(false);
  const { on, brightness } = shownState(d);
  const pending = d.pending?.status === "sent";
  const failed = d.pending && d.pending.status !== "sent" ? d.pending : null;
  const dimmable = isDimmable(d);
  const color = d.kind === "color_light";
  const title = d.can_control ? `${on ? "Turn off" : "Turn on"} ${d.name}` : d.control_blocked?.message ?? undefined;
  return (
    <div className={`light ${d.steps ? "light-stairs" : ""} ${open ? "light-open" : ""} ${on ? "light-on" : ""} ${d.available ? "" : "light-na"} ${compact ? "light-compact" : ""}`}>
      <div className="row light-head">
        <button type="button" className="light-toggle grow" disabled={!d.can_control}
          aria-pressed={on ?? undefined} title={title}
          onClick={() => cmd.mutate({ key: d.key, action: on ? "off" : "on" })}>
          {d.steps ? <StairArt d={d} size={42} /> : <Bulb on={on} unavailable={!d.available} color={lightCss(d)} />}
          <span className="light-text">
            <strong>{d.name}</strong>
            <span className="small muted">{stateText(d, on, brightness)}{pending && <span className="spinner" aria-label="Sending" />}</span>
            {compact && d.schedule && <span className="small muted">{SCHEDULE_SHORT[d.schedule.mode]}</span>}
          </span>
        </button>
        {compact && dimmable && d.can_control && (
          <button type="button" className="light-more" aria-expanded={open} aria-label={`${d.name} ${color ? "color and brightness" : d.steps ? "steps, brightness and schedule" : "brightness"}`} onClick={() => setOpen(!open)}>⋯</button>
        )}
      </div>
      {d.steps && (!compact || open) && <StairControls d={d} onError={onError} />}
      {dimmable && !d.steps && (!compact || open) && <Dimmer d={d} onError={onError} />}
      {color && (!compact || open) && <ColorControls d={d} presets={presets} onError={onError} />}
      {dimmable && !compact && d.can_control && (d.effect_list?.length ?? 0) > 0 && <Effects d={d} onError={onError} />}
      {failed && <p className="small notice light-err">{failed.status === "failed" ? "Command failed" : "Not confirmed"}: {failed.error}</p>}
      {!compact && !d.can_control && d.control_blocked && d.available && <p className="small muted light-err">{d.control_blocked.message}</p>}
    </div>
  );
}
