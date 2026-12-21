import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, errorMessage, patch, post, put } from "../../core/api";

// ---- types -------------------------------------------------------------------------------------
export type Provider = "starlink" | "cellular";
export const PROVIDERS: Provider[] = ["starlink", "cellular"];

export interface HealthItem { state: "ok" | "stale" | "error" | "unknown"; at: string | null; age_s?: number | null; source?: string; error?: string | null }
export interface Health {
  wan_collection: HealthItem;
  device_collection: HealthItem;
  archive: HealthItem & { read_mode?: string; path?: string; health?: Record<string, number>;
    reason?: "ok" | "missing" | "permission" | "sqlite" | "stale" | "unknown"; kind?: string | null; warnings?: string[] };
  sync: HealthItem & { behind?: Record<string, number> | null; lag_s?: { wan: number | null; devices: number | null } };
  latest_wan?: HealthItem;
  last_import: HealthItem;
  latest_interval: HealthItem;
  stale: boolean;
}

export interface ProviderOverview {
  name: string;
  interface: string;
  state: string | null;
  seen: boolean;
  down_mbps: number | null;
  up_mbps: number | null;
  today_down: number;
  today_up: number;
  today_total: number;
  cycle: { cycle_start: string; cycle_end: string; used_gb: number; pct: number | null; allowance_gb: number | null; unlimited: boolean; days_remaining: number; remaining_gb: number | null };
  link: { name: string; state: string; in_use: boolean; latency_ms: number | null; signal_dbm: number | null; carrier?: string | null } | null;
}

export interface Overview {
  tz: string;
  today: string;
  active_wan: string | null;
  failover_active: boolean | null;
  providers: Record<Provider, ProviderOverview>;
  speed: { down_mbps: number | null; up_mbps: number | null };
  today_total: number;
  cycle_total_gb: number;
  info: { interface: string; name: string; today_down: number; today_up: number }[];
  router_uptime_s: number | null;
  health: Health;
  health_summary: { state: "ok" | "warning" | "error" | "unknown"; problems: { key: string; name: string; state: string; detail: string | null }[] };
  has_data: boolean;
  live: { series: Record<Provider, [number, number, number][]>; from: string; to: string };
  top_devices: { id: number | null; name: string; icon: string | null; category: string | null; status: Presence; total_bytes: number }[];
  connected: { count: number | null; source: "router" | "traffic"; recent: number };
  current_stay: (StayUsage & { id: string; name: string }) | null;
  connection: { active: string | null; since: string | null; observed_since: string | null; uptime_s: number | null };
  recent_changes: ConnectionChange[];
}

export type Presence = "online" | "recent" | "offline" | "unknown";
export const PRESENCE_LABEL: Record<Presence, string> = { online: "Online", recent: "Recently active", offline: "Offline", unknown: "Unknown" };

export interface ConnectionChange {
  id: number;
  at: string;
  from: string | null;
  from_provider: string | null;
  to: string | null;
  to_provider: string | null;
  kind: "automatic" | "manual" | "start" | "unknown";
  reason: string;
  carrier: string | null;
  until: string | null;
  duration_s: number;
  ongoing: boolean;
  stay: { id: string; name: string } | null;
}

export interface Period { key: string; label: string; start: string; end: string; days: number; start_at?: string | null; end_at?: string | null }
export interface Bytes3 { down: number; up: number; total: number }
export interface History {
  period: Period;
  tz: string;
  days: ({ date: string; start: string; end: string; combined: number; coverage_pct: number; missing: boolean } & Record<Provider, Bytes3>)[];
  resolution: string;
  totals: Record<Provider, Bytes3>;
  combined: Bytes3;
  info: { name: string; down: number; up: number }[];
  throughput: { resolution: string; series: Record<Provider, [number, number, number, number][]> };
  coverage_pct: number;
  monitoring_start: string | null;
  partial: boolean;
  names: Record<Provider, string>;
}

export interface DeviceRow {
  key: string;
  id: number | null;
  name: string;
  custom_name: string | null;
  hostname: string | null;
  router_name: string | null;
  icon: string | null;
  category: string | null;
  owner_id: string | null;
  owner: string | null;
  group: string | null;
  hidden: boolean;
  mac: string | null;
  macs: string[];
  ip: string | null;
  status: Presence;
  status_label: string;
  status_reason: string;
  last_seen: string | null;
  last_activity_at: string | null;
  last_identity_at: string | null;
  router_seen_at: string | null;
  router_online: boolean | null;
  vendor: string | null;
  randomized_mac: boolean;
  notes: string;
  download_bytes: number;
  upload_bytes: number;
  total_bytes: number;
  pct: number;
  unattributed: boolean;
}

export interface DeviceList {
  period: Period;
  devices: DeviceRow[];
  tracked_bytes: number;
  hidden_count: number;
  categories: string[];
  groups: string[];
  people: { id: string; name: string }[];
  estimate_note: string;
  status_counts: Record<Presence, number>;
  presence: { router_at: string | null; router_fresh: boolean; devices_ok: boolean };
}

export interface DeviceDetail {
  period: Period;
  device: {
    id: number; name: string; custom_name: string | null; hostname: string | null; router_name: string | null; icon: string | null;
    category: string | null; owner_id: string | null; owner: string | null; group: string | null; hidden: boolean; mac: string | null;
    ip: string | null; notes: string; first_seen: string; last_seen: string; status: Presence; status_label: string;
    status_reason: string; last_activity_at: string | null; last_identity_at: string | null; router_seen_at: string | null;
    vendor: string | null; randomized_mac: boolean;
  };
  days: { date: string; download_bytes: number; upload_bytes: number; total_bytes: number }[];
  total_bytes: number;
  download_bytes: number;
  upload_bytes: number;
  daily_avg_bytes: number;
  active_day_avg_bytes: number;
  ip_history: { ip: string; mac: string; first_seen: string; last_seen: string; source: string }[];
  merged: { id: number; mac: string | null; name: string }[];
}

export interface Plan {
  provider: Provider;
  display_name: string;
  cycle_day: number;
  allowance_gb: number | null;
  unlimited: boolean;
  warn_pcts: number[];
  monthly_cost: number | null;
  overage_cost_per_gb: number | null;
  overage_note: string;
  daily_alert_gb: number | null;
  interface: string;
  down_bytes: number;
  up_bytes: number;
  cycle_start: string;
  cycle_end: string;
  days_in_cycle: number;
  days_remaining: number;
  used_gb: number;
  measured_gb: number;
  offset_gb: number;
  initial_used_gb: number | null;
  initial_used_cycle: string | null;
  billing_tz: string;
  billing_tz_effective: string;
  daily_avg_gb: number | null;
  rolling7_avg_gb: number | null;
  projected_gb: number | null;
  insufficient_history: boolean;
  monitored_hours: number;
  coverage_pct: number;
  monitoring_start: string;
  partial: boolean;
  cost_per_gb: number | null;
  projected_cost_per_gb: number | null;
  peak_day: { date: string; gb: number } | null;
  active_pct: number | null;
  active_hours: number | null;
  remaining_gb: number | null;
  pct: number | null;
  recommended_daily_gb: number | null;
  projected_overage_gb: number | null;
  projected_overage_cost: number | null;
}

export interface StayUsage {
  started: boolean;
  from?: string;
  to?: string;
  starlink?: Bytes3;
  cellular?: Bytes3;
  combined?: number;
  daily_avg?: number;
  days?: number;
  top_devices?: { id: number | null; name: string; total_bytes: number }[];
}

// ---- queries -----------------------------------------------------------------------------------
export interface PeriodSel { period: string; start?: string; end?: string }
export const periodQuery = (p: PeriodSel) =>
  `period=${encodeURIComponent(p.period)}${p.period === "custom" && p.start && p.end ? `&start=${p.start}&end=${p.end}` : ""}`;

const T = "/api/network/tracking";
export const useOverview = () => useQuery<Overview>({ queryKey: ["net-usage", "overview"], queryFn: () => api(`${T}/overview`), refetchInterval: 30_000 });
export const useHistory = (p: PeriodSel) =>
  useQuery<History>({ queryKey: ["net-usage", "history", p], queryFn: () => api(`${T}/history?${periodQuery(p)}`), refetchInterval: 60_000,
    enabled: p.period !== "custom" || !!(p.start && p.end) });
export const useDevices = (p: PeriodSel, includeHidden: boolean) =>
  useQuery<DeviceList>({ queryKey: ["net-usage", "devices", p, includeHidden],
    queryFn: () => api(`${T}/devices?${periodQuery(p)}&include_hidden=${includeHidden}`), refetchInterval: 60_000,
    enabled: p.period !== "custom" || !!(p.start && p.end) });
export const useDevice = (id: number | null, p: PeriodSel) =>
  useQuery<DeviceDetail>({ queryKey: ["net-usage", "device", id, p], queryFn: () => api(`${T}/devices/${id}?${periodQuery(p)}`), enabled: id !== null });
export const usePlans = () => useQuery<{ plans: Plan[]; tz: string }>({ queryKey: ["net-usage", "plans"], queryFn: () => api(`${T}/plans`), refetchInterval: 60_000 });
export const useStayUsage = (enabled: boolean) =>
  useQuery<{ stays: Record<string, StayUsage> }>({ queryKey: ["net-usage", "stays"], queryFn: () => api(`${T}/stays`), refetchInterval: 120_000, enabled, retry: false });
export const useConnections = (p: PeriodSel) =>
  useQuery<{ period: Period; changes: ConnectionChange[]; active_share: Record<string, { seconds: number; pct: number }>;
    counts: Record<string, number> }>({ queryKey: ["net-usage", "connections", p], queryFn: () => api(`${T}/connections?${periodQuery(p)}`),
    refetchInterval: 60_000, enabled: p.period !== "custom" || !!(p.start && p.end) });
export const useDiagnostics = (enabled: boolean) =>
  useQuery<Record<string, unknown>>({ queryKey: ["net-usage", "diagnostics"], queryFn: () => api(`${T}/diagnostics`), refetchInterval: 15_000, enabled });

export function useUsageMutation<A>(fn: (a: A) => Promise<unknown>, onDone?: (msg: string, ok: boolean) => void) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: (r) => {
      qc.invalidateQueries({ queryKey: ["net-usage"] });
      const detail = (r as { detail?: string; ok?: boolean } | undefined);
      onDone?.(detail?.detail ?? "Saved.", detail?.ok !== false);
    },
    onError: (err) => onDone?.(errorMessage(err), false),
  });
}

export const editDevice = (id: number, body: Record<string, unknown>) => patch(`${T}/devices/${id}`, body);
export const mergeDevice = (id: number, into: number) => post(`${T}/devices/${id}/merge`, { into });
export const unmergeDevice = (id: number) => post(`${T}/devices/${id}/unmerge`);
export const savePlan = (provider: Provider, body: Record<string, unknown>) => put(`${T}/plans/${provider}`, body);
export const refreshArchive = () => post<{ ok: boolean; detail: string }>(`${T}/refresh`);
export const exportUrl = (what: "history" | "devices", p: PeriodSel) => `${T}/export/${what}.csv?${periodQuery(p)}`;
export const deviceExportUrl = (id: number, p: PeriodSel) => `${T}/export/devices/${id}.csv?${periodQuery(p)}`;

// ---- formatting --------------------------------------------------------------------------------
/** Decimal units: 1 GB = 10⁹ bytes, 1 TB = 10¹² bytes. */
export function bytes(v: number | null | undefined): string {
  if (v === null || v === undefined) return "—";
  if (v >= 1e12) return `${(v / 1e12).toFixed(v >= 1e13 ? 1 : 2)} TB`;
  if (v >= 1e9) return `${(v / 1e9).toFixed(v >= 1e11 ? 0 : v >= 1e10 ? 1 : 2)} GB`;
  if (v >= 1e6) return `${Math.round(v / 1e6)} MB`;
  if (v >= 1e3) return `${Math.round(v / 1e3)} kB`;
  return `${v} B`;
}

export const gbText = (g: number | null | undefined) => (g === null || g === undefined ? "—" : bytes(g * 1e9));

export function mbps(v: number | null | undefined): string {
  if (v === null || v === undefined) return "—";
  return `${v >= 100 ? Math.round(v) : v >= 10 ? v.toFixed(1) : v.toFixed(2)} Mbps`;
}

export function ago(iso: string | null | undefined): string {
  if (!iso) return "never";
  const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
  if (s < 90) return `${Math.round(s)} s ago`;
  if (s < 5400) return `${Math.round(s / 60)} min ago`;
  if (s < 172800) return `${Math.round(s / 3600)} h ago`;
  return `${Math.round(s / 86400)} days ago`;
}

export function duration(s: number | null | undefined): string {
  if (s === null || s === undefined) return "—";
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
  return d ? `${d} d ${h} h` : h ? `${h} h ${m} min` : `${m} min`;
}

export const PERIODS: [string, string][] = [
  ["1h", "1 hour"], ["6h", "6 hours"], ["24h", "24 hours"], ["today", "Today"], ["yesterday", "Yesterday"], ["7d", "7 days"],
  ["30d", "30 days"], ["month", "This month"], ["prev_month", "Last month"], ["cycle", "Billing cycle"], ["stay", "This stay"],
  ["prev_stay", "Last stay"], ["custom", "Custom"],
];

export const KIND_LABEL: Record<string, string> = { automatic: "Automatic", manual: "Manual", start: "Started watching", unknown: "Unknown" };

export const DEVICE_ICONS: [string, string][] = [
  ["phone", "📱"], ["tablet", "📲"], ["laptop", "💻"], ["desktop", "🖥️"], ["tv", "📺"], ["game", "🎮"], ["speaker", "🔊"],
  ["camera", "📷"], ["home", "🏠"], ["router", "📡"], ["server", "🗄️"], ["watch", "⌚"], ["car", "🚐"], ["other", "🔌"],
];
const CATEGORY_ICON: Record<string, string> = {
  Phones: "phone", Tablets: "tablet", Computers: "laptop", "TVs / Streaming": "tv", Gaming: "game", "Smart Home": "home",
  Cameras: "camera", "Network Infrastructure": "router", Servers: "server", Other: "other",
};
export function deviceEmoji(icon: string | null, category: string | null): string {
  const key = icon ?? (category ? CATEGORY_ICON[category] : null) ?? "other";
  return DEVICE_ICONS.find(([k]) => k === key)?.[1] ?? "🔌";
}

export const ARCHIVE_REASON: Record<string, string> = {
  ok: "Readable, collector writing",
  missing: "Database missing",
  permission: "Permission denied",
  sqlite: "SQLite connection failed",
  stale: "Readable, but the collector's data is stale",
  unknown: "Not checked yet",
};

/** "3 min" style duration for a lag in seconds (0 = caught up). */
export function lagText(s: number | null | undefined): string {
  if (s == null) return "—";
  if (s < 60) return s === 0 ? "caught up" : `${s} s`;
  if (s < 3600) return `${Math.round(s / 60)} min`;
  if (s < 172800) return `${(s / 3600).toFixed(1)} h`;
  return `${Math.round(s / 86400)} days`;
}
