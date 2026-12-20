import type { Action, AutomationInput, Condition, HS, Options, SensorOption, Trigger } from "./types";

export const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export const newTrigger = (patch: Partial<Trigger> = {}): Trigger => ({
  type: "entity", entity_id: "", operator: "equals", value: "on", for_seconds: 0, event: "sunset", offset_minutes: 0,
  at: "19:00", days: [], severity: "warning", modules: [], ...patch,
});

export const newCondition = (patch: Partial<Condition> = {}): Condition => ({
  type: "dark", sunset_offset_minutes: 0, sunrise_offset_minutes: 0, start: "22:00", end: "07:00", days: [],
  entity_id: "", operator: "equals", value: "", ...patch,
});

export const newAction = (patch: Partial<Action> = {}): Action => ({
  type: "light", device: "", on: true, brightness_pct: null, hs_color: null, color_temp_kelvin: null, times: 3,
  seconds: 1, until_end: false, scene: "", entity_id: "", message: "", destinations: [], delay_seconds: 10, ...patch,
});

export const EMPTY: AutomationInput = {
  name: "", enabled: true, triggers: [newTrigger()], conditions: [], actions: [newAction()], end: "restore",
  end_actions: [], end_after_minutes: null, cooldown_seconds: 0,
};

/** Hue 0-360 / saturation 0-100 (Home Assistant's hs_color) to #rrggbb at full brightness. */
export function hsToHex([h, s]: HS): string {
  const sat = s / 100;
  const f = (n: number) => {
    const k = (n + h / 60) % 6;
    return Math.round(255 * (1 - sat * Math.max(0, Math.min(k, 4 - k, 1))));
  };
  return `#${[f(5), f(3), f(1)].map((v) => v.toString(16).padStart(2, "0")).join("")}`;
}

/** #rrggbb to hue/saturation (brightness is a separate setting). */
export function hexToHs(hex: string): HS {
  const m = /^#?([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})$/i.exec(hex.trim());
  if (!m) return [0, 0];
  const [r, g, b] = [m[1], m[2], m[3]].map((x) => parseInt(x, 16) / 255);
  const max = Math.max(r, g, b);
  const d = max - Math.min(r, g, b);
  let h = 0;
  if (d > 0) {
    if (max === r) h = ((g - b) / d) % 6;
    else if (max === g) h = (b - r) / d + 2;
    else h = (r - g) / d + 4;
  }
  h = Math.round(((h * 60) + 360) % 360);
  const s = max === 0 ? 0 : Math.round((d / max) * 100);
  return [h, s];
}

/** What an on/off sensor's states mean, so a rule never has to guess "on". */
export function sensorChoices(role: SensorOption["role"]): { label: string; operator: Trigger["operator"]; value: string }[] {
  if (role === "contact") return [{ label: "opens", operator: "equals", value: "on" }, { label: "closes", operator: "equals", value: "off" }];
  if (role === "leak") return [{ label: "detects water", operator: "equals", value: "on" }, { label: "is dry again", operator: "equals", value: "off" }];
  return [{ label: "goes above", operator: "above", value: "" }, { label: "goes below", operator: "below", value: "" }];
}

const OP_WORDS: Record<Trigger["operator"], string> = {
  above: "goes above", below: "goes below", equals: "becomes", not_equals: "is no longer", unavailable: "becomes unavailable",
};

function sensorName(entityId: string, opts?: Options): string {
  const s = opts?.sensors.find((x) => x.entity_id === entityId);
  return s ? s.name : entityId;
}

export function triggerText(t: Trigger, opts?: Options): string {
  if (t.type === "entity") {
    const s = opts?.sensors.find((x) => x.entity_id === t.entity_id);
    const choice = s ? sensorChoices(s.role).find((c) => c.operator === t.operator && (c.value === "" || c.value === t.value)) : null;
    const what = choice ? `${choice.label}${choice.value === "" ? ` ${t.value}` : ""}` : `${OP_WORDS[t.operator]}${t.operator === "unavailable" ? "" : ` ${t.value}`}`;
    return `${sensorName(t.entity_id, opts)} ${what}${t.for_seconds ? ` for ${t.for_seconds} s` : ""}`;
  }
  if (t.type === "sun") {
    if (!t.offset_minutes) return `At ${t.event}`;
    return `${Math.abs(t.offset_minutes)} min ${t.offset_minutes > 0 ? "after" : "before"} ${t.event}`;
  }
  if (t.type === "time") return `At ${t.at}${t.days.length ? ` on ${t.days.map((d) => DAYS[d]).join(", ")}` : ""}`;
  return `A ${t.severity === "info" ? "" : t.severity + " or worse "}alert is raised`;
}

export function conditionText(c: Condition, opts?: Options): string {
  const off = (m: number, what: string) => (m ? `${Math.abs(m)} min ${m > 0 ? "after" : "before"} ${what}` : what);
  if (c.type === "dark") return `it's dark (${off(c.sunset_offset_minutes, "sunset")} to ${off(c.sunrise_offset_minutes, "sunrise")})`;
  if (c.type === "light") return "it's daylight";
  if (c.type === "time") return `between ${c.start} and ${c.end}${c.days.length ? ` (${c.days.map((d) => DAYS[d]).join(", ")})` : ""}`;
  return `${sensorName(c.entity_id, opts)} is ${c.operator === "equals" ? "" : OP_WORDS[c.operator] + " "}${c.value}`.replace(/\s+/g, " ");
}

function colorWords(a: { hs_color: HS | null; color_temp_kelvin: number | null }, opts?: Options): string {
  if (a.hs_color) {
    const p = opts?.presets.find((x) => x.hs && Math.abs(x.hs[0] - a.hs_color![0]) < 1 && Math.abs(x.hs[1] - a.hs_color![1]) < 1);
    return p ? ` ${p.name.toLowerCase()}` : " in color";
  }
  if (a.color_temp_kelvin) return ` at ${a.color_temp_kelvin} K`;
  return "";
}

export function actionText(a: Action, opts?: Options): string {
  const light = opts?.lights.find((l) => l.key === a.device)?.name ?? a.device;
  switch (a.type) {
    case "light":
      return a.on ? `Turn ${light} on${colorWords(a, opts)}${a.brightness_pct ? ` at ${a.brightness_pct}%` : ""}` : `Turn ${light} off`;
    case "flash":
      return `Flash ${light}${colorWords(a, opts)} ${a.until_end ? "until it ends" : `${a.times}×`}`;
    case "scene":
      return `Run scene ${opts?.scenes.find((s) => s.key === a.scene)?.name ?? a.scene}`;
    case "switch":
      return `Turn ${a.entity_id} ${a.on ? "on" : "off"}`;
    case "script":
      return `Run ${a.entity_id}`;
    case "announce":
      return `Say "${a.message}"`;
    case "delay":
      return `Wait ${a.delay_seconds} s`;
  }
}

export function hasEntityTrigger(r: AutomationInput): boolean {
  return r.triggers.some((t) => t.type === "entity");
}

export function endText(r: AutomationInput): string {
  const when = [hasEntityTrigger(r) ? "when the sensor goes back" : null, r.end_after_minutes ? `after ${r.end_after_minutes} min` : null]
    .filter(Boolean).join(" or ");
  if (!when || r.end === "nothing") return "";
  return r.end === "restore" ? `Afterwards (${when}): put the lights back` : `Afterwards (${when}): ${r.end_actions.length} action${r.end_actions.length === 1 ? "" : "s"}`;
}
