import { useEffect, useRef, type ReactNode } from "react";
import { onlineManager } from "@tanstack/react-query";
import { useMe } from "../core/hooks";
import { RealtimeProvider } from "../core/realtime";
import { AuthGate } from "../pages/AuthPages";
import { IconDefs, Logo } from "./icons";
import { keyOf } from "./remote";
import { TvApp } from "./TvApp";
import "./tv.css";

const RETRY_MS = 10_000;

/** The TV interface, loaded only on /tv. It shares the sign-in, data and live connection with the dashboard, not its layout. */
export default function TvRoot() {
  const me = useMe();
  const { refetch } = me;
  const lost = me.isError;
  useEffect(() => {
    // By default a command given while the TV has no network is kept and sent later. On a wall TV
    // that would switch something long after the press, so commands fail at once instead.
    onlineManager.setEventListener(() => () => undefined);
    onlineManager.setOnline(true);
  }, []);
  useEffect(() => {
    if (!lost) return;
    const t = setInterval(() => void refetch(), RETRY_MS);
    return () => clearInterval(t);
  }, [lost, refetch]);
  if (me.data) return <RealtimeProvider><TvApp user={me.data} stale={lost} /></RealtimeProvider>;
  if (me.isLoading) return <Cover>Connecting to RVCC…</Cover>;
  if (lost) return <Cover>RVCC can’t be reached. Trying again every {RETRY_MS / 1000} seconds…</Cover>;
  return <SignIn />;
}

const Cover = ({ children }: { children: ReactNode }) => (
  <div className="tv"><IconDefs /><div className="tv-wait"><div className="tv-brand"><Logo /><strong>RVCC</strong></div><p>{children}</p></div></div>
);

/** The normal sign-in, sized for a TV. The address stays the same, so the TV continues where it was going. */
function SignIn() {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = ref.current!;
    const fields = () => [...el.querySelectorAll<HTMLElement>("input, button")];
    const first = () => { if (!el.contains(document.activeElement) || document.activeElement === el) fields()[0]?.focus(); };
    first();
    const seen = new MutationObserver(first); // the form appears once the server has answered
    seen.observe(el, { childList: true, subtree: true });
    const onKey = (e: KeyboardEvent) => {
      const key = keyOf(e);
      if (key !== "up" && key !== "down") return;
      const list = fields(), i = list.indexOf(document.activeElement as HTMLElement);
      list[Math.max(0, Math.min(list.length - 1, i + (key === "down" ? 1 : -1)))]?.focus();
      e.preventDefault();
    };
    el.addEventListener("keydown", onKey);
    return () => { seen.disconnect(); el.removeEventListener("keydown", onKey); };
  }, []);
  return <div className="tv"><IconDefs /><div ref={ref} className="tv-signin"><div className="tv-brand"><Logo /><strong>RVCC</strong></div><AuthGate /></div></div>;
}
