import { useState, type CSSProperties } from "react";
import { createPortal } from "react-dom";
import { Icon } from "../../core/Icon";
import { atRisk, AwningDetails, useAwningClock } from "./Views";
import { brief, drawn } from "./data";
import type { Awning, AwningsNow, Place } from "./types";

/** The fabric itself: from the wall outwards, as far as the awning is out. Fingers go through it to what is underneath. */
export function PlanFabric({ a, risk, now, place = a.place }: { a: Awning; risk: boolean; now: number; place?: Place }) {
  const { part, outline } = drawn(a, now), h = place.reach * part, up = place.side === "up";
  const cls = `awp awp-${a.status} ${up ? "awp-up" : ""} ${outline ? "awp-ghost" : ""} ${a.confidence === "visual" ? "awp-sure" : ""} ${risk ? "awp-risk" : ""} ${a.motor === "closing" ? "awp-in" : ""}`;
  return (
    <div className={cls} aria-hidden="true" style={{ left: `${place.x}%`, width: `${place.width}%`, top: `${up ? place.y - h : place.y}%`, height: `${h}%` } as CSSProperties}><i /><b /></div>
  );
}

/** Both awnings on the large floor plan, under every other marker. Tap the label for details. */
export function AwningLayer({ data }: { data: AwningsNow }) {
  const now = useAwningClock(data.awnings.some((a) => a.status === "moving"));
  const [open, setOpen] = useState<string | null>(null);
  const it = data.awnings.find((a) => a.key === open);
  return (
    <>
      {data.awnings.map((a) => {
        const risk = atRisk(a, data.weather), { part } = drawn(a, now), sign = a.place.side === "up" ? -1 : 1, middle = a.place.x + a.place.width / 2;
        return (
          <div key={a.key} className="awp-one">
            <PlanFabric a={a} risk={risk} now={now} />
            <button type="button" className={`awp-chip awp-c-${a.status} ${risk ? "awp-risk" : ""}`} style={{ left: `${middle}%`, top: `${a.place.y + sign * a.place.reach * part * 0.55}%` }}
              aria-label={`${a.name}: ${brief(a, now)}${risk ? ", weather warning" : ""}. Open details.`} onClick={() => setOpen(a.key)}>
              {risk && <Icon name="wind" size={14} />}{brief(a, now)}
            </button>
          </div>
        );
      })}
      {it && createPortal(<AwningDetails a={it} w={data.weather} tz={data.timezone} dialog onClose={() => setOpen(null)} />, document.body)}
    </>
  );
}
