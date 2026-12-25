/**
 * RVCC's readings as short TV texts. Pure functions: the same data the dashboard uses goes in, and
 * missing or old readings come out as such. An unknown sensor is never reported as fine.
 */
import { byRoom, inControls, isTank, shownState } from "../modules/compass/data";
import type { CompassNow, DeviceNow } from "../modules/compass/types";
import { temp, watts, type Units } from "../modules/control_center/format";
import type { DataStatus, EquipmentWithReading, LocationNow, NetworkNow, Wan, WeatherNow } from "../modules/control_center/types";
import type { PropaneNow, TankNow as PropaneTank } from "../modules/propane/types";
import type { SmartDevice, SmartNow } from "../modules/smart_devices/types";
import { groupLabel, hasMedia, isPlaying, pickPlayer, stateText } from "../modules/sonos/data";
import type { SonosNow, SonosPlayer } from "../modules/sonos/types";
import { measureOf } from "../modules/tbb_power/data";
import type { TBBNow } from "../modules/tbb_power/types";
import type { Profile } from "./routes";

export type Tone = "normal" | "ok" | "warn" | "bad" | "muted";
/** The three lines of a Home tile. */
export interface Summary { main: string; sub: string; tone: Tone }

export const LOADING: Summary = { main: "—", sub: "Loading…", tone: "muted" };
export const UNAVAILABLE = "Unavailable";
const usable = (s: DataStatus | undefined) => s === "live" || s === "demo" || s === "stale";
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
export const pct = (v: number | null | undefined) => (v === null || v === undefined || !Number.isFinite(v) ? "—" : `${Math.round(v)}%`);
export const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

// ---- weather and place -------------------------------------------------------------------------
export function weatherSummary(w: WeatherNow | undefined, units: Units): Summary {
  if (!w) return LOADING;
  if (!usable(w.status) || w.temperature_c === undefined) return { main: "—", sub: "Weather unavailable", tone: "muted" };
  const cond = w.condition ?? "";
  return { main: temp(w.temperature_c, units), sub: w.status === "stale" ? `${cond} · old reading` : cond, tone: w.status === "stale" ? "warn" : "normal" };
}

/** "Houston, TX", or the campground's name when there is no town. */
export function placeText(l: LocationNow | undefined): string | null {
  if (!l || !usable(l.status)) return null;
  const a = l.address;
  if (a?.locality) return a.state_code ? `${a.locality}, ${a.state_code}` : a.locality;
  return a?.label ?? l.place ?? null;
}

/** Parked or Traveling, only while the position is current. */
export function travelText(l: LocationNow | undefined): "Parked" | "Traveling" | null {
  if (!l || (l.status !== "live" && l.status !== "demo") || l.moving === undefined) return null;
  return l.moving ? "Traveling" : "Parked";
}

// ---- climate -----------------------------------------------------------------------------------
export interface Inside { text: string; label: string; humidity: string | null; stale: boolean; known: boolean }

const norm = (s: string) => s.toLowerCase().replace(/[^a-z0-9]/g, "");

/** The room this TV is in: the one chosen in its settings, else the room named like the profile. */
export function roomFor(pref: string, profile: Profile, rooms: string[]): string | null {
  if (pref) return rooms.find((r) => r === pref) ?? null;
  if (profile === "default") return null;
  const want = norm(profile);
  return rooms.find((r) => norm(r) === want) ?? rooms.find((r) => norm(r).includes(want) || (norm(r).length > 3 && want.startsWith(norm(r)))) ?? null;
}

const NOT_ROOM = /fridge|freezer|outside|outdoor|bay|basement|storage/i;

export function insideTemp(smart: SmartNow | undefined, climate: EquipmentWithReading[] | undefined, room: string | null, units: Units): Inside {
  const devices = (smart?.devices ?? []).filter((d) => d.climate);
  const own = room ? devices.find((d) => d.room === room) : undefined;
  if (own?.climate) {
    const c = own.climate;
    const t = c.temperature ?? c.last_known_temperature, h = c.humidity ?? c.last_known_humidity;
    if (t !== null) return { text: `${Math.round(t)}${c.unit}`, label: own.room, humidity: h === null ? null : pct(h), stale: c.temperature === null, known: true };
  }
  const avg = smart?.average;
  if (avg && avg.temperature !== null && avg.used > 0) {
    return { text: `${Math.round(avg.temperature)}${avg.unit}`, label: avg.used < avg.count ? `Inside · ${avg.used} of ${avg.count} sensors` : "Inside",
      humidity: avg.humidity === null ? null : pct(avg.humidity), stale: false, known: true };
  }
  const indoor = (climate ?? []).filter((e) => !NOT_ROOM.test(`${e.config.place ?? ""} ${e.name}`));
  const t = indoor.find((e) => e.kind === "temperature" && usable(e.reading.status) && num(e.reading.value) !== null);
  if (t) {
    const h = indoor.find((e) => e.kind === "humidity" && usable(e.reading.status) && num(e.reading.value) !== null);
    return { text: temp(num(t.reading.value), units), label: "Inside", humidity: h ? pct(num(h.reading.value)) : null, stale: t.reading.status === "stale", known: true };
  }
  return { text: "—", label: devices.length || indoor.some((e) => e.kind === "temperature") ? "Sensors unavailable" : "No sensors set up", humidity: null, stale: false, known: false };
}

export function climateSummary(i: Inside): Summary {
  if (!i.known) return { main: "—", sub: i.label, tone: "muted" };
  return { main: i.text, sub: `${i.label}${i.stale ? " · last known" : i.humidity ? ` · ${i.humidity} humidity` : ""}`, tone: i.stale ? "warn" : "normal" };
}

// ---- power -------------------------------------------------------------------------------------
export interface PowerInfo {
  /** State of charge, only when a battery monitor reports one. Never estimated from voltage. */
  soc: number | null; socStale: boolean;
  volts: number | null; voltsFrom: string | null;
  shore: "on" | "off" | "unknown"; shoreText: string;
  solarW: number | null;
  loadW: number | null;
}
const LINE_VOLTS = 90;

export function powerInfo(equipment: EquipmentWithReading[] | undefined, tbb: TBBNow | undefined, compass: CompassNow | undefined): PowerInfo {
  const eq = equipment ?? [];
  const battery = eq.find((e) => e.kind === "battery" && usable(e.reading.status) && num(e.reading.value) !== null);
  const flow = (role: string) => {
    const f = eq.filter((e) => e.kind === "power" && e.config.role === role && (e.reading.status === "live" || e.reading.status === "demo") && num(e.reading.value) !== null);
    return f.length ? f.reduce((s, e) => s + num(e.reading.value)!, 0) : null;
  };
  const measured = (kind: string, key: string) => {
    for (const d of tbb?.devices ?? []) {
      const m = d.kind === kind && (d.status === "online" || d.status === "degraded") ? measureOf(d, key) : undefined;
      if (m?.status === "ok" && num(m.value) !== null) return { v: num(m.value)!, name: d.name };
    }
    return null;
  };
  const cv = compass?.devices.find((d) => d.kind === "dc_voltage" && d.available && num(d.value) !== null);
  const eqV = eq.find((e) => e.kind === "voltage" && /batt/i.test(e.name) && (e.reading.status === "live" || e.reading.status === "demo") && num(e.reading.value) !== null);
  const volts = measured("solar_charger", "battery_voltage") ?? measured("inverter", "battery_voltage")
    ?? (cv ? { v: cv.value!, name: "Compass" } : eqV ? { v: num(eqV.reading.value)!, name: eqV.name } : null);
  const acIn = measured("inverter", "ac_input_voltage");
  const cAc = compass?.devices.find((d) => d.kind === "ac_voltage" && d.available && num(d.value) !== null);
  const shoreW = flow("shore");
  const ac = acIn?.v ?? cAc?.value ?? null;
  const shore = ac !== null ? (ac >= LINE_VOLTS ? "on" : "off") : shoreW !== null ? (shoreW > 5 ? "on" : "unknown") : "unknown";
  const solar = measured("solar_charger", "output_power");
  return {
    soc: battery ? num(battery.reading.value) : null, socStale: battery?.reading.status === "stale",
    volts: volts?.v ?? null, voltsFrom: volts?.name ?? null,
    shore, shoreText: shore === "on" ? "Shore power" : shore === "off" ? "No shore power" : "Shore unknown",
    solarW: solar?.v ?? flow("solar"), loadW: flow("load"),
  };
}

export function powerSummary(p: PowerInfo): Summary {
  const sub = p.shore !== "unknown" ? p.shoreText : p.solarW !== null && p.solarW > 5 ? `Solar ${watts(p.solarW)}` : p.shoreText;
  if (p.soc !== null) return { main: pct(p.soc), sub: p.socStale ? `${sub} · old reading` : sub, tone: p.socStale ? "warn" : p.soc <= 20 ? "bad" : p.soc <= 40 ? "warn" : "ok" };
  if (p.volts !== null) return { main: `${p.volts.toFixed(1)} V`, sub, tone: "ok" };
  return { main: "—", sub: "Battery unavailable", tone: "muted" };
}

// ---- tanks -------------------------------------------------------------------------------------
export type TankKind = "fresh" | "gray" | "black";
export interface Tank { key: string; name: string; type: TankKind; value: number | null; severity: "warning" | "critical" | null; stale: boolean; note: string | null }
export const TANK_LABEL: Record<TankKind, string> = { fresh: "Fresh", gray: "Gray", black: "Black" };
const TANK_ORDER: TankKind[] = ["fresh", "gray", "black"];

export function tankList(compass: CompassNow | undefined, equipment: EquipmentWithReading[] | undefined): Tank[] {
  const cp = (compass?.devices ?? []).filter((d) => isTank(d) && d.installed !== "not_installed" && d.enabled);
  const out: Tank[] = cp.length
    ? cp.map((d) => ({
        key: d.key, name: d.name.replace(/\bGrey\b/g, "Gray"), type: d.tank_type === "grey" ? "gray" : d.tank_type ?? "fresh",
        value: d.available ? num(d.value) : null, severity: d.available ? d.severity ?? null : null, stale: false,
        note: d.estimated_gal != null ? `≈ ${d.estimated_gal} of ${d.capacity_gal} gal` : d.fill_label ?? null,
      }))
    : (equipment ?? []).filter((e) => ["fresh", "gray", "black"].includes(String(e.config.tank_type))).map((e) => ({
        key: e.id, name: e.name, type: e.config.tank_type as TankKind, value: usable(e.reading.status) ? num(e.reading.value) : null,
        severity: null, stale: e.reading.status === "stale", note: null,
      }));
  return out.sort((a, b) => TANK_ORDER.indexOf(a.type) - TANK_ORDER.indexOf(b.type));
}

export interface TankRow { type: TankKind; label: string; value: number | null; severity: Tank["severity"]; count: number; missing: number; stale: boolean }

/** One bar per kind of tank: the fullest one, and how many of them have no reading. */
export function tankRows(tanks: Tank[]): TankRow[] {
  return TANK_ORDER.flatMap((type) => {
    const list = tanks.filter((t) => t.type === type);
    if (!list.length) return [];
    const read = list.filter((t) => t.value !== null);
    const top = read.length ? read.reduce((m, t) => (t.value! > m.value! ? t : m)) : null;
    return [{ type, label: TANK_LABEL[type], value: top?.value ?? null, severity: top?.severity ?? null, count: list.length, missing: list.length - read.length, stale: top?.stale ?? false }];
  });
}

/** Says what the bars show, or that a tank is missing from them. */
export function tankNote(rows: TankRow[]): string {
  const missing = rows.reduce((n, r) => n + r.missing, 0);
  if (missing) return `${plural(missing, "tank")} not reporting`;
  return rows.some((r) => r.count > 1) ? "Fullest of each" : "";
}

// ---- propane -----------------------------------------------------------------------------------
export interface Bottle { key: string; side: string; value: number | null; stale: boolean; status: PropaneTank["status"]; tank: PropaneTank }

export function bottles(p: PropaneNow | undefined): Bottle[] {
  const side = (t: PropaneTank) => {
    const s = `${t.location} ${t.name}`;
    return /\b(drv|driver|ds)\b/i.test(s) ? "Driver" : /\b(psg|passenger|ps|curb)\b/i.test(s) ? "Passenger" : t.name;
  };
  return (p?.tanks ?? []).map((t) => ({ key: t.key, side: side(t), value: t.availability === "ok" || t.availability === "stale" ? t.percent : null, stale: t.availability === "stale", status: t.status, tank: t }))
    .sort((a, b) => Number(a.side !== "Driver") - Number(b.side !== "Driver"));
}

// ---- protection --------------------------------------------------------------------------------
export interface Guard { id: string; name: string; room: string; kind: "leak" | "contact"; state: "wet" | "dry" | "open" | "closed" | "unavailable"; device: SmartDevice | null; since: string | null }
export const GUARD_TEXT: Record<Guard["state"], string> = { wet: "Water detected", dry: "Dry", open: "Open", closed: "Closed", unavailable: "Unavailable" };
const GUARD_RANK: Record<Guard["state"], number> = { wet: 0, unavailable: 1, open: 2, dry: 3, closed: 4 };

export function guards(smart: SmartNow | undefined, safety: EquipmentWithReading[] | undefined): Guard[] {
  const out: Guard[] = [];
  for (const d of smart?.devices ?? []) {
    if (d.enabled === false) continue;
    if (d.leak) out.push({ id: d.key, name: d.name, room: d.room, kind: "leak", device: d, since: d.leak.since, state: d.leak.active ? "wet" : d.leak.state === "dry" ? "dry" : "unavailable" });
    else if (d.contact) out.push({ id: d.key, name: d.name, room: d.room, kind: "contact", device: d, since: d.contact.open_since, state: d.contact.state === "open" ? "open" : d.contact.state === "closed" ? "closed" : "unavailable" });
  }
  for (const e of safety ?? []) {
    if (e.kind !== "leak" && e.kind !== "door") continue;
    const v = (e.reading.status === "live" || e.reading.status === "demo") && typeof e.reading.value === "boolean" ? e.reading.value : null;
    out.push({ id: `eq:${e.id}`, name: e.name, room: "", kind: e.kind === "leak" ? "leak" : "contact", device: null, since: null,
      state: v === null ? "unavailable" : e.kind === "leak" ? (v ? "wet" : "dry") : v ? "open" : "closed" });
  }
  // Anything that needs a look first, then the leak sensors together and the doors together.
  return out.sort((a, b) => GUARD_RANK[a.state] - GUARD_RANK[b.state] || Number(a.kind === "contact") - Number(b.kind === "contact"));
}

export function protectionSummary(list: Guard[], loaded: boolean): Summary {
  if (!loaded) return LOADING;
  if (!list.length) return { main: "—", sub: "No sensors set up", tone: "muted" };
  const of = (s: Guard["state"]) => list.filter((g) => g.state === s);
  const wet = of("wet"), off = of("unavailable"), open = of("open");
  const names = (l: Guard[]) => (l.length === 1 ? l[0].name : `${l[0].name} +${l.length - 1}`);
  if (wet.length) return { main: wet.length > 1 ? `${wet.length} leaks` : "Leak", sub: names(wet), tone: "bad" };
  if (off.length) return { main: `${off.length} offline`, sub: names(off) + (open.length ? ` · ${open.length} open` : ""), tone: "warn" };
  if (open.length) return { main: `${open.length} open`, sub: names(open), tone: "warn" };
  return { main: "All clear", sub: [list.some((g) => g.kind === "leak") && "Dry", list.some((g) => g.kind === "contact") && "Closed"].filter(Boolean).join(" · "), tone: "ok" };
}

// ---- lights ------------------------------------------------------------------------------------
export interface Room { name: string; label: string; lights: DeviceNow[]; on: number; off: number; missing: number; state: "on" | "off" | "mixed" | "unavailable"; canControl: boolean; blocked: string | null }

export const lightList = (c: CompassNow | undefined) => (c?.devices ?? []).filter((d) => inControls(d) && d.enabled);

export function rooms(c: CompassNow | undefined): Room[] {
  return byRoom(lightList(c)).map(([name, lights]) => {
    const ready = lights.filter((d) => d.available);
    const on = ready.filter((d) => shownState(d).on === true).length;
    const off = ready.filter((d) => shownState(d).on === false).length;
    // Lights without a room have no group command on the server: they are switched one by one.
    const named = lights.every((d) => d.room);
    const can = named && lights.some((d) => d.can_control);
    return {
      name, label: name, lights, on, off, missing: lights.length - on - off,
      state: on + off === 0 ? "unavailable" : on === 0 ? "off" : on === lights.length ? "on" : "mixed",
      canControl: can,
      blocked: can ? null : lights.find((d) => d.control_blocked)?.control_blocked?.message ?? (named ? "These lights can't be switched right now." : "Open the room to switch each light."),
    };
  });
}

export function roomText(r: Room): string {
  if (r.state === "unavailable") return UNAVAILABLE;
  const gone = r.missing ? ` · ${r.missing} unavailable` : "";
  if (r.state === "mixed") return r.off ? `${r.on} of ${r.lights.length} on` + (r.missing ? gone : "") : `On${gone}`;
  return (r.state === "on" ? "On" : "Off") + gone;
}

export function lightsSummary(c: CompassNow | undefined): Summary {
  if (!c) return LOADING;
  const l = lightList(c);
  if (!l.length) return { main: "—", sub: "No lights set up", tone: "muted" };
  const known = l.filter((d) => d.available && shownState(d).on !== null);
  if (!known.length) return { main: UNAVAILABLE, sub: c.health.label, tone: "muted" };
  const on = known.filter((d) => shownState(d).on).length;
  const gone = l.length - known.length;
  return { main: on ? `${on} on` : gone ? "None on" : "All off", sub: gone ? `${gone} unavailable` : "", tone: gone ? "warn" : on ? "ok" : "normal" };
}

export function lightText(d: DeviceNow): string {
  if (!d.available) return d.found ? UNAVAILABLE : "Not in Home Assistant";
  if (d.pending?.status === "sent") return d.pending.action === "on" ? "Turning on…" : "Turning off…";
  const { on, brightness } = shownState(d);
  if (d.pending) return `${on ? "On" : "Off"} · ${d.pending.status === "failed" ? "command failed" : "not confirmed"}`;
  if (on === null) return "Unknown";
  return on ? (brightness !== null && d.kind !== "switched_light" ? `On · ${brightness}%` : "On") : "Off";
}

// ---- internet ----------------------------------------------------------------------------------
export interface Internet extends Summary { kind: "cellular" | "satellite" | "wifi" | "wired" | "none" | "unknown"; bars: number | null; active: Wan | null }

export function wanKind(w: Pick<Wan, "name" | "interface" | "carrier" | "technology">): Internet["kind"] {
  const s = `${w.name} ${w.interface ?? ""}`;
  if (/starlink|satellite/i.test(s)) return "satellite";
  if (w.carrier || w.technology || /cell|modem|\bsim|lte|5g|at&t|t-?mobile|verizon/i.test(s)) return "cellular";
  if (/wi-?fi|repeater|wwan|wlan/i.test(s)) return "wifi";
  return "wired";
}

export function internetSummary(n: NetworkNow | undefined): Internet {
  const none = { bars: null, active: null };
  if (!n) return { ...LOADING, kind: "unknown", ...none };
  if (!usable(n.status)) return { main: "—", sub: "Status unavailable", tone: "muted", kind: "unknown", ...none };
  const old = n.status === "stale" ? " · old reading" : "";
  const active = n.wans?.find((w) => w.name === n.active_wan) ?? null;
  if (!n.active_wan) return { main: "Offline", sub: `No connection in use${old}`, tone: "bad", kind: "none", ...none };
  const kind = active ? wanKind(active) : wanKind({ name: n.active_wan });
  const troubled = active !== null && active.state !== "up" && active.state !== "unknown";
  const ms = active?.latency_ms != null ? `${Math.round(active.latency_ms)} ms` : "Connected";
  const sub = kind === "cellular" ? active?.carrier ?? n.cellular?.carrier ?? n.active_wan : ms;
  return {
    main: kind === "cellular" ? "Cellular" : n.active_wan, sub: (troubled ? "No internet" : sub) + old,
    tone: troubled ? "bad" : old || n.failover_active ? "warn" : "normal", kind, bars: kind === "cellular" ? n.cellular?.bars ?? null : null, active,
  };
}

// ---- media -------------------------------------------------------------------------------------
export function mediaSummary(s: SonosNow | undefined): Summary & { player: SonosPlayer | null } {
  if (!s) return { ...LOADING, player: null };
  const p = pickPlayer(s.players, null);
  if (!p) return { main: "—", sub: "No speakers set up", tone: "muted", player: null };
  if (!p.available) return { main: UNAVAILABLE, sub: p.name, tone: "muted", player: p };
  const main = isPlaying(p) ? "Playing" : hasMedia(p) ? "Paused" : stateText(p);
  return { main, sub: `${groupLabel(p)} Sonos`, tone: isPlaying(p) ? "ok" : "normal", player: p };
}

/** A picture for a scene's button, from its own icon name or the words in its name. */
export function sceneIcon(name: string, icon = ""): "movie" | "moon" | "sunrise" | "power" | "scene" {
  const s = `${name} ${icon}`.toLowerCase();
  if (/movie|film|cinema|theat|tv\b/.test(s)) return "movie";
  if (/night|sleep|bed|moon/.test(s)) return "moon";
  if (/morning|sunrise|wake|dawn|sun\b/.test(s)) return "sunrise";
  if (/\boff\b/.test(s)) return "power";
  return "scene";
}
