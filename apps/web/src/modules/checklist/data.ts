import { useEffect } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../../core/api";
import { useRealtime } from "../../core/realtime";
import { useUsers } from "../../core/hooks";
import type { Cycle, CycleSummary, Template, TemplateSummary } from "./types";

const API = "/api/checklist";
export const checklistApi = API;

/** Refresh checklist data whenever any device changes it. */
export function useChecklistLiveSync() {
  const qc = useQueryClient();
  const { subscribe } = useRealtime();
  useEffect(
    () =>
      subscribe((event) => {
        if (event.type.startsWith("checklist.") || event.type === "travel.cycle.completed") {
          qc.invalidateQueries({ queryKey: ["checklist"] });
        }
      }),
    [qc, subscribe],
  );
}

export const useActiveCycle = () =>
  useQuery<Cycle | null>({ queryKey: ["checklist", "active"], queryFn: () => api(`${API}/cycles/active`) });

export const useTemplates = (includeArchived = false) =>
  useQuery<TemplateSummary[]>({
    queryKey: ["checklist", "templates", includeArchived],
    queryFn: () => api(`${API}/templates?include_archived=${includeArchived}`),
  });

export const useTemplate = (id: string) =>
  useQuery<Template>({ queryKey: ["checklist", "template", id], queryFn: () => api(`${API}/templates/${id}`) });

export const useHistory = () =>
  useQuery<CycleSummary[]>({ queryKey: ["checklist", "history"], queryFn: () => api(`${API}/cycles?limit=200`) });

export function useUserNames() {
  const users = useUsers();
  return (id: string | null | undefined) => (id ? users.data?.find((u) => u.id === id)?.display_name ?? "Former user" : "");
}

export function fmtTime(iso: string | null | undefined) {
  if (!iso) return "";
  const d = new Date(iso);
  const sameDay = d.toDateString() === new Date().toDateString();
  return sameDay ? d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : d.toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}

export function fmtDuration(from: string, to: string | null) {
  const ms = (to ? new Date(to) : new Date()).getTime() - new Date(from).getTime();
  const h = Math.floor(ms / 3_600_000);
  const m = Math.round((ms % 3_600_000) / 60_000);
  return h >= 24 ? `${Math.floor(h / 24)} d ${h % 24} h` : h > 0 ? `${h} h ${m} min` : `${m} min`;
}
