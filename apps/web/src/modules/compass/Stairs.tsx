import { useEffect, useState } from "react";
import { useQueryClient, useMutation } from "@tanstack/react-query";
import { errorMessage, post } from "../../core/api";
import { useNow } from "../tbb_power/cards";
import { Dimmer } from "./LightControl";
import { asLight, scheduleText, shownState, stepLight, useCommand } from "./data";
import type { DeviceNow } from "./types";

/** The stairs seen from the side, one lamp per step, each as bright as it is now. Top step first in `steps`. */
export function StairArt({ d, size = 96 }: { d: DeviceNow; size?: number }) {
  const steps = d.steps ?? [];
  const n = steps.length || 1;
  const w = 96, h = 64, run = (w - 8) / n, rise = (h - 10) / n;
  const limit = d.max_brightness_pct ?? 100;
  return (
    <svg className="stairs-art" width={size} height={(size * h) / w} viewBox={`0 0 ${w} ${h}`} role="img"
      aria-label={steps.map((s) => { const v = shownState(stepLight(d, s)); return `${s.name} step ${v.on === null ? "unknown" : v.on ? `on${v.brightness !== null ? ` ${v.brightness}%` : ""}` : "off"}`; }).join(", ")}>
      {steps.map((s, i) => {
        // The top step is the highest and lies furthest back, on the right.
        const { on, brightness } = shownState(stepLight(d, s));
        const x = 4 + run * (n - 1 - i), y = 8 + rise * i;
        const glow = on ? 0.35 + 0.65 * Math.min(1, (brightness ?? limit) / limit) : 0;
        return (
          <g key={s.key} className={`stairs-step ${on ? "on" : ""} ${s.available ? "" : "na"}`} data-step={s.key}>
            <rect className="stairs-body" x={x} y={y} width={run * (i + 1)} height={rise + 0.5} />
            {on && <rect className="stairs-glow" x={x} y={y + 3} width={run} height={rise - 3} style={{ opacity: glow * 0.55 }} />}
            <path className="stairs-edge" d={`M${x} ${y + rise}V${y}H${x + run}`} />
            <line className="stairs-lamp" x1={x + 3} x2={x + run - 3} y1={y + 3} y2={y + 3} style={on ? { opacity: glow } : undefined} />
          </g>
        );
      })}
    </svg>
  );
}

/** Automatic or overridden, the time left, and the button that hands the lights back. */
export function ScheduleRow({ d, onError }: { d: DeviceNow; onError: (m: string) => void }) {
  const qc = useQueryClient();
  const s = d.schedule!;
  const running = s.mode === "override" && !s.paused && !!s.ends_at;
  const now = useNow(running ? 1000 : 60_000);
  const resume = useMutation({
    mutationFn: () => post<DeviceNow>(`/api/compass/devices/${encodeURIComponent(d.key)}/resume`),
    onError: (e) => onError(errorMessage(e)),
    onSettled: () => qc.invalidateQueries({ queryKey: ["compass", "current"] }),
  });
  // The timer has just run out: ask Home Assistant's news right away instead of showing an old state.
  const over = running && Date.parse(s.ends_at!) <= now;
  useEffect(() => { if (over) qc.invalidateQueries({ queryKey: ["compass", "current"] }); }, [over, qc]);
  const t = scheduleText(s, now);
  return (
    <div className={`stairs-schedule ${s.mode}`}>
      <span className="stairs-mode" role="status"><i aria-hidden="true" />{t.title}</span>
      {t.left && <span className="stairs-left" aria-label={`Time left ${t.left}`}>{t.left}</span>}
      {s.mode === "override" && (
        <button type="button" disabled={resume.isPending || (!d.can_control && d.control_blocked?.code !== "unavailable")} onClick={() => resume.mutate()}>Resume Automatic Schedule</button>
      )}
      <span className="small muted stairs-note">{t.note}</span>
    </div>
  );
}

/** Everything about the stair lights below their name: picture, schedule, brightness of all, and each step. */
export function StairControls({ d, onError }: { d: DeviceNow; onError: (m: string) => void }) {
  return (
    <div className="stairs">
      <div className="stairs-top">
        <StairArt d={d} size={108} />
        {d.schedule && <ScheduleRow d={d} onError={onError} />}
      </div>
      <div className="stairs-all">
        <span className="small muted">All steps</span>
        <Dimmer d={d} onError={onError} />
      </div>
      <ul className="stairs-steps">
        {(d.steps ?? []).map((s) => <Step key={s.key} d={stepLight(d, s)} label={s.name} onError={onError} />)}
      </ul>
    </div>
  );
}

function Step({ d, label, onError }: { d: DeviceNow; label: string; onError: (m: string) => void }) {
  const cmd = useCommand(onError);
  const { on } = shownState(d);
  const [failed, setFailed] = useState<string | null>(null);
  useEffect(() => setFailed(d.pending && d.pending.status !== "sent" ? d.pending.error : null), [d.pending]);
  return (
    <li className={d.available ? "" : "ml-na"}>
      <span className="stairs-name">{label}</span>
      <label className="ml-switch" title={d.can_control ? undefined : d.control_blocked?.message}>
        <input type="checkbox" role="switch" checked={!!on} disabled={!d.can_control} aria-label={d.name}
          onChange={() => cmd.mutate({ ...asLight(d), action: on ? "off" : "on" })} />
      </label>
      {d.available ? <Dimmer d={d} presets={false} onError={onError} /> : <span className="small muted">{d.found ? "Unavailable" : "Not found in Home Assistant"}</span>}
      {failed && <span className="small notice stairs-note">{failed}</span>}
    </li>
  );
}
