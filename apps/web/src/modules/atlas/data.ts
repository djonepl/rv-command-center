import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError, errorMessage, put } from "../../core/api";
import type {
  ActivityItem, AtlasContext, AtlasOverview, AtlasSettings, EventInfo, EventList, FamilyMessages, Intelligence, Member, Template,
} from "./types";

export const useAtlasOverview = () =>
  useQuery<AtlasOverview>({ queryKey: ["atlas", "status"], queryFn: () => api("/api/atlas/status"), refetchInterval: 60_000 });
export const useAtlasContext = () =>
  useQuery<AtlasContext>({ queryKey: ["atlas", "context"], queryFn: () => api("/api/atlas/context"), refetchInterval: 60_000 });
export const useEvents = () => useQuery<EventList>({ queryKey: ["atlas", "events"], queryFn: () => api("/api/atlas/events") });
export const useTemplates = (query: string) =>
  useQuery<{ items: Template[] }>({ queryKey: ["atlas", "templates", query], queryFn: () => api(`/api/atlas/templates?${query}`) });
export const useFamily = () => useQuery<{ items: Member[] }>({ queryKey: ["atlas", "family"], queryFn: () => api("/api/atlas/family") });
export const useFamilyMessages = (enabled: boolean) =>
  useQuery<FamilyMessages>({ queryKey: ["atlas", "family-messages"], queryFn: () => api("/api/atlas/family-messages"), enabled });
export const useActivity = () =>
  useQuery<{ items: ActivityItem[] }>({ queryKey: ["atlas", "activity"], queryFn: () => api("/api/atlas/activity?limit=100"), refetchInterval: 60_000 });
export const useIntelligence = () =>
  useQuery<Intelligence>({ queryKey: ["atlas", "intelligence"], queryFn: () => api("/api/atlas/intelligence"), refetchInterval: 60_000 });

/** The reason a save was refused, also when the server lists it per field. */
export function saveError(err: unknown): string {
  const errors = err instanceof ApiError ? err.detail.errors : null;
  if (Array.isArray(errors) && errors.length) {
    return errors.map((e: { msg?: string }) => String(e.msg ?? "").replace(/^Value error, /, "")).join(" ");
  }
  return errorMessage(err);
}

interface Payload { values: AtlasSettings }
const KEY = ["module-settings", "atlas"];

/** The settings, and `save` for a few of them. A change shows at once and is taken back when the server refuses it. */
export function useAtlasSettings(onMessage: (msg: string | null) => void) {
  const qc = useQueryClient();
  const q = useQuery<Payload>({ queryKey: KEY, queryFn: () => api("/api/modules/atlas/settings") });
  const m = useMutation({
    mutationFn: (patch: Partial<AtlasSettings>) => put<Payload>("/api/modules/atlas/settings", patch),
    onMutate: (patch) => {
      const { openai_api_key: _never, ...visible } = patch; // a typed key is not kept in the browser
      qc.setQueryData<Payload>(KEY, (old) => old && { ...old, values: { ...old.values, ...visible } });
    },
    onSuccess: (r) => { qc.setQueryData(KEY, r); onMessage(null); },
    onError: (err) => { onMessage(saveError(err)); qc.invalidateQueries({ queryKey: KEY }); },
    onSettled: () => qc.invalidateQueries({ queryKey: ["atlas"] }),
  });
  return { settings: q.data?.values, failed: q.isError, save: m.mutate, saving: m.isPending };
}

/** A request that changes Atlas's data: refreshes everything Atlas shows, and reports a failure. */
export function useAtlasAction<A, R>(fn: (arg: A) => Promise<R>, onMessage: (msg: string | null) => void, onDone?: (r: R, arg: A) => void) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: (r, arg) => { onMessage(null); onDone?.(r, arg); },
    onError: (err) => onMessage(saveError(err)),
    onSettled: () => qc.invalidateQueries({ queryKey: ["atlas"] }),
  });
}

export const SOURCE_LABEL: Record<Template["source"], string> = { builtin: "Built in", custom: "Your own", ai: "Generated" };

/** "$0.0005" for small amounts, "$5.00" otherwise. Never shows money that was spent as zero. */
export function usd(v: number): string {
  if (v > 0 && v < 0.0001) return "under $0.0001";
  return `$${v.toFixed(v > 0 && v < 0.1 ? 4 : 2)}`;
}

export function characterLabel(intensity: number): string {
  return intensity <= 15 ? "Plain" : intensity <= 40 ? "Light" : intensity <= 65 ? "Lively" : "Full Atlas";
}

/** The text with example values, as the server will show it. For typing; the server has the last word. */
export function fillExample(text: string, event: EventInfo | undefined): string {
  const values = Object.fromEntries((event?.placeholders ?? []).map((p) => [p.name, p.example]));
  const out = text.replace(/\{([a-z_]+)\}/g, (all, k: string) => values[k] ?? all).replace(/\s+/g, " ").trim();
  return out.replace(/(^|[.!?]\s+)([a-z])/g, (_, before: string, c: string) => before + c.toUpperCase());
}

/** Events by category, in the server's order, with only the ones that match. */
export function groupEvents(list: EventList, filter: string): [string, EventInfo[]][] {
  const f = filter.trim().toLowerCase();
  return Object.entries(list.categories)
    .map(([id, label]): [string, EventInfo[]] => [label, list.items.filter((e) => e.category === id
      && (!f || e.label.toLowerCase().includes(f) || label.toLowerCase().includes(f)))])
    .filter(([, items]) => items.length > 0);
}

/** What happened to a phrase on each speaker: "Kitchen (Atlas)", "Kitchen (Piper)", "Kitchen: skipped". */
export function heardOn(a: ActivityItem): string {
  return a.deliveries.map((d) => (d.status === "accepted" || d.status === "sending"
    ? `${d.destination} (${d.voice === "atlas" ? "Atlas" : "Piper"})` : `${d.destination}: ${d.status}`)).join(" · ");
}
