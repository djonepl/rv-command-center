import { hexToHs, hsToHex } from "./logic";
import type { HS, LightOption, Preset } from "./types";
import { kelvinRgb } from "../compass/ColorControl";

interface Value { hs_color: HS | null; color_temp_kelvin: number | null }

/** Color for a color light: keep as is, one of the saved presets, any color, or a white temperature. */
export function ColorPick({ light, presets, value, onChange, whiteAllowed = true }: {
  light: LightOption | undefined; presets: Preset[]; value: Value; onChange: (v: Value) => void; whiteAllowed?: boolean;
}) {
  if (!light || (!light.color && !light.white)) return null;
  const lo = light.min_kelvin ?? 2000;
  const hi = light.max_kelvin ?? 6500;
  const usable = presets.filter((p) => (p.hs ? light.color : whiteAllowed && light.white && p.kelvin && p.kelvin >= lo - 50 && p.kelvin <= hi + 50));
  const isPreset = (p: Preset) => (p.hs && value.hs_color ? Math.abs(p.hs[0] - value.hs_color[0]) < 1 && Math.abs(p.hs[1] - value.hs_color[1]) < 1
    : p.kelvin != null && p.kelvin === value.color_temp_kelvin);
  const none = !value.hs_color && !value.color_temp_kelvin;
  return (
    <div className="au-color">
      <div className="chips" role="group" aria-label="Color">
        <button type="button" className={`chip ${none ? "on" : ""}`} onClick={() => onChange({ hs_color: null, color_temp_kelvin: null })}>No change</button>
        {usable.map((p) => {
          const css = p.hs ? hsToHex(p.hs) : `rgb(${kelvinRgb(p.kelvin ?? 3000).join(",")})`;
          return (
            <button key={p.key} type="button" className={`chip ${isPreset(p) ? "on" : ""}`}
              onClick={() => onChange(p.hs ? { hs_color: p.hs, color_temp_kelvin: null } : { hs_color: null, color_temp_kelvin: p.kelvin })}>
              <span className="au-swatch" style={{ background: css }} aria-hidden="true" />{p.name}
            </button>
          );
        })}
      </div>
      <div className="row au-color-custom">
        {light.color && (
          <label className="field"><span>Any color</span>
            <input type="color" value={value.hs_color ? hsToHex(value.hs_color) : "#ff0000"}
              onChange={(e) => onChange({ hs_color: hexToHs(e.target.value), color_temp_kelvin: null })} /></label>
        )}
        {whiteAllowed && light.white && (
          <label className="field"><span>White ({lo}–{hi} K)</span>
            <input type="number" min={lo} max={hi} step={50} value={value.color_temp_kelvin ?? ""} placeholder="2700"
              onChange={(e) => onChange({ hs_color: null, color_temp_kelvin: e.target.value ? Number(e.target.value) : null })} /></label>
        )}
      </div>
    </div>
  );
}
