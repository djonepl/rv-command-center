import { useQuery } from "@tanstack/react-query";
import { api } from "../../core/api";
import type { RouteWeather, StayVisit, TripOverview } from "./types";

// Live updates: useControlCenterLiveSync() refreshes ["trips"] on trip events and new GPS positions.
export const useTripOverview = (days?: number, enabled = true) =>
  useQuery<TripOverview>({
    queryKey: ["trips", "overview", days ?? "default"],
    queryFn: () => api(`/api/trips/overview${days !== undefined ? `?days=${days}` : ""}`),
    refetchInterval: 120_000,
    enabled,
  });

/** The weather along the drive to the next stay. */
export const useRouteWeather = () =>
  useQuery<RouteWeather>({ queryKey: ["trips", "route-weather"], queryFn: () => api("/api/trips/route-weather"), refetchInterval: 120_000 });

/** The visit the trip log saw for each stay, by stay id. */
export const useStayVisits = (enabled: boolean) =>
  useQuery<Record<string, StayVisit>>({ queryKey: ["trips", "by-stay"], queryFn: () => api("/api/trips/by-stay"), enabled });
