import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, post } from "../../core/api";

export type EmailStatus = "queued" | "sent" | "failed";
export type EmailKind = "weekly" | "stay" | "test";
export interface EmailItem {
  id: string; kind: EmailKind; subject: string; recipients: string[]; status: EmailStatus; attempts: number;
  last_error: string | null; created_at: string; next_attempt_at: string; sent_at: string | null; scheduled: boolean;
}
export interface ReportsStatus {
  missing: string[]; from: string; recipients: string[];
  weekly: { enabled: boolean; next_at: string; timezone: string };
  stay: { enabled: boolean; available: boolean; next: { name: string; at: string } | null };
}
export interface StayOption { id: string; name: string; arrival_date: string; departure_date: string; phase: string }

export const useReportsStatus = () =>
  useQuery<ReportsStatus>({ queryKey: ["email-reports", "status"], queryFn: () => api("/api/email-reports/status") });
export const useEmails = () =>
  useQuery<{ items: EmailItem[] }>({ queryKey: ["email-reports", "messages"], queryFn: () => api("/api/email-reports/messages"), refetchInterval: 60_000 });
/** Current and past stays, newest first (a stay that hasn't started has nothing to report). */
export const useStayOptions = (enabled: boolean) =>
  useQuery<StayOption[]>({
    queryKey: ["reservations", "email-reports"], enabled,
    queryFn: async () => (await api<StayOption[]>("/api/reservations?include_past=true")).filter((s) => s.phase !== "upcoming").reverse(),
  });

/** What is open in the viewer: a report as it would be sent now, or an email from the list. */
export type Shown = { kind: "weekly" } | { kind: "stay"; stayId: string } | { kind: "message"; id: string };
const shownPath = (s: Shown) =>
  s.kind === "message" ? `/api/email-reports/messages/${s.id}`
    : s.kind === "stay" ? `/api/email-reports/preview?kind=stay&stay_id=${s.stayId}` : "/api/email-reports/preview?kind=weekly";
export const useShown = (s: Shown | null) =>
  useQuery<{ subject: string; html: string }>({ queryKey: ["email-reports", "shown", s], queryFn: () => api(shownPath(s!)), enabled: s !== null });

export function resultText(m: Pick<EmailItem, "status" | "last_error" | "recipients">): string {
  if (m.status === "sent") return `Sent to ${m.recipients.join(", ")}. If it doesn't arrive, look in the spam folder.`;
  if (m.status === "failed") return `Not sent: ${m.last_error ?? "unknown error"}`;
  return `Not sent yet, it will be tried again: ${m.last_error ?? "waiting"}`;
}

/** Send something new, or send a waiting or failed email again ({ retry: id }). */
export function useSendEmail(onDone: (msg: string) => void) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (b: { kind: EmailKind; stay_id?: string } | { retry: string }) =>
      "retry" in b ? post<EmailItem>(`/api/email-reports/messages/${b.retry}/retry`) : post<EmailItem>("/api/email-reports/send", b),
    onSuccess: (m) => onDone(resultText(m)),
    onError: (err) => onDone(errorMessage(err)),
    onSettled: () => { qc.invalidateQueries({ queryKey: ["email-reports"] }); qc.invalidateQueries({ queryKey: ["modules"] }); },
  });
}

/** Addresses typed one per line, or separated by commas, semicolons or spaces. */
export const parseRecipients = (text: string): string[] => [...new Set(text.split(/[\s,;]+/).filter(Boolean))];
