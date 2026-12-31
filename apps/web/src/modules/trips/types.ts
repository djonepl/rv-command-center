export interface TripStop {
  id: string;
  name: string;
  latitude: number;
  longitude: number;
  arrived_at: string;
  departed_at: string | null;
  current: boolean;
  hours: number;
  nights: number;
  source: "auto" | "manual" | "demo";
  /** Set while the place shares its name with this stay. */
  stay_id: string | null;
  /** Someone chose to keep this place's name apart from its stay. */
  separate_name: boolean;
  address: { label?: string | null; road?: string | null; county?: string | null };
  notes: string;
}

export interface TripLeg {
  from_id: string | null;
  to_id: string | null;
  departed_at: string | null;
  arrived_at: string | null;
  kind: "track" | "straight" | "planned";
  distance_km: number;
  hours: number | null;
  points: [number, number][];
  in_progress?: boolean;
}

export interface PlannedStay {
  id: string;
  name: string;
  latitude: number;
  longitude: number;
  arrival_date: string;
  departure_date: string;
  nights: number;
  phase: "upcoming" | "current";
}

export interface TripOverview {
  map: { tile_url: string; attribution: string; max_zoom: number; dark_tiles: boolean };
  days: number;
  stops: TripStop[];
  legs: TripLeg[];
  planned: PlannedStay[];
  current: { latitude: number; longitude: number; status: string; moving: boolean; place: string | null; observed_at: string } | null;
  totals: { places: number; stops: number; nights: number; distance_km: number };
}

export interface SearchResult {
  name: string | null;
  label: string;
  latitude: number;
  longitude: number;
  /** Set when only a simpler form of the address matched: "street" (house number unknown) or "town". */
  approximate?: "street" | "town" | null;
}

/** When the RV really arrived at a stay and left it, as the GPS saw it. */
export interface StayVisit {
  place_id: string;
  arrived_at: string;
  departed_at: string | null;
  current: boolean;
}

export interface RoutePoint {
  latitude: number;
  longitude: number;
  km: number;
  name: string;
  at: string; // when the RV is expected there
  timezone: string;
  wind_side: "side" | "front" | "behind" | null;
  flags: string[];
  weather: {
    temperature_c: number | null; wind_kph: number | null; gust_kph: number | null; rain_mm: number | null; rain_pct: number | null;
    snow_cm: number | null; visibility_m: number | null; condition: string | null; thunder: boolean;
  } | null;
}

export interface RouteHazard {
  kind: string;
  level: 0 | 1 | 2;
  text: string;
  places: number[];
  headline?: string;
  instruction?: string | null;
}

export interface RouteReport {
  stay_id: string;
  name: string;
  on: string;
  travel_day: boolean;
  on_road: boolean;
  leave: string;
  arrive: string;
  basis: "chosen" | "check_out" | "assumed" | "now" | "on_road";
  tz: string;
  built_at: string;
  old: boolean;
  for_rv: boolean;
  height_in: number | null;
  distance_km: number;
  drive_seconds: number;
  alerts_checked: boolean;
  summary: string;
  level: 0 | 1 | 2;
  hazards: RouteHazard[];
  gaps: string[];
  points: RoutePoint[];
}

export interface RouteWeather {
  state: "off" | "none" | "later" | "ask" | "pending" | "ready" | "no_coordinates" | "no_position" | "no_weather";
  trip: { stay_id: string; name: string; on: string; travel_day: boolean; on_road: boolean } | null;
  report: RouteReport | null;
  error: string | null;
}
