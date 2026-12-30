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
