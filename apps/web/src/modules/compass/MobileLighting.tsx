import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Icon } from "../../core/Icon";
import { useMobilePrefs, useSaveMobilePrefs } from "../control_center/mobilePrefs";
import { HealthBadge } from "./Health";
import { Bulb, SCHEDULE_SHORT } from "./LightControl";
import { LightSheet, LightSwitch } from "./LightSheet";
import { SceneBar } from "./Scenes";
import { StairArt } from "./Stairs";
import { lightCss } from "./ColorControl";
import { inControls, isDimmable, shownState, useCompass, useGroupCommand } from "./data";
import { favoriteLights, MAX_FAVORITES } from "./favorites";
import type { DeviceNow } from "./types";

/** "10% brightness", "On", "Off": hue and white temperature stay in the light's own controls. */
export function rowStatus(d: DeviceNow): string {
  if (!d.available) return d.found ? "Unavailable" : "Not found in Home Assistant";
  const { on, brightness } = shownState(d);
  if (on === null) return "Unknown";
  if (!on) return "Off";
  return isDimmable(d) && brightness !== null ? `${brightness}% brightness` : "On";
}

function LightRow({ d, slot, onMore, onError }: { d: DeviceNow; slot: boolean; onMore: () => void; onError: (m: string) => void }) {
  const { on } = shownState(d);
  const failed = d.pending && d.pending.status !== "sent" ? d.pending : null;
  const color = d.kind === "color_light";
  return (
    <li className={`ml-row ${d.available ? "" : "ml-na"}`}>
      {d.steps ? <StairArt d={d} size={28} /> : <Bulb on={on} unavailable={!d.available} size={28} color={lightCss(d)} />}
      <span className="ml-text">
        <strong>{d.name}</strong>
        <span className="small muted">{rowStatus(d)}{d.schedule && ` · ${SCHEDULE_SHORT[d.schedule.mode]}`}{d.pending?.status === "sent" && <span className="spinner" aria-label="Sending" />}</span>
        {failed && <span className="small notice">{failed.status === "failed" ? "Command failed" : "Not confirmed"}: {failed.error}</span>}
      </span>
      <LightSwitch d={d} onError={onError} />
      {isDimmable(d) && d.can_control
        ? <button type="button" className="ml-more" aria-haspopup="dialog" aria-label={`${d.name} ${color ? "color and brightness" : d.steps ? "steps, brightness and schedule" : "brightness"}`} onClick={onMore}><Icon name="more" size={22} /></button>
        : slot && <span className="ml-more" aria-hidden="true" />}
    </li>
  );
}

/** Moves the Atlas button to the other side while it would cover the switches. */
function useClearOfAtlas(el: React.RefObject<HTMLElement | null>) {
  useEffect(() => {
    if (typeof IntersectionObserver === "undefined") return;
    const root = document.documentElement;
    let io: IntersectionObserver | undefined;
    const watch = () => {
      io?.disconnect();
      if (!el.current) return;
      // The corner of the screen the button lives in, with some room around it.
      const top = Math.max(0, window.innerHeight - 190), left = Math.max(0, window.innerWidth - 90);
      io = new IntersectionObserver(([e]) => root.classList.toggle("ac-aside", e.isIntersecting), { rootMargin: `-${top}px 0px 0px -${left}px` });
      io.observe(el.current);
    };
    watch();
    window.addEventListener("resize", watch);
    return () => { io?.disconnect(); window.removeEventListener("resize", watch); root.classList.remove("ac-aside"); };
  }, [el]);
}

/** The Lighting tile on a phone: one light per row, favorites first, everything else one tap away. */
export function MobileLightingCard() {
  const q = useCompass();
  const prefs = useMobilePrefs();
  const [msg, setMsg] = useState<string | null>(null);
  const [all, setAll] = useState(false);
  const [more, setMore] = useState<string | null>(null);
  const group = useGroupCommand(setMsg);
  const body = useRef<HTMLDivElement>(null);
  useClearOfAtlas(body);
  const lights = (q.data?.devices ?? []).filter((d) => inControls(d) && d.dashboard);
  const favorites = favoriteLights(lights, prefs.data?.favorite_lights ?? []);
  const rest = lights.filter((d) => !favorites.includes(d));
  const shown = all ? [...favorites, ...rest] : favorites;
  const on = lights.filter((d) => shownState(d).on).length;
  const slot = lights.some((d) => isDimmable(d) && d.can_control);
  const open = more ? lights.find((d) => d.key === more) : undefined;
  return (
    <section className="tile cc-card cp-card ml-card">
      <header className="ml-head">
        <h3><Link to="/lighting">LIGHTING</Link></h3>
        {lights.length > 0 && <span className={`ml-count ${on ? "ml-lit" : ""}`} role="status">{on} on</span>}
        <button type="button" aria-label="All lights off" disabled={!on || group.isPending || lights.every((d) => !d.can_control)}
          onClick={() => { setMsg(null); group.mutate({ action: "off" }); }}>All off</button>
      </header>
      {q.data && q.data.health.status !== "healthy" && <p className="ml-health"><HealthBadge data={q.data} /></p>}
      <div ref={body}>
        {!q.data || prefs.isLoading ? <p className="muted cc-empty">{q.isError ? "Lighting unavailable." : "Loading…"}</p>
          : lights.length === 0 ? <p className="muted cc-empty">No lights shown. An admin can choose them under Settings › Lighting.</p> : (
            <>
              <ul className="ml-list">
                {shown.map((d) => <LightRow key={d.key} d={d} slot={slot} onMore={() => { setMsg(null); setMore(d.key); }} onError={setMsg} />)}
              </ul>
              {rest.length > 0 && (
                <button type="button" className={`ml-all ${all ? "ml-open" : ""}`} aria-expanded={all} onClick={() => setAll(!all)}>
                  {all ? "Show favorites" : `Show all ${lights.length} lights`} <Icon name="chevron" size={18} />
                </button>
              )}
              <SceneBar scenes={q.data.scenes} onMessage={setMsg} />
            </>
          )}
      </div>
      {msg && !open && <p className="small notice" role="status">{msg}</p>}
      {open && <LightSheet d={open} msg={msg} onClose={() => setMore(null)} onError={setMsg} />}
    </section>
  );
}

/** Part of Customize on a phone: which lights the tile starts with, and their order. Saved with every tap. */
export function FavoriteLightsEditor() {
  const q = useCompass();
  const prefs = useMobilePrefs();
  const [error, setError] = useState<string | null>(null);
  const save = useSaveMobilePrefs(setError);
  if (!q.data || !prefs.data) return null;
  const lights = q.data.devices.filter((d) => inControls(d) && d.dashboard);
  if (lights.length === 0) return null;
  const chosen = prefs.data.favorite_lights.some((k) => lights.some((d) => d.key === k));
  const favorites = favoriteLights(lights, prefs.data.favorite_lights);
  const others = lights.filter((d) => !favorites.includes(d));
  const put = (next: DeviceNow[]) => { setError(null); save.mutate({ favorite_lights: next.map((d) => d.key) }); };
  const swap = (i: number, j: number) => { const n = [...favorites]; [n[i], n[j]] = [n[j], n[i]]; put(n); };
  const full = favorites.length >= MAX_FAVORITES;
  return (
    <section className="tile mf">
      <h3>FAVORITE LIGHTS ON YOUR PHONE</h3>
      <p className="muted small">The Lighting tile starts with these, up to {MAX_FAVORITES}, in this order. Saved as you tap, for your account only. Other screens don't change.</p>
      <ol className="mf-list">
        {favorites.map((d, i) => (
          <li key={d.key}>
            <span className="grow">{d.name}</span>
            <button type="button" aria-label={`Move ${d.name} up`} disabled={i === 0} onClick={() => swap(i, i - 1)}>↑</button>
            <button type="button" aria-label={`Move ${d.name} down`} disabled={i === favorites.length - 1} onClick={() => swap(i, i + 1)}>↓</button>
            <button type="button" aria-label={`Remove ${d.name} from favorites`} disabled={favorites.length === 1} onClick={() => put(favorites.filter((x) => x !== d))}><Icon name="close" size={18} /></button>
          </li>
        ))}
      </ol>
      {others.length > 0 && (
        <>
          <p className="small muted">{full ? "Remove one to add another." : "Tap a light to add it."}</p>
          <div className="mf-add">
            {others.map((d) => <button key={d.key} type="button" disabled={full} onClick={() => put([...favorites, d])}>+ {d.name}</button>)}
          </div>
        </>
      )}
      {chosen && <button type="button" className="mf-reset" onClick={() => put([])}>Use the first {MAX_FAVORITES} lights</button>}
      {error && <p className="error" role="alert">{error}</p>}
    </section>
  );
}
