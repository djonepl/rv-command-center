import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { post } from "../../core/api";
import { useMe, useModules } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { useAlerts } from "./data";

/**
 * Small indicator at the top of every screen while there are alerts nobody has seen yet.
 * Tapping it opens the Alerts page and marks them all as seen, and it fades away. A new or
 * worse alert brings it back.
 */
export function AlertBell({ kiosk = false }: { kiosk?: boolean }) {
  const on = useModules().data?.find((m) => m.id === "alerts")?.enabled ?? false;
  const q = useAlerts(on);
  const me = useMe().data;
  const qc = useQueryClient();
  const navigate = useNavigate();
  const unseen = (q.data ?? []).filter((a) => !a.acknowledged_at && !a.cleared_at);
  const count = unseen.length;
  const worst = unseen.some((a) => a.severity === "critical") ? "critical" : unseen.some((a) => a.severity === "warning") ? "warning" : "info";
  // Keep it on screen for the fade after the count drops to zero.
  const [shown, setShown] = useState(count > 0);
  const last = useRef({ count, worst });
  if (count > 0) last.current = { count, worst };
  useEffect(() => {
    if (count > 0) { setShown(true); return; }
    const t = setTimeout(() => setShown(false), 900);
    return () => clearTimeout(t);
  }, [count]);
  if (!on || !shown) return null;

  const open = async () => {
    navigate("/control-center/alerts");
    if (me && atLeast(me.role, "member")) {
      await post("/api/alerts/ack-all").catch(() => undefined);
      qc.invalidateQueries({ queryKey: ["cc", "alerts"] });
    }
  };
  const c = last.current;
  return (
    <button className={`alert-bell sev-${c.worst} ${count === 0 ? "fading" : ""} ${kiosk ? "kiosk-menu" : ""}`} onClick={open}
      aria-label={`${c.count} new alert${c.count === 1 ? "" : "s"}. Open alerts`}>
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
        <path d="M6 16V11a6 6 0 0 1 12 0v5l1.5 2h-15zM10 20.5a2.2 2.2 0 0 0 4 0" />
      </svg>
      <span>{c.count} new</span>
    </button>
  );
}
