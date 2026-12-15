import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { errorMessage, post, api } from "../../core/api";
import type { CameraNow, CamerasNow, SyncModuleNow } from "./types";

// Under ["cameras"] so the live sync refreshes it when Home Assistant reports a change.
export const useCameras = (enabled = true) =>
  useQuery<CamerasNow>({
    queryKey: ["cameras", "current"], queryFn: () => api("/api/cameras/current"), enabled,
    // While a snapshot is being checked, follow it closely; otherwise the server pushes changes.
    refetchInterval: (q) => (q.state.data?.cameras.some((c) => c.capture.status === "pending") || q.state.data?.capture_all_running ? 3_000 : 60_000),
  });

export const imageUrl = (c: CameraNow) => `/api/cameras/${encodeURIComponent(c.key)}/image?v=${c.image.version ?? "none"}`;

export function useCapture(onMessage: (msg: string | null) => void) {
  const qc = useQueryClient();
  const done = () => qc.invalidateQueries({ queryKey: ["cameras"] });
  return {
    one: useMutation({
      mutationFn: (key: string) => post(`/api/cameras/${encodeURIComponent(key)}/capture`),
      onMutate: () => onMessage(null),
      onError: (err) => onMessage(errorMessage(err)),
      onSettled: done,
    }),
    all: useMutation({
      mutationFn: () => post<{ queued: string[]; skipped: { key: string; reason: string }[] }>("/api/cameras/capture-all"),
      onMutate: () => onMessage(null),
      onSuccess: (r) => onMessage(r.skipped.length ? `Skipped: ${r.skipped.map((s) => `${s.key} (${s.reason})`).join(", ")}` : null),
      onError: (err) => onMessage(errorMessage(err)),
      onSettled: done,
    }),
  };
}

/** "Low", "OK": Blink's battery status word. Never a percentage. */
export function batteryLabel(c: CameraNow): string {
  if (!c.battery) return "Unavailable";
  return c.battery === "ok" ? "OK" : c.battery.charAt(0).toUpperCase() + c.battery.slice(1);
}

export function wifiLabel(v: number | null): string {
  if (v === null) return "Unavailable";
  return v < 0 ? `${Math.round(v)} dBm` : `${v}`;
}

/** °F from Blink, shown in the household's units. */
export function tempLabel(c: CameraNow, imperial: boolean): string {
  const f = c.temperature_f ?? (c.temperature_c !== null ? c.temperature_c * 9 / 5 + 32 : null);
  if (f === null) return "Unavailable";
  return imperial ? `${Math.round(f)}°F` : `${Math.round((f - 32) * 5 / 9)}°C`;
}

export function connectivityLabel(s: SyncModuleNow | { connectivity: string }): string {
  const c = s.connectivity;
  return c === "online" ? "Online" : c === "unknown" ? "Unknown" : c === "unavailable" ? "Unavailable" : c.charAt(0).toUpperCase() + c.slice(1);
}

export function armedLabel(armed: boolean | null): string {
  return armed === null ? "Unknown" : armed ? "Armed" : "Disarmed";
}

export function captureLabel(c: CameraNow): string | null {
  switch (c.capture.status) {
    case "pending": return "Snapshot requested. Waiting for a new image…";
    case "new_image": return c.capture.message ?? "New snapshot received.";
    case "no_new_image": return "Capture requested — no new image received.";
    case "failed": return c.capture.message ?? "Snapshot request failed.";
    default: return null;
  }
}

/** Absolute local date and time, for image details. */
export const fullTime = (iso: string | null | undefined) => (iso ? new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "medium" }) : "—");
