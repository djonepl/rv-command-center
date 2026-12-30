import { useEffect, useRef, useState, type PointerEvent as RPointerEvent } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, post } from "../../core/api";
import { pointIn, useRotation } from "../../core/rotation";
import { shownState, useCommand, type CommandVars } from "./data";
import type { DeviceNow, LightPreset } from "./types";

/** Approximate sRGB of a white temperature (Tanner Helland's fit), for previews only. */
export function kelvinRgb(k: number): [number, number, number] {
  const t = k / 100;
  const clamp = (v: number) => Math.max(0, Math.min(255, Math.round(v)));
  const r = t <= 66 ? 255 : 329.698727446 * Math.pow(t - 60, -0.1332047592);
  const g = t <= 66 ? 99.4708025861 * Math.log(t) - 161.1195681661 : 288.1221695283 * Math.pow(t - 60, -0.0755148492);
  const b = t >= 66 ? 255 : t <= 19 ? 0 : 138.5177312231 * Math.log(t - 10) - 305.0447927307;
  return [clamp(r), clamp(g), clamp(b)];
}

/** Hue 0-360 / saturation 0-100 (Home Assistant's hs_color) as a CSS color. */
export const hsCss = ([h, s]: [number, number]) => `hsl(${Math.round(h)}, 100%, ${Math.round(100 - s / 2)}%)`;
const rgbCss = ([r, g, b]: [number, number, number]) => `rgb(${r}, ${g}, ${b})`;

/** The color a light shows now, as CSS, or null when it is off or reports none. Pending commands show right away. */
export function lightCss(d: DeviceNow): string | null {
  const { on } = shownState(d);
  if (!on) return null;
  const p = d.pending?.status === "sent" ? d.pending : null;
  if (p?.hs_color) return hsCss(p.hs_color);
  if (p?.color_temp_kelvin) return rgbCss(kelvinRgb(p.color_temp_kelvin));
  const c = d.color;
  if (!c) return null;
  if (c.mode === "color_temp" && c.color_temp_kelvin) return rgbCss(kelvinRgb(c.color_temp_kelvin));
  if (c.rgb_color) return rgbCss(c.rgb_color);
  if (c.hs_color) return hsCss(c.hs_color);
  if (c.color_temp_kelvin) return rgbCss(kelvinRgb(c.color_temp_kelvin));
  return null;
}

export function colorText(d: DeviceNow): string | null {
  const c = d.color;
  if (!c || !shownState(d).on) return null;
  if (c.mode === "color_temp" && c.color_temp_kelvin) return `${c.color_temp_kelvin} K`;
  if (c.hs_color) return `Hue ${Math.round(c.hs_color[0])}° · ${Math.round(c.hs_color[1])}%`;
  return null;
}

const WHEEL = 168;

/** Hue around the circle, saturation from the centre (white) to the rim (full color). */
function ColorWheel({ value, disabled, onPick, onCommit }: {
  value: [number, number] | null; disabled: boolean; onPick: (hs: [number, number]) => void; onCommit: (hs: [number, number]) => void;
}) {
  const ref = useRef<HTMLCanvasElement>(null);
  const dragging = useRef<[number, number] | null>(null);
  const turned = useRotation();
  useEffect(() => {
    const cv = ref.current;
    const ctx = cv?.getContext("2d");
    if (!cv || !ctx) return;
    const r = WHEEL / 2;
    const img = ctx.createImageData(WHEEL, WHEEL);
    for (let y = 0; y < WHEEL; y++) {
      for (let x = 0; x < WHEEL; x++) {
        const dx = x - r, dy = y - r;
        const dist = Math.sqrt(dx * dx + dy * dy);
        if (dist > r) continue;
        const h = ((Math.atan2(dy, dx) * 180) / Math.PI + 360) % 360;
        const s = dist / r;
        // HSV with value 1: white in the middle, pure hue on the rim
        const c = s, hp = h / 60, xx = c * (1 - Math.abs((hp % 2) - 1));
        const [r1, g1, b1] = hp < 1 ? [c, xx, 0] : hp < 2 ? [xx, c, 0] : hp < 3 ? [0, c, xx] : hp < 4 ? [0, xx, c] : hp < 5 ? [xx, 0, c] : [c, 0, xx];
        const m = 1 - c;
        const i = (y * WHEEL + x) * 4;
        img.data[i] = (r1 + m) * 255; img.data[i + 1] = (g1 + m) * 255; img.data[i + 2] = (b1 + m) * 255; img.data[i + 3] = 255;
      }
    }
    ctx.putImageData(img, 0, 0);
  }, []);
  const at = (e: RPointerEvent): [number, number] | null => {
    if (!ref.current) return null;
    const p = pointIn(e, ref.current, turned);
    const r = p.width / 2;
    const dx = p.x - r, dy = p.y - r;
    const s = Math.min(1, Math.sqrt(dx * dx + dy * dy) / r);
    const h = ((Math.atan2(dy, dx) * 180) / Math.PI + 360) % 360;
    return [Math.round(h), Math.round(s * 100)];
  };
  const knob = value ? (() => {
    const a = (value[0] * Math.PI) / 180, d = value[1] / 100;
    return { left: `${50 + 50 * d * Math.cos(a)}%`, top: `${50 + 50 * d * Math.sin(a)}%` };
  })() : null;
  return (
    <div className={`cw ${disabled ? "cw-off" : ""}`} style={{ width: WHEEL, height: WHEEL }}>
      <canvas ref={ref} width={WHEEL} height={WHEEL} role="slider" aria-label="Color" aria-valuetext={value ? `hue ${value[0]}, saturation ${value[1]}%` : "none"}
        onPointerDown={(e) => {
          if (disabled) return;
          (e.target as Element).setPointerCapture?.(e.pointerId);
          const p = at(e); if (p) { dragging.current = p; onPick(p); }
        }}
        onPointerMove={(e) => { if (dragging.current) { const p = at(e); if (p) { dragging.current = p; onPick(p); } } }}
        onPointerUp={() => { if (dragging.current) { onCommit(dragging.current); dragging.current = null; } }} />
      {knob && <span className="cw-knob" style={{ ...knob, background: hsCss(value!) }} />}
    </div>
  );
}

const TRANSITIONS = [0, 1, 3, 10];

/**
 * Color, white temperature and presets for a color light. Only what Home Assistant says the light supports
 * is shown, kelvin stays inside its own limits, and one request never mixes a color with a white temperature.
 * Wheel and sliders send after you let go or pause, so dragging doesn't flood the Thread network.
 */
export function ColorControls({ d, presets = [], onError }: { d: DeviceNow; presets?: LightPreset[]; onError: (m: string) => void }) {
  const qc = useQueryClient();
  const cmd = useCommand(onError);
  const c = d.color;
  const { on, brightness } = shownState(d);
  const [hs, setHs] = useState<[number, number] | null>(null);
  const [kelvin, setKelvin] = useState<number | null>(null);
  const [transition, setTransition] = useState(0);
  const [saving, setSaving] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  if (!c || (!c.supports_color && !c.supports_color_temp)) return null;
  const disabled = !d.can_control;
  const lo = c.min_kelvin ?? 2000, hi = c.max_kelvin ?? 6500;
  const curHs = hs ?? (on && c.mode !== "color_temp" ? c.hs_color : null);
  const curK = kelvin ?? (on && c.mode === "color_temp" ? c.color_temp_kelvin : null);
  const send = (v: Omit<CommandVars, "key" | "action">) => {
    clearTimeout(timer.current);
    const t = c.supports_transition && transition ? { transition } : {};
    cmd.mutate({ key: d.key, action: "on", ...v, ...t }, { onSettled: () => { setHs(null); setKelvin(null); } });
  };
  const later = (v: Omit<CommandVars, "key" | "action">) => { clearTimeout(timer.current); timer.current = setTimeout(() => send(v), 600); };
  const fits = (p: LightPreset) => (p.kelvin != null ? c.supports_color_temp && p.kelvin >= lo && p.kelvin <= hi : c.supports_color);
  const usable = presets.filter(fits).sort((a, b) => Number(b.favorite) - Number(a.favorite));
  const apply = (p: LightPreset) => send({
    ...(p.kelvin != null ? { color_temp_kelvin: p.kelvin } : { hs_color: p.hs! }),
    ...(p.brightness_pct ? { brightness_pct: p.brightness_pct } : {}),
  });
  const preview = curHs ? hsCss(curHs) : curK ? rgbCss(kelvinRgb(curK)) : lightCss(d);
  const saveFavorite = async () => {
    const name = window.prompt("Name for this favorite", curK ? `${curK} K` : "My color");
    if (!name) return;
    setSaving(true);
    try {
      await post("/api/compass/lighting/presets", { name, ...(curK ? { kelvin: curK } : { hs: curHs }), brightness_pct: on ? brightness ?? undefined : undefined, favorite: true });
      await qc.invalidateQueries({ queryKey: ["compass"] });
    } catch (err) { onError(errorMessage(err)); } finally { setSaving(false); }
  };
  const removePreset = async (p: LightPreset) => {
    if (!window.confirm(`Remove the preset "${p.name}"?`)) return;
    try { await api(`/api/compass/lighting/presets/${encodeURIComponent(p.key)}`, { method: "DELETE" }); await qc.invalidateQueries({ queryKey: ["compass"] }); }
    catch (err) { onError(errorMessage(err)); }
  };
  return (
    <div className="cc-color">
      <div className="row cc-color-head">
        <span className="cc-swatch" style={{ background: preview ?? "transparent" }} aria-hidden="true" />
        <span className="small grow">
          {on ? (curK ? `White ${curK} K` : curHs ? `Color · hue ${curHs[0]}° · saturation ${curHs[1]}%` : "On") : "Off: picking a color turns it on"}
          {on && brightness != null && ` · ${brightness}%`}
        </span>
        {c.supports_transition && (
          <label className="small cc-trans">Fade
            <select value={transition} onChange={(e) => setTransition(Number(e.target.value))} aria-label="Transition">
              {TRANSITIONS.map((t) => <option key={t} value={t}>{t ? `${t} s` : "none"}</option>)}
            </select>
          </label>
        )}
      </div>
      <div className="cc-color-body">
        {c.supports_color && (
          <div className="cc-wheel-wrap">
            <ColorWheel value={curHs} disabled={disabled} onPick={(v) => { setHs(v); setKelvin(null); later({ hs_color: v }); }} onCommit={(v) => send({ hs_color: v })} />
            <label className="field small">
              <span>Saturation {curHs ? `${curHs[1]}%` : ""}</span>
              <input type="range" min={0} max={100} step={1} value={curHs?.[1] ?? 100} disabled={disabled || !curHs}
                style={{ background: `linear-gradient(to right, #fff, ${hsCss([curHs?.[0] ?? 0, 100])})` }}
                onChange={(e) => { const v: [number, number] = [curHs![0], Number(e.target.value)]; setHs(v); later({ hs_color: v }); }}
                onPointerUp={() => { if (hs) send({ hs_color: hs }); }} />
            </label>
          </div>
        )}
        {c.supports_color_temp && (
          <label className="field small cc-kelvin">
            <span>White {curK ? `${curK} K` : ""} <span className="muted">({lo}–{hi} K)</span></span>
            <input type="range" min={lo} max={hi} step={1} value={curK ?? Math.round((lo + hi) / 2)} disabled={disabled}
              aria-label={`${d.name} color temperature`} aria-valuetext={curK ? `${curK} kelvin` : "not in white mode"}
              style={{ background: `linear-gradient(to right, ${rgbCss(kelvinRgb(lo))}, ${rgbCss(kelvinRgb((lo + hi) / 2))}, ${rgbCss(kelvinRgb(hi))})` }}
              onChange={(e) => { const v = Number(e.target.value); setKelvin(v); setHs(null); later({ color_temp_kelvin: v }); }}
              onPointerUp={() => { if (kelvin) send({ color_temp_kelvin: kelvin }); }} onKeyUp={() => { if (kelvin) send({ color_temp_kelvin: kelvin }); }} />
          </label>
        )}
      </div>
      {usable.length > 0 && (
        <div className="cc-presets" role="group" aria-label={`${d.name} presets`}>
          {usable.map((p) => (
            <span key={p.key} className="cc-preset">
              <button type="button" disabled={disabled} onClick={() => apply(p)} title={p.kelvin ? `${p.kelvin} K` : `Hue ${p.hs![0]}°, saturation ${p.hs![1]}%`}>
                <span className="cc-dot" style={{ background: p.kelvin ? rgbCss(kelvinRgb(p.kelvin)) : hsCss(p.hs!) }} />{p.favorite ? "★ " : ""}{p.name}
              </button>
              {p.favorite && !disabled && <button type="button" className="cc-preset-x" aria-label={`Remove ${p.name}`} onClick={() => removePreset(p)}>×</button>}
            </span>
          ))}
        </div>
      )}
      {!disabled && on && (curHs || curK) && <button type="button" className="small" disabled={saving} onClick={saveFavorite}>★ Save as favorite</button>}
    </div>
  );
}

/** Advanced device setting: the color temperature the light comes on at after a power cut (0 = the one it last had). */
export function PowerOnColorTemp({ d, onDone }: { d: DeviceNow; onDone: (m: string) => void }) {
  const qc = useQueryClient();
  const po = d.device_info?.power_on;
  const [v, setV] = useState<string>("");
  const [busy, setBusy] = useState(false);
  if (!po || po.kind !== "color_temperature") return null;
  const current = po.value === 0 ? "Previous (the color temperature it last had)" : po.value != null ? `${po.value} ${po.unit ?? "K"}` : "unknown";
  const save = async (value: number) => {
    setBusy(true);
    try {
      await post(`/api/compass/devices/${encodeURIComponent(d.key)}/power-on`, { value });
      onDone(`Power-on color temperature set to ${value === 0 ? "previous" : `${value} K`}.`);
      setV("");
      await qc.invalidateQueries({ queryKey: ["compass"] });
    } catch (err) { onDone(errorMessage(err)); } finally { setBusy(false); }
  };
  const lo = d.color?.min_kelvin ?? 1801, hi = d.color?.max_kelvin ?? (po.max || 6535);
  const n = Number(v);
  const ok = v !== "" && Number.isInteger(n) && (n === 0 || (n >= lo && n <= hi));
  return (
    <div className="lr-device small cc-poweron">
      <span><span className="muted">Power-on color temperature</span> {po.available ? current : "unavailable"} <span className="muted">· {po.entity_id}</span></span>
      <p className="muted">Separate from the light's current color. Home Assistant uses 0 for "previous". Changing it writes the setting to the lamp.</p>
      <div className="row">
        <input type="number" min={0} max={hi} step={po.step ?? 1} value={v} placeholder={`${lo}–${hi}`} disabled={!po.available || busy} onChange={(e) => setV(e.target.value)} aria-label="Power-on color temperature in kelvin" />
        <button type="button" disabled={!ok || busy} onClick={() => save(n)}>Set</button>
        <button type="button" disabled={!po.available || busy || po.value === 0} onClick={() => save(0)}>Use previous</button>
      </div>
    </div>
  );
}
