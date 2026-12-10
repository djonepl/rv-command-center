import { useQuery } from "@tanstack/react-query";
import { api } from "../../core/api";
import type { TripOverview } from "./types";

// Live updates: useControlCenterLiveSync() refreshes ["trips"] on trip events and new GPS positions.
export const useTripOverview = (days?: number, enabled = true) =>
  useQuery<TripOverview>({
    queryKey: ["trips", "overview", days ?? "default"],
    queryFn: () => api(`/api/trips/overview${days !== undefined ? `?days=${days}` : ""}`),
    refetchInterval: 120_000,
    enabled,
  });
