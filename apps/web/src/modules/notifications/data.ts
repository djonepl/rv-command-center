import { useEffect } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post, put } from "../../core/api";
import { useRealtime } from "../../core/realtime";
import { saveError } from "../atlas/data";

export type Priority = "info" | "warning" | "urgent" | "critical";
export type Level = Priority | "off";
export type Allow = "urgent" | "critical" | "none";
export interface Device { service: string; name: string; platform: "ios" | "android"; enabled: boolean; critical_alerts: boolean; available?: boolean | null }
export interface Preferences {
  enabled: boolean; push: boolean; in_app: boolean; categories: Partial<Record<string, Level>>;
  quiet_hours: boolean; quiet_start: string; quiet_end: string; quiet_allow: Allow;
}
export interface Recipient extends Preferences { id: string; name: string; user_id: string | null; devices: Device[] }
export type RecipientDraft = Omit<Recipient, "id"> & { id: string | null };
export interface Settings {
  active: boolean; push: boolean; in_app: boolean; speech: boolean; speech_level: Level; speech_destinations: string[]; personality: boolean;
  categories: Partial<Record<string, Level>>; push_recovery: boolean; local_fallback: boolean; critical_alerts: boolean; critical_volume: number;
  cooldown_minutes: number; repeat_seconds: number; alert_repeat_minutes: number; max_attempts: number; public_url: string; history_days: number;
}
export interface Status {
  active: boolean; problem: string | null; homeassistant: string; phones: string[] | null; phones_checked_at: string | null;
  speech: { on: boolean; module: boolean; speakers: string[] };
  last_success: { at: string; to: string; opened_at: string | null } | null;
  last_failure: { at: string; to: string; detail: string } | null;
}
export interface Category { id: string; label: string; default: Level; future: boolean }
export interface Delivery {
  id: string; channel: "push" | "speech" | "in_app"; round: number; recipient: string; device: string | null; status: string; detail: string | null;
  attempts: number; created_at: string; next_attempt_at: string | null; finished_at: string | null; opened_at: string | null; fallback: boolean; speakers?: string[];
}
export interface Item {
  id: string; source: "module" | "alert" | "recovery" | "test"; module: string; category: string; severity: Priority; title: string; message: string; text: string;
  url: string | null; state: string; created_at: string; last_at: string | null; rounds: number; suppressed: number; repeating: boolean; ack_stops: boolean;
  ended_at: string | null; end_reason: string | null; acknowledged_at: string | null; acknowledged_by: string | null; deliveries?: Delivery[];
}

const KEY = "notifications";
export const useStatus = (enabled = true) => useQuery<Status>({ queryKey: [KEY, "status"], queryFn: () => api("/api/notifications/status"), refetchInterval: 30_000, enabled });
export const useCatalog = () => useQuery<{ categories: Category[] }>({ queryKey: [KEY, "catalog"], queryFn: () => api("/api/notifications/catalog"), staleTime: Infinity });
export const useRecipients = () => useQuery<{ items: Recipient[] }>({ queryKey: [KEY, "recipients"], queryFn: () => api("/api/notifications/recipients") });
export const useMyPreferences = () => useQuery<Recipient>({ queryKey: [KEY, "me"], queryFn: () => api("/api/notifications/me") });
export const useInbox = (enabled: boolean) => useQuery<{ items: Item[] }>({ queryKey: [KEY, "inbox"], queryFn: () => api("/api/notifications/inbox"), refetchInterval: 30_000, enabled });
export const useItems = (category: string, limit: number) =>
  useQuery<{ items: Item[]; more: boolean }>({ queryKey: [KEY, "items", category, limit], queryFn: () => api(`/api/notifications/items?limit=${limit}&category=${category}`), refetchInterval: 60_000 });

/** Refresh when something was sent, seen or ended. */
export function useNotificationsLiveSync() {
  const { subscribe } = useRealtime();
  const qc = useQueryClient();
  useEffect(() => subscribe((e) => {
    if (e.type === "notifications.updated" || e.type === "announcements.updated") qc.invalidateQueries({ queryKey: [KEY] });
  }), [subscribe, qc]);
}

const SETTINGS = ["module-settings", "notifications"];
export function useNotificationSettings(onMessage: (msg: string | null) => void) {
  const qc = useQueryClient();
  const q = useQuery<{ values: Settings }>({ queryKey: SETTINGS, queryFn: () => api("/api/modules/notifications/settings") });
  const m = useMutation({
    mutationFn: (patch: Partial<Settings>) => put<{ values: Settings }>("/api/modules/notifications/settings", patch),
    onMutate: (patch) => { qc.setQueryData<{ values: Settings }>(SETTINGS, (old) => old && { ...old, values: { ...old.values, ...patch } }); },
    onSuccess: (r) => { qc.setQueryData(SETTINGS, r); onMessage(null); },
    onError: (err) => { onMessage(saveError(err)); qc.invalidateQueries({ queryKey: SETTINGS }); },
    onSettled: () => qc.invalidateQueries({ queryKey: [KEY] }),
  });
  return { settings: q.data?.values, failed: q.isError, save: m.mutate };
}

/** Any request that changes something here. */
export function useAction<A, R>(fn: (arg: A) => Promise<R>, onMessage: (msg: string | null) => void, onDone?: (r: R) => void) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: (r) => { onMessage(null); onDone?.(r); },
    onError: (err) => onMessage(saveError(err)),
    onSettled: () => qc.invalidateQueries({ queryKey: [KEY] }),
  });
}
export const acknowledge = (id: string) => post<Item>(`/api/notifications/items/${id}/ack`);

export const PRIORITY: Record<Priority, string> = { info: "Info", warning: "Warning", urgent: "Urgent", critical: "Critical" };
export const LEVELS: [Level, string][] = [["info", "Everything"], ["warning", "Warnings and up"], ["urgent", "Urgent and critical"], ["critical", "Only critical"], ["off", "Off"]];

/** "mobile_app_djs_iphone" -> "Djs iphone", as a first name for a phone. */
export function phoneName(service: string): string {
  const t = service.replace(/^(notify\.)?mobile_app_/, "").replace(/_/g, " ").trim();
  return t.charAt(0).toUpperCase() + t.slice(1);
}

/** What happened to one delivery, without claiming more than is known. */
export function outcome(d: Delivery): { text: string; tone: "good" | "notice" | "error" | "muted" } {
  if (d.channel === "in_app") return { text: d.detail ?? "Shown in RVCC.", tone: "muted" };
  if (d.channel === "speech") {
    if (d.speakers?.length) return { text: d.speakers.join(", "), tone: "muted" };
    return { text: d.detail ?? d.status, tone: d.status === "failed" ? "error" : "muted" };
  }
  if (d.opened_at) return { text: "Opened on the phone", tone: "good" };
  if (d.status === "accepted") return { text: d.detail?.includes("no internet") ? "Accepted by Home Assistant, but the RV was offline" : "Accepted by Home Assistant, not confirmed by the phone", tone: d.detail?.includes("no internet") ? "notice" : "muted" };
  if (d.status === "failed") return { text: `Not sent: ${d.detail ?? "unknown error"}`, tone: "error" };
  if (d.status === "queued" || d.status === "sending") return { text: d.attempts ? d.detail ?? "Trying again" : "Being sent", tone: d.attempts ? "notice" : "muted" };
  return { text: `Not sent: ${d.detail ?? d.status}`, tone: "muted" };
}

/** The last thing that happened per phone, speaker and screen; repeats only add noise. */
export function latest(list: Delivery[]): Delivery[] {
  const by = new Map<string, Delivery>();
  for (const d of list) by.set(`${d.channel}:${d.recipient}:${d.device}`, d);
  return [...by.values()];
}
