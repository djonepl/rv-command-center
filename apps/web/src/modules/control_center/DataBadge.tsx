import { ago } from "./format";
import type { DataStatus } from "./types";

const LABEL: Record<DataStatus, string> = {
  live: "Live", demo: "Demo", stale: "Stale", offline: "Offline", unconfigured: "Not set up",
};

/** Every value on screen says where it came from and how fresh it is. */
export function DataBadge({ status, observedAt }: { status: DataStatus; observedAt?: string | null }) {
  const label = status === "stale" ? `Stale · ${ago(observedAt)}` : LABEL[status];
  return (
    <span className={`badge ds ds-${status}`} title={observedAt ? `Updated ${new Date(observedAt).toLocaleString()}` : undefined}>
      {label}
    </span>
  );
}

/** The worst state among several readings, so a card summarises honestly. */
export function worstStatus(states: DataStatus[]): DataStatus {
  const order: DataStatus[] = ["offline", "stale", "unconfigured", "demo", "live"];
  if (states.length === 0) return "unconfigured";
  return order.find((s) => states.includes(s)) ?? "unconfigured";
}
