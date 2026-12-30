import { useEffect } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, post, put } from "../../core/api";
import { useRealtime } from "../../core/realtime";
import { saveError } from "../atlas/data";

export type State = "home" | "away" | "unknown" | "unset";
export type Mode = "enabled" | "optional" | "off";
export interface Person {
  id: string; name: string; mode: Mode; private: boolean; hidden: boolean; mine?: boolean; state?: Exclude<State, "unset"> | null;
  arrived_at?: string | null; departed_at?: string | null; last_seen_at?: string | null; source?: string | null;
}
export interface Pet {
  on: boolean; since: string | null; by: string | null; checked_at: string | null; problems: { kind: string; severity: string; text: string }[];
  rooms: { name: string; temperature: string }[]; limits: [string, string]; shore: boolean | null; battery_v: number | null; ac: string | null; gaps: string[];
}
export interface Presence {
  at: string; state: State; label: string; since: string | null; evaluated_at: string | null; left_at: string | null;
  override: { state: "home" | "away"; until: string | null; by: string; at: string } | null; override_hours: number;
  people: Person[]; announcements: "both" | "phones"; routing: boolean; can_change: boolean; pet: Pet;
  health: { ok: boolean; text: string; sources: { id: string; name: string; working: boolean; at: string | null }[] };
}
export interface Look { findings: { kind: string; text: string }[]; checked: string[]; unchecked: string[] }
export interface HistoryItem { id: number; at: string; kind: string; text: string; detail: { unchecked?: string[]; severity?: string } }
export interface Phone { id: string | null; name: string; macs: string[]; tracker: string | null; counts: boolean; state?: State; last_seen_at?: string | null; source?: string | null; new_mac?: string | null; problem?: string | null }
export interface SetupPerson { id: string | null; name: string; user_id: string | null; mode: Mode; private: boolean; devices: Phone[] }
export interface Candidates {
  devices: { mac: string; name: string | null; private: boolean; connected: boolean; last_seen: string | null; likely: boolean }[];
  trackers: { entity_id: string; name: string; state: string | null; gps: boolean }[];
}
export interface Setup { people: SetupPerson[]; candidates: Candidates }
export interface Settings {
  grace_minutes: number; router_grace_minutes: number; arrival_seconds: number; evaluate_seconds: number; override_hours: number; history_days: number;
  routing: boolean; away_info: boolean; departure_check: boolean; departure_summary: boolean; address_name: string; inside_low_f: number; inside_high_f: number;
  welcome: boolean; welcome_quiet: boolean; welcome_min_minutes: number; welcome_wait_seconds: number;
  pet_names: string; pet_high_f: number; pet_danger_high_f: number; pet_low_f: number; pet_danger_low_f: number; pet_sensors: string[]; pet_ac_entity: string;
  pet_battery_v: number; pet_blind_minutes: number; pet_stale_minutes: number; pet_repeat_minutes: number; pet_critical_repeat_minutes: number; pet_escalate_minutes: number;
}

const KEY = "presence";
export const usePresence = (enabled = true) => useQuery<Presence>({ queryKey: [KEY, "now"], queryFn: () => api("/api/presence"), refetchInterval: 30_000, enabled });
export const useSetup = () => useQuery<Setup>({ queryKey: [KEY, "people"], queryFn: () => api("/api/presence/people"), refetchInterval: 30_000 });
export const useHistory = (limit: number) => useQuery<{ items: HistoryItem[]; more: boolean }>({ queryKey: [KEY, "history", limit], queryFn: () => api(`/api/presence/history?limit=${limit}`), refetchInterval: 60_000 });

export function usePresenceLiveSync() {
  const { subscribe } = useRealtime();
  const qc = useQueryClient();
  useEffect(() => subscribe((e) => { if (e.type === "presence.updated") qc.invalidateQueries({ queryKey: [KEY] }); }), [subscribe, qc]);
}

/** A change whose answer is the new state, or something else that onDone deals with. */
export function useChange<A, R>(fn: (arg: A) => Promise<R>, onMessage: (msg: string | null) => void, onDone?: (r: R) => void) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: (r) => { onMessage(null); onDone?.(r); },
    onError: (err) => onMessage(saveError(err)),
    onSettled: () => qc.invalidateQueries({ queryKey: [KEY] }),
  });
}
export const setPetMode = (on: boolean) => post<Presence>("/api/presence/pet", { on });

const SETTINGS = ["module-settings", "presence"];
export function usePresenceSettings(onMessage: (msg: string | null) => void) {
  const qc = useQueryClient();
  const q = useQuery<{ values: Settings }>({ queryKey: SETTINGS, queryFn: () => api("/api/modules/presence/settings") });
  const m = useMutation({
    mutationFn: (patch: Partial<Settings>) => put<{ values: Settings }>("/api/modules/presence/settings", patch),
    onMutate: (patch) => { qc.setQueryData<{ values: Settings }>(SETTINGS, (old) => old && { ...old, values: { ...old.values, ...patch } }); },
    onSuccess: (r) => { qc.setQueryData(SETTINGS, r); onMessage(null); },
    onError: (err) => { onMessage(saveError(err)); qc.invalidateQueries({ queryKey: SETTINGS }); },
    onSettled: () => qc.invalidateQueries({ queryKey: [KEY] }),
  });
  return { settings: q.data?.values, failed: q.isError, save: m.mutate };
}

/** "12 seconds ago": for something that is looked at all the time. */
export function secondsAgo(iso: string | null, now = Date.now()): string {
  if (!iso) return "never";
  const s = Math.max(0, Math.round((now - new Date(iso).getTime()) / 1000));
  if (s < 90) return s === 1 ? "1 second ago" : `${s} seconds ago`;
  const m = Math.round(s / 60);
  return m < 90 ? `${m} minutes ago` : `${Math.round(m / 60)} hours ago`;
}

/** "3:42 PM", with the day when it was not today. */
export function clock(iso: string, now = new Date()): string {
  const d = new Date(iso);
  const time = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  return d.toDateString() === now.toDateString() ? time : `${d.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" })}, ${time}`;
}

export const HEADLINE: Record<State, string> = { home: "Someone is home", away: "Everyone is away", unknown: "Not sure who is home", unset: "Not set up yet" };
export const TONE: Record<State, string> = { home: "good", away: "muted", unknown: "notice", unset: "muted" };
export const personState = (p: Person) => (p.hidden ? "Private" : p.state === "home" ? "Home" : p.state === "away" ? "Away" : "Not sure");

/** One line about a person, without claiming more than was seen. */
export function personDetail(p: Person, now = new Date()): string {
  if (p.hidden) return "Keeps this private";
  if (p.state === "home") return p.arrived_at ? `Home since ${clock(p.arrived_at, now)}` : "";
  if (p.state === "away") return p.departed_at ? `Left ${clock(p.departed_at, now)}` : "";
  return p.last_seen_at ? `Last seen ${clock(p.last_seen_at, now)}` : "Phone not seen yet";
}

export function announcementsLine(d: Pick<Presence, "announcements" | "routing" | "state">): { where: string; note: string } {
  if (!d.routing) return { where: "Speakers + iPhone", note: "Presence does not change where Atlas speaks." };
  return d.announcements === "both" ? { where: "Sonos + iPhone", note: "" } : { where: "iPhone only", note: "Critical speaker alerts remain enabled." };
}
