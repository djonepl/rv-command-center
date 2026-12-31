import { useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { Icon } from "../../core/Icon";
import { ColorControls, lightCss } from "./ColorControl";
import { Bulb, Dimmer, Effects, stateText } from "./LightControl";
import { StairArt, StairControls } from "./Stairs";
import { isDimmable, shownState, useCommand, useCompass } from "./data";
import type { DeviceNow } from "./types";

/** On/off as a sliding switch. Only the switch itself reacts, so a finger that scrolls the list changes nothing. */
export function LightSwitch({ d, onError }: { d: DeviceNow; onError: (m: string) => void }) {
  const cmd = useCommand(onError);
  const { on } = shownState(d);
  return (
    <label className="ml-switch" title={d.can_control ? undefined : d.control_blocked?.message}>
      <input type="checkbox" role="switch" checked={!!on} disabled={!d.can_control} aria-label={d.name}
        onChange={() => cmd.mutate({ key: d.key, action: on ? "off" : "on" })} />
    </label>
  );
}

/** Everything a light can do: on/off, brightness, color, white temperature, presets and effects. */
export function LightControls({ d, onClose, onError }: { d: DeviceNow; onClose: () => void; onError: (m: string) => void }) {
  const presets = useCompass().data?.light_presets;
  const { on, brightness } = shownState(d);
  const failed = d.pending && d.pending.status !== "sent" ? d.pending : null;
  return (
    <div className="ls">
      <header className="ls-head">
        {d.steps ? <StairArt d={d} size={42} /> : <Bulb on={on} unavailable={!d.available} color={lightCss(d)} />}
        <div className="grow">
          <strong>{d.name}</strong>
          <span className="small muted">{[d.room, stateText(d, on, brightness)].filter(Boolean).join(" · ")}</span>
        </div>
        <LightSwitch d={d} onError={onError} />
        <button type="button" className="ls-close" aria-label="Close" onClick={onClose}><Icon name="close" size={20} /></button>
      </header>
      {d.steps ? <StairControls d={d} onError={onError} /> : isDimmable(d) && <Dimmer d={d} onError={onError} />}
      {d.kind === "color_light" && <ColorControls d={d} presets={presets} onError={onError} />}
      {d.can_control && (d.effect_list?.length ?? 0) > 0 && <Effects d={d} onError={onError} />}
      {failed && <p className="small notice">{failed.status === "failed" ? "Command failed" : "Not confirmed"}: {failed.error}</p>}
      {!d.can_control && d.control_blocked && <p className="small muted">{d.control_blocked.message}</p>}
    </div>
  );
}

/** The controls as a sheet from the bottom of a phone's screen. */
export function LightSheet({ d, msg, onClose, onError }: { d: DeviceNow; msg?: string | null; onClose: () => void; onError: (m: string) => void }) {
  const sheet = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("keydown", esc);
    document.documentElement.classList.add("ls-open");
    sheet.current?.focus({ preventScroll: true });
    return () => {
      document.removeEventListener("keydown", esc);
      document.documentElement.classList.remove("ls-open");
      before?.focus?.({ preventScroll: true });
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return createPortal(
    <div className="ls-backdrop" onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div ref={sheet} className="ls-sheet" role="dialog" aria-modal="true" aria-label={`${d.name} controls`} tabIndex={-1}>
        <LightControls d={d} onClose={onClose} onError={onError} />
        {msg && <p className="small notice" role="status">{msg}</p>}
      </div>
    </div>,
    document.body,
  );
}
