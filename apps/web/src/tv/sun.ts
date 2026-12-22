import type { LocationNow, WeatherNow } from "../modules/control_center/types";

export type Period = "sunrise" | "day" | "sunset" | "night";
/** Minutes either side of sunrise and sunset that count as "sunrise" and "sunset". */
export const SUN_WINDOW = 45;
/** Used only when neither Weather nor Location knows the sun times (no GPS, never online). */
export const FALLBACK_SUN = { rise: 7 * 60, set: 19 * 60 };

/** "2026-12-22T07:12" (already the RV's local time) -> minutes after midnight. */
export function wallMinutes(local: string | null | undefined): number | null {
  const m = local?.match(/T(\d{2}):(\d{2})/);
  return m ? Number(m[1]) * 60 + Number(m[2]) : null;
}

/** Minutes after midnight in the RV's time zone; the TV's own zone when it is unknown or invalid. */
export function minutesIn(tz: string | undefined, now: Date): number {
  try {
    const parts = new Intl.DateTimeFormat("en-US", { hour: "2-digit", minute: "2-digit", hourCycle: "h23", timeZone: tz }).formatToParts(now);
    const get = (t: string) => Number(parts.find((p) => p.type === t)?.value);
    return get("hour") * 60 + get("minute");
  } catch {
    return now.getHours() * 60 + now.getMinutes();
  }
}

/** Today's sun times: Weather (refreshed all day), else the last place lookup, else 7 AM and 7 PM. */
export function sunTimes(weather: WeatherNow | undefined, location: LocationNow | undefined) {
  for (const s of [weather, location]) {
    const rise = wallMinutes(s?.sunrise), set = wallMinutes(s?.sunset);
    if (rise !== null && set !== null && rise < set) return { rise, set, known: true };
  }
  return { ...FALLBACK_SUN, known: false };
}

export function periodAt(minutes: number, sun: { rise: number; set: number }): Period {
  if (Math.abs(minutes - sun.rise) <= SUN_WINDOW) return "sunrise";
  if (Math.abs(minutes - sun.set) <= SUN_WINDOW) return "sunset";
  return minutes > sun.rise && minutes < sun.set ? "day" : "night";
}

const US_STATES: Record<string, string> = {
  alabama: "AL", alaska: "AK", arizona: "AZ", arkansas: "AR", california: "CA", colorado: "CO", connecticut: "CT", delaware: "DE",
  "district of columbia": "DC", florida: "FL", georgia: "GA", hawaii: "HI", idaho: "ID", illinois: "IL", indiana: "IN", iowa: "IA",
  kansas: "KS", kentucky: "KY", louisiana: "LA", maine: "ME", maryland: "MD", massachusetts: "MA", michigan: "MI", minnesota: "MN",
  mississippi: "MS", missouri: "MO", montana: "MT", nebraska: "NE", nevada: "NV", "new hampshire": "NH", "new jersey": "NJ",
  "new mexico": "NM", "new york": "NY", "north carolina": "NC", "north dakota": "ND", ohio: "OH", oklahoma: "OK", oregon: "OR",
  pennsylvania: "PA", "rhode island": "RI", "south carolina": "SC", "south dakota": "SD", tennessee: "TN", texas: "TX", utah: "UT",
  vermont: "VT", virginia: "VA", washington: "WA", "west virginia": "WV", wisconsin: "WI", wyoming: "WY",
};

/** "TX", "us-tx" or "Texas" -> "TX"; anything else -> null. */
export function stateCode(location: LocationNow | undefined): string | null {
  const a = location?.address;
  const code = a?.state_code?.trim().toUpperCase().replace(/^[A-Z]{2}-/, "");
  if (code && /^[A-Z]{2}$/.test(code)) return code;
  return US_STATES[a?.state?.trim().toLowerCase() ?? ""] ?? null;
}
