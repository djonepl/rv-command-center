export interface UsageConnection {
  key: string;
  name: string;
  /** clients = device byte totals while this link was in use; estimate = device rates × time; sim (0.26.0 only); demo. */
  source: "clients" | "estimate" | "sim" | "demo";
  today_gb: number;
  week_gb: number;
  cycle_gb: number;
  range_gb: number;
  cycle_down_gb: number | null;
  cycle_up_gb: number | null;
  limit_gb: number | null;
  limit_pct: number | null;
}

export interface UsageDay { date: string; total_gb: number; by: Record<string, number> }

export interface NetworkUsage {
  connections: UsageConnection[];
  total: { today_gb: number; week_gb: number; cycle_gb: number; range_gb: number };
  daily: UsageDay[];
  days: number;
  cycle_start: string;
  cycle_day: number;
  today: string;
  tracking_since: string | null;
}
