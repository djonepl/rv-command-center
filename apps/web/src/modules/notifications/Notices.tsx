import { useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { Icon } from "../../core/Icon";
import { useMe, useModules } from "../../core/hooks";
import { atLeast } from "../../core/types";
import { acknowledge, useAction, useInbox, useNotificationsLiveSync, type Item } from "./data";

const BRIEF_MS = 15_000; // info and warnings leave by themselves

/** Atlas's current messages on top of every page and the wall display. Urgent ones stay until they are over or seen. */
export function Notices() {
  const on = useModules().data?.find((m) => m.id === "notifications")?.enabled ?? false;
  useNotificationsLiveSync();
  const items = useInbox(on).data?.items ?? [];
  const [hidden, setHidden] = useState<ReadonlySet<string>>(new Set());
  const here = useLocation().pathname;
  const hide = (k: string) => setHidden((old) => new Set(old).add(k));
  const shown = items.filter((i) => !hidden.has(stamp(i))).slice(0, 3);
  if (!on || here === "/notifications" || shown.length === 0) return null;
  return <div className="nt-stack" role="region" aria-label="Notifications">{shown.map((i) => <Notice key={i.id} i={i} hide={() => hide(stamp(i))} />)}</div>;
}

/** A repeated warning is shown again although somebody put the last one away. */
const stamp = (i: Item) => `${i.id}:${i.severity}:${i.repeating ? i.rounds : 1}`;

function Notice({ i, hide }: { i: Item; hide: () => void }) {
  const me = useMe().data;
  const plain = i.severity === "urgent" || i.severity === "critical";
  const seen = useAction(() => acknowledge(i.id), () => undefined);
  const k = stamp(i);
  useEffect(() => {
    if (plain) return;
    const t = setTimeout(hide, BRIEF_MS);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [k, plain]);
  return (
    <div className={`nt-notice sev-${i.severity}`} role={plain ? "alert" : "status"}>
      <div className="grow">
        <strong>{plain ? i.title : "Atlas"}</strong>
        <p>{i.message}</p>
        {i.url && <Link to={i.url} className="small">Open</Link>}
      </div>
      <button type="button" className="icon-button" aria-label={plain ? "Seen" : "Close"} onClick={() => { hide(); if (me && atLeast(me.role, "member")) seen.mutate(undefined); }}><Icon name="close" size={18} /></button>
    </div>
  );
}
