import { useQuery } from "@tanstack/react-query";
import { api, ApiError, OfflineError, post } from "../../../core/api";
import type { Sensitivity } from "./silence";

export interface Speaker { key: string; name: string }
export type ChatConfig = { allowed: false } | {
  allowed: true; button: boolean; on_wall: boolean; listening: boolean; listening_problem: string | null; voice: boolean; playback: string;
  silence: Sensitivity; max_seconds: number; keeps_days: number; speakers: Speaker[];
};
export type ChatReady = Extract<ChatConfig, { allowed: true }>;
export interface Turn { id: string; at: string; question: string; answer: string; facts: { label: string; value: string }[]; source: "voice" | "typed" }
export interface Transcript { text: string; language: "en" | "pl" | null; duration_seconds: number; processing_seconds: number }
export interface ChatStatus {
  stt: {
    ready: boolean; problem: string | null; status?: string | null; version?: string | null; model?: string | null; languages?: string[];
    last_duration_seconds?: number | null; last_processing_seconds?: number | null; average_processing_seconds?: number | null;
    requests?: number | null; memory_mb?: number | null;
  };
  voice: { available: boolean; problem: string | null };
  providers: { id: string; label: string; usable: boolean; detail: string }[];
  speakers: Speaker[];
}

export const useChatConfig = (enabled = true) =>
  useQuery<ChatConfig>({ queryKey: ["atlas", "chat", "config"], queryFn: () => api("/api/atlas/chat/config"), enabled, refetchInterval: 60_000 });
export const useChatStatus = () =>
  useQuery<ChatStatus>({ queryKey: ["atlas", "chat", "status"], queryFn: () => api("/api/atlas/chat/status"), refetchInterval: 15_000 });

export const ask = (text: string, conversation: string | null, source: Turn["source"], signal: AbortSignal) =>
  api<{ conversation: string; turn: Turn }>("/api/atlas/chat/ask", { method: "POST", json: { text, conversation, source }, signal });
export const say = (id: string, destination: string) => post<{ destination: string }>(`/api/atlas/chat/turns/${id}/say`, { destination });
export const history = () => api<{ items: Turn[] }>("/api/atlas/chat/history");
export const forget = () => api<void>("/api/atlas/chat/history", { method: "DELETE" });

export const transcribe = (blob: Blob, signal?: AbortSignal, language?: string) =>
  api<Transcript>(`/api/atlas/chat/transcribe${language ? `?language=${language}` : ""}`, {
    method: "POST", body: blob, signal, headers: { "Content-Type": blob.type || "audio/mp4" },
  });

/** Sound from our own server, over the same connection as the page. */
export async function sound(path: string, signal?: AbortSignal): Promise<Blob> {
  let r: Response;
  try {
    r = await fetch(path, { credentials: "same-origin", signal });
  } catch (err) {
    if (signal?.aborted) throw err;
    throw new OfflineError();
  }
  if (!r.ok) {
    const detail = (await r.json().catch(() => ({}))).detail ?? {};
    throw new ApiError(r.status, String(detail.code ?? r.status), detail);
  }
  return r.blob();
}
export const answerSound = (id: string, signal?: AbortSignal) => sound(`/api/atlas/chat/turns/${id}/audio`, signal);

// ---- choices of this device
const PLAYBACK = "rvcc:atlas-playback", BUTTON = "rvcc:atlas-button", CHANGED = "rvcc:atlas-button-changed";

/** Where answers are heard: this device's own choice while it is still possible, else the default, else this device. */
export function playbackFor(c: ChatReady, own: string | null = localStorage.getItem(PLAYBACK)): string {
  const possible = (p: string | null) => p === "text" || (p === "device" && c.voice) || c.speakers.some((s) => p === `speaker:${s.key}`);
  return [own, c.playback, "device"].find(possible) ?? "text";
}
export const setPlayback = (p: string) => localStorage.setItem(PLAYBACK, p);
export const buttonHidden = () => localStorage.getItem(BUTTON) === "0";
export function setButtonHidden(hidden: boolean) {
  if (hidden) localStorage.setItem(BUTTON, "0"); else localStorage.removeItem(BUTTON);
  window.dispatchEvent(new Event(CHANGED));
}
export function onButtonChange(fn: () => void) {
  window.addEventListener(CHANGED, fn);
  return () => window.removeEventListener(CHANGED, fn);
}
