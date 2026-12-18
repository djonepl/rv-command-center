import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, post } from "../../core/api";
import type { NetworkUsage } from "./types";

const tz = () => Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";

export const useNetworkUsage = (days = 30, enabled = true) =>
  useQuery<NetworkUsage>({
    queryKey: ["network", "usage", days],
    queryFn: () => api(`/api/network/usage?days=${days}&tz=${encodeURIComponent(tz())}`),
    refetchInterval: 60_000, enabled,
  });

/** Reorder the connections (best first). The router takes a few seconds to switch, so refresh twice. */
export function useSetPriority(onDone: (msg: string, ok: boolean) => void) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (order: string[]) => post<{ detail: string }>("/api/network/priority", { order }),
    onSuccess: (r) => {
      onDone(r.detail, true);
      for (const ms of [1_500, 6_000, 14_000]) setTimeout(() => qc.invalidateQueries({ queryKey: ["cc", "network"] }), ms);
    },
    onError: (err) => onDone(errorMessage(err), false),
  });
}

/** "1.24 GB", "820 MB", "0 MB". */
export function gb(v: number | null | undefined): string {
  if (v === null || v === undefined) return "—";
  if (v < 1) return `${Math.round(v * 1000)} MB`;
  return `${v < 10 ? v.toFixed(2) : v < 100 ? v.toFixed(1) : Math.round(v)} GB`;
}

/** Move one item up (-1) or down (+1). */
export function moved<T>(list: T[], index: number, by: -1 | 1): T[] {
  const j = index + by;
  if (j < 0 || j >= list.length) return list;
  const out = [...list];
  [out[index], out[j]] = [out[j], out[index]];
  return out;
}

export function toTop<T>(list: T[], index: number): T[] {
  return [list[index], ...list.filter((_, i) => i !== index)];
}
