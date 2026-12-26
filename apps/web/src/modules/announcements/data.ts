import { useEffect } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, post } from "../../core/api";
import { useRealtime } from "../../core/realtime";
import type { AnnouncementsStatus, Delivery, DeliveryStatus, DestinationConfig, SpokenLog, Voice } from "./types";

export const useAnnouncementsStatus = (enabled = true) =>
  useQuery<AnnouncementsStatus>({
    queryKey: ["announcements", "status"], queryFn: () => api("/api/announcements/status"), enabled,
    // While something waits or a speaker is busy, follow closely; otherwise the server pushes changes.
    refetchInterval: (q) => (q.state.data && (q.state.data.queue.length || q.state.data.destinations.some((d) => d.busy)) ? 3_000 : 60_000),
  });

export const useAnnouncementHistory = (destination: string, status: string) =>
  useQuery<{ items: Delivery[] }>({
    queryKey: ["announcements", "history", destination, status],
    queryFn: () => api(`/api/announcements/history?limit=200${destination ? `&destination=${encodeURIComponent(destination)}` : ""}${status ? `&status=${status}` : ""}`),
    refetchInterval: 60_000,
  });

/** The speaker log: everything that was played, newest first. Readable by everyone signed in. */
export const useSpokenLog = (limit = 50, enabled = true) =>
  useQuery<SpokenLog>({
    queryKey: ["announcements", "spoken", limit],
    queryFn: () => api(`/api/announcements/spoken?limit=${limit}`),
    refetchInterval: 60_000, enabled,
  });

export function useRepeatAnnouncement(onDone: (msg: string) => void) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => post<Result>(`/api/announcements/deliveries/${encodeURIComponent(id)}/repeat`),
    onSuccess: (r) => onDone(resultText(r.deliveries)),
    onError: (err) => onDone(errorMessage(err)),
    onSettled: () => qc.invalidateQueries({ queryKey: ["announcements"] }),
  });
}

/** Refresh the page when an announcement is queued, played or dropped, or an alert changes. */
export function useAnnouncementsLiveSync() {
  const { subscribe } = useRealtime();
  const qc = useQueryClient();
  useEffect(() => subscribe((e) => {
    if (e.type === "announcements.updated" || e.type.startsWith("alert.")) qc.invalidateQueries({ queryKey: ["announcements"] });
  }), [subscribe, qc]);
}

type Result = { deliveries: Delivery[]; note: string };

export function useAnnounce(onDone: (msg: string) => void) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: { message: string; destinations: string[] }) => post<Result>("/api/announcements/announce", body),
    onSuccess: (r) => onDone(resultText(r.deliveries)),
    onError: (err) => onDone(errorMessage(err)),
    onSettled: () => qc.invalidateQueries({ queryKey: ["announcements"] }),
  });
}

export function useTestDestination(onDone: (msg: string) => void) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ key, message }: { key: string; message?: string }) =>
      post<Result>(`/api/announcements/destinations/${encodeURIComponent(key)}/test`, message ? { message } : undefined),
    onSuccess: (r) => onDone(resultText(r.deliveries)),
    onError: (err) => onDone(errorMessage(err)),
    onSettled: () => qc.invalidateQueries({ queryKey: ["announcements"] }),
  });
}

export function useClearQueue(onDone: (msg: string) => void) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => post<{ cancelled: number }>("/api/announcements/queue/clear"),
    onSuccess: (r) => onDone(r.cancelled ? `Cleared ${r.cancelled} waiting announcement${r.cancelled === 1 ? "" : "s"}.` : "Nothing was waiting."),
    onError: (err) => onDone(errorMessage(err)),
    onSettled: () => qc.invalidateQueries({ queryKey: ["announcements"] }),
  });
}

export const STATUS_LABEL: Record<DeliveryStatus, string> = {
  queued: "Waiting", sending: "Sending", accepted: "Accepted by Home Assistant", failed: "Failed",
  cancelled: "Cancelled", expired: "Dropped", skipped: "Skipped",
};

export const KIND_LABEL: Record<string, string> = { alert: "Alert", repeat: "Reminder", recovery: "Cleared", manual: "Manual", test: "Test" };

/** One line per destination for a manual or test announcement. "Accepted" never claims it was heard. */
export function resultText(ds: Delivery[]): string {
  return ds.map((d) => `${d.destination_name}: ${d.status === "queued" ? "waiting for the speaker" : STATUS_LABEL[d.status].toLowerCase()}`
    + (d.status === "failed" && d.detail ? ` (${d.detail})` : "")
    + (d.status !== "queued" && voiceText(d) ? `. ${voiceText(d)}` : "")).join(" · ");
}

export const VOICE_LABEL: Record<Voice, string> = { piper: "Piper", atlas: "Atlas" };
export const ATLAS_VOLUME = 45; // suggested for Atlas; never applied by itself

export const seconds = (ms: number) => `${(ms / 1000).toFixed(ms < 995 ? 2 : 1)} s`;

/** "Atlas, 2.3 s", "Atlas, 0.06 s, from cache" or "Piper instead of Atlas: why". Empty when Piper was simply chosen. */
export function voiceText(d: Delivery): string {
  if (!d.voice_requested || !d.voice_used || d.voice_requested === "piper") return "";
  if (d.voice_used !== d.voice_requested) {
    if (!d.voice_fallback) return `${VOICE_LABEL[d.voice_used]}. ${d.voice_reason_text ?? ""}`.trim(); // meant to be so
    return `${VOICE_LABEL[d.voice_used]} instead of ${VOICE_LABEL[d.voice_requested]}${d.voice_reason_text ? `: ${d.voice_reason_text}` : ""}`;
  }
  return `${VOICE_LABEL[d.voice_used]}${d.voice_ms === null ? "" : `, ${seconds(d.voice_ms)}`}${d.voice_cached ? ", from cache" : ""}`;
}

export const statusClass = (s: DeliveryStatus) =>
  s === "accepted" ? "good" : s === "failed" ? "error" : s === "queued" || s === "sending" ? "notice" : "muted";

export function newDestination(taken: string[], player = ""): DestinationConfig {
  let key = "speaker";
  for (let i = 2; taken.includes(key); i++) key = `speaker_${i}`;
  return {
    key, name: "New speaker", type: "ha_media_player", enabled: true, media_player: player, tts_entity: "tts.piper", voice: "piper", language: null,
    media_content_type: "music", volume: 40, severities: ["warning", "critical"], modules: [], quiet_hours: false,
    quiet_start: "22:00", quiet_end: "07:00", quiet_allow: "critical", cooldown_minutes: 10, announce_recovery: false,
    repeat_critical: false, repeat_minutes: 5, repeat_max: 3, message_template: null,
  };
}

export function destinationSummary(d: { severities: string[]; modules: string[]; quiet_hours: string | null; volume: number | null }): string {
  const parts = [d.severities.length ? d.severities.join(", ") : "no alerts"];
  parts.push(d.modules.length ? `from ${d.modules.join(", ")}` : "from every module");
  parts.push(d.volume === null ? "current volume" : `volume ${d.volume}%`);
  if (d.quiet_hours) parts.push(`quiet ${d.quiet_hours}`);
  return parts.join(" · ");
}
