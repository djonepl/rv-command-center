import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useLocation } from "react-router-dom";
import { errorMessage, post } from "../core/api";
import { useModules } from "../core/hooks";
import { atLeast, type User } from "../core/types";
import { useAlerts, useCCSettings, useControlCenterLiveSync, useLocationNow, useWeather } from "../modules/control_center/data";
import { ago } from "../modules/control_center/format";
import type { Alert } from "../modules/control_center/types";
import { BUNDLED, loadImage, useBackground } from "./backgrounds";
import { TvContext, useLink, useOn, useTick, useTv, type TvContextValue } from "./context";
import { useFocusKeeper } from "./focus";
import { useTvHistory } from "./history";
import { IconDefs, Logo, Small } from "./icons";
import { nextPage, useIdle } from "./idle";
import { placeText, travelText } from "./model";
import { usePrefs } from "./prefs";
import { focusEl, useRemote } from "./remote";
import { parseTvPath, TAB_LABEL, TAB_OF, TABS, type View } from "./routes";
import { minutesIn, periodAt, stateCode, sunTimes } from "./sun";
import { Empty, Press } from "./ui";
import { AmbientView, useClock } from "./views/Ambient";
import { AlertsView, ClimateView, InternetView, PowerView, PropaneView, ProtectionView, TanksView, UtilitiesView, WaterView, WeatherView } from "./views/Details";
import { TvDialog } from "./views/Dialogs";
import { FloorplanView } from "./views/Floorplan";
import { HomeView } from "./views/Home";
import { LightsView } from "./views/Lights";
import { MediaView } from "./views/Media";
import { SettingsView } from "./views/Settings";

const VIEWS: Record<View, () => ReactNode> = {
  home: HomeView, floorplan: FloorplanView, lights: LightsView, climate: ClimateView, utilities: UtilitiesView, media: MediaView, settings: SettingsView,
  weather: WeatherView, power: PowerView, tanks: TanksView, water: WaterView, propane: PropaneView, protection: ProtectionView, internet: InternetView, alerts: AlertsView,
};

/** OK does nothing this long after an alert has taken the focus, so a press meant for something else can't dismiss it. */
const ALERT_GUARD_MS = 1_200;
const TOAST_MS = 6_000;

export function TvApp({ user, stale }: { user: User; stale: boolean }) {
  useControlCenterLiveSync();
  const qc = useQueryClient();
  const modules = useModules();
  const on = useOn();
  const [prefs, setPrefs] = usePrefs(user.id, parseTvPath(useLocation().pathname).profile);
  const nav = useTvHistory(prefs.startView);
  const { profile, view, param, dialog, ambient } = nav;
  const root = useRef<HTMLDivElement>(null);

  // ---- toasts ----
  const [toast, setToast] = useState<{ id: number; text: string; tone: "info" | "bad" } | null>(null);
  const showToast = useCallback((text: string, tone: "info" | "bad" = "info") => setToast({ id: Date.now() + Math.random(), text, tone }), []);
  useEffect(() => {
    if (!toast) return;
    const t = setTimeout(() => setToast(null), TOAST_MS);
    return () => clearTimeout(t);
  }, [toast]);

  // ---- connection and permissions ----
  const socket = useLink();
  const link = stale ? "offline" : socket;
  const blocked = link !== "ok" ? "Not connected to RVCC. Nothing was switched." : prefs.viewOnly ? "This TV is set to view only (Settings)." : null;

  // ---- alerts ----
  const alerts = useAlerts(on("alerts")).data;
  const active = (alerts ?? []).filter((a) => !a.cleared_at);
  const critical = active.filter((a) => a.severity === "critical" && !a.acknowledged_at).sort((a, b) => a.raised_at.localeCompare(b.raised_at));
  const canAck = atLeast(user.role, "member");
  const acknowledge = useCallback((a: Alert) => {
    if (a.acknowledged_at) return showToast("Already acknowledged. It goes away when the cause is gone.");
    if (blocked) return showToast(blocked, "bad");
    if (!canAck) return showToast("Your account may not acknowledge alerts.", "bad");
    post(`/api/alerts/${a.id}/ack`).catch((e) => showToast(errorMessage(e), "bad")).finally(() => qc.invalidateQueries({ queryKey: ["cc", "alerts"] }));
  }, [blocked, canAck, qc, showToast]);

  // ---- ambient, rotation ----
  const awake = useRef(true); // changes at once on waking; history follows a moment later
  useEffect(() => { awake.current = !ambient; }, [ambient]);
  const wake = () => { if (!awake.current) { awake.current = true; nav.back(); } };
  const activity = useIdle({
    idleMinutes: prefs.idleMinutes, rotateSeconds: prefs.rotateSeconds, ambient, dialog: !!dialog || nav.depth > 1, alarm: critical.length > 0,
    startAmbient: nav.startAmbient, rotate: () => nav.goTab(nextPage(TAB_OF[view])),
  });

  // ---- background picture ----
  const settings = useCCSettings(on("control_center")).data;
  const weather = useWeather(on("weather")).data, location = useLocationNow(on("location")).data;
  const now = useTick(30_000);
  useEffect(() => { void loadImage(BUNDLED); }, []); // in the browser before it is needed, also when the server is gone by then
  const address = settings?.tv_backgrounds_url ?? "";
  const bg = useBackground(address, prefs.locationBackgrounds && prefs.ambientStyle === "photo", stateCode(location), periodAt(minutesIn(location?.timezone, new Date(now)), sunTimes(weather, location)));

  // ---- focus and remote ----
  const layer = `${profile}/${view}/${param ?? ""}${dialog ? `/${JSON.stringify(dialog)}` : ""}`;
  const focus = useFocusKeeper(root, nav.settled ? layer : "");
  const okAfter = useRef(0);
  useRemote({
    root: () => root.current, asleep: () => !awake.current, wake, activity, okBlockedUntil: () => okAfter.current, back: nav.back,
    lastContent: focus.lastContent, restore: focus.restore,
  });
  const newest = critical.map((a) => a.id).join();
  const known = useRef("");
  useEffect(() => {
    const fresh = newest.split(",").some((id) => id && !known.current.includes(id));
    known.current = newest;
    if (!fresh) return;
    okAfter.current = performance.now() + ALERT_GUARD_MS;
    focusEl(root.current?.querySelector<HTMLElement>('.tv-alarm [data-fid]'));
  }, [newest]);

  const value = useMemo<TvContextValue>(() => ({
    profile, view, param, dialog, prefs, setPrefs, goTab: nav.goTab, open: nav.open, openDialog: nav.openDialog, back: nav.back, toast: showToast, blocked, acknowledge,
    startAmbient: nav.startAmbient, background: { error: bg.error, custom: bg.custom, configured: address.trim() !== "" },
  }), [profile, view, param, dialog, prefs, setPrefs, nav.goTab, nav.open, nav.openDialog, nav.back, nav.startAmbient, showToast, blocked, acknowledge, bg.error, bg.custom, address]);

  const Screen = VIEWS[view];
  const waiting = active.length - critical.length;
  const style = { "--m": prefs.safeMargin, "--ts": prefs.textScale } as CSSProperties;
  return (
    <TvContext.Provider value={value}>
      <div ref={root} className={`tv ${ambient ? "sleeping" : ""} ${critical.length > 0 ? "alarmed" : ""}`} style={style}>
        <IconDefs />
        <div className="tv-screen" aria-hidden={ambient || undefined}>
          <Header link={link} waiting={waiting} />
          <main className={`tv-main-area tv-view-${view}`} key={`${view}/${param ?? ""}`}>
            {!nav.settled ? null : modules.data ? <Screen /> : <Empty>{modules.isError ? "RVCC can't be reached. Trying again…" : "Loading…"}</Empty>}
          </main>
          <BottomBar />
          {dialog && nav.settled && <TvDialog dialog={dialog} onClose={nav.back} />}
        </div>
        {ambient && <AmbientView url={bg.url} onWake={() => { activity(); wake(); }} />}
        {critical.length > 0 && <Alarm list={critical} canAck={canAck && !prefs.viewOnly} />}
        {ambient && (link !== "ok" || waiting > 0) && <div className="tv-ambient-notes">{link !== "ok" && <LinkPill link={link} />}{waiting > 0 && <AlertPill count={waiting} />}</div>}
        <div className="tv-toasts" role="status" aria-live="polite">{toast && <div key={toast.id} className={`tv-toast ${toast.tone}`}><Small name={toast.tone === "bad" ? "warn" : "check"} />{toast.text}</div>}</div>
      </div>
    </TvContext.Provider>
  );
}

const LinkPill = ({ link }: { link: "ok" | "connecting" | "offline" }) => <span className="tv-pill bad"><Small name="warn" />{link === "connecting" ? "Connecting…" : "Offline"}</span>;
const AlertPill = ({ count }: { count: number }) => <span className="tv-pill"><Small name="warn" />{count === 1 ? "1 alert" : `${count} alerts`}</span>;

function Header({ link, waiting }: { link: "ok" | "connecting" | "offline"; waiting: number }) {
  const { time, day } = useClock();
  const { prefs, open, view } = useTv();
  const location = useLocationNow(useOn()("location")).data;
  const place = placeText(location), travel = travelText(location);
  return (
    <header className="tv-header" data-group="header">
      <div className="tv-brand"><Logo /><strong>RVCC</strong></div><i />
      <span className="tv-place">{place ?? "Location unavailable"}</span>
      {travel && <span className={`tv-travel ${travel === "Traveling" ? "moving" : ""}`}><b />{travel}</span>}
      <span className="tv-grow" />
      {prefs.viewOnly && <span className="tv-pill quiet" role="img" aria-label="View only"><Small name="lock" /></span>}
      {link !== "ok" && <LinkPill link={link} />}
      {waiting > 0 && view !== "alerts" && <Press fid="header:alerts" className="tv-pill-button" onPress={() => open("alerts")}><AlertPill count={waiting} /></Press>}
      <span className="tv-date">{day}</span><i /><time>{time}</time>
    </header>
  );
}

function BottomBar() {
  const { view, goTab } = useTv();
  return (
    <nav className="tv-nav" data-group="nav" aria-label="Pages">
      {TABS.map((t) => (
        <Press key={t} fid={`nav:${t}`} className="tv-tab" current={TAB_OF[view] === t} onPress={() => goTab(t)}><Small name={t} /><span>{TAB_LABEL[t]}</span></Press>
      ))}
    </nav>
  );
}

/** Unacknowledged critical alerts, above everything including the ambient screen. */
function Alarm({ list, canAck }: { list: Alert[]; canAck: boolean }) {
  const { acknowledge, open, view } = useTv();
  useTick(30_000);
  const a = list[0];
  return (
    <div className="tv-alarm" role="alert" data-always="" data-group="alarm">
      <Small name="warn" />
      <div><strong>{a.title}</strong><span>{[a.detail, ago(a.raised_at), list.length > 1 ? `${list.length - 1} more` : null].filter(Boolean).join(" · ")}</span></div>
      {canAck && <Press fid="alarm:ack" className="tv-text-button" onPress={() => acknowledge(a)}>Acknowledge</Press>}
      {view !== "alerts" && <Press fid="alarm:all" className="tv-text-button" onPress={() => open("alerts")}>View all</Press>}
    </div>
  );
}
