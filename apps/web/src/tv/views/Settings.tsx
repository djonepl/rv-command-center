import { useCompass } from "../../modules/compass/data";
import { useSmart } from "../../modules/smart_devices/data";
import { useLogout } from "../../core/useLogout";
import { appVersion } from "../../core/updates";
import { useOn, useTv, useUser } from "../context";
import { rooms } from "../model";
import { IDLE_CHOICES, MARGIN_CHOICES, QUICK_SLOTS, ROTATE_CHOICES, TEXT_CHOICES, type TvPrefs } from "../prefs";
import { PROFILE_LABEL, TABS, TAB_LABEL, tvPath } from "../routes";
import { DialogFrame, Heading, PagedGrid, Reading, Tile, Toggle } from "../ui";
import { Small } from "../icons";
import { quickActions } from "./Lights";

const ROLE = { admin: "Admin", adult: "Adult", member: "Member", viewer: "Viewer" };
const minutes = (m: number) => (m === 0 ? "Off" : m === 1 ? "1 minute" : `${m} minutes`);
const seconds = (s: number) => (s === 0 ? "Off" : s < 60 ? `Every ${s} seconds` : `Every ${s / 60 === 1 ? "minute" : `${s / 60} minutes`}`);
const percent = (v: number) => (v === 0 ? "None" : `${v}%`);
const size = (v: number) => ({ 0.9: "Small", 1: "Normal", 1.1: "Large", 1.2: "Extra large" })[v] ?? `${v}`;
const STYLE = { photo: "Picture", dark: "Dark" };

function useRooms(): string[] {
  const on = useOn();
  const c = useCompass(on("compass")).data, s = useSmart(on("smart_devices")).data;
  return [...new Set([...rooms(c).filter((r) => r.lights.every((d) => d.room)).map((r) => r.name), ...(s?.devices ?? []).filter((d) => d.climate && d.room).map((d) => d.room)])].sort();
}

export function SettingsView() {
  const { prefs, setPrefs, openDialog, startAmbient, profile, background } = useTv();
  const user = useUser();
  const compass = useCompass(useOn()("compass")).data;
  const quick = quickActions(compass?.scenes ?? [], prefs.quick);
  const choice = (id: string) => () => openDialog({ type: "choice", id });
  type Row = { id: string; title: string; text: string; press?: () => void; toggle?: boolean };
  const rows: Row[] = [
    { id: "start", title: "Start screen", text: TAB_LABEL[prefs.startView], press: choice("start") },
    { id: "idle", title: "Ambient after", text: minutes(prefs.idleMinutes), press: choice("idle") },
    { id: "ambient", title: "Ambient look", text: STYLE[prefs.ambientStyle], press: choice("ambient") },
    { id: "now", title: "Show ambient now", text: "Any button wakes it", press: startAmbient },
    { id: "rotate", title: "Change pages by itself", text: seconds(prefs.rotateSeconds), press: choice("rotate") },
    { id: "room", title: "This TV's room", text: prefs.room || (profile === "default" ? "Not chosen" : `${PROFILE_LABEL[profile]} (automatic)`), press: choice("room") },
    { id: "margin", title: "Edge margin", text: percent(prefs.safeMargin), press: choice("margin") },
    { id: "text", title: "Text size", text: size(prefs.textScale), press: choice("text") },
    { id: "quick", title: "Light buttons", text: quick.map((q) => q.name).join(", ") || "None", press: choice("quick") },
    { id: "view", title: "View only", text: prefs.viewOnly ? "Controls are hidden" : "Controls are shown", press: () => setPrefs({ viewOnly: !prefs.viewOnly }), toggle: prefs.viewOnly },
    { id: "bg", title: "Pictures by location", toggle: prefs.locationBackgrounds, press: () => setPrefs({ locationBackgrounds: !prefs.locationBackgrounds }),
      text: !background.configured ? "No picture address set in RVCC" : !prefs.locationBackgrounds ? "Built-in picture" : background.custom ? "Using your pictures" : background.error ?? "Built-in picture" },
    { id: "account", title: "Account", text: user ? `${user.display_name} · ${ROLE[user.role]}` : "", press: choice("account") },
  ];
  return (
    <div className="tv-page">
      <Heading title="Settings" note={`Only for this TV · ${profile === "default" ? "no TV profile" : `${PROFILE_LABEL[profile]} profile`} · RVCC ${appVersion}`} />
      <PagedGrid id="settings" items={rows} cols={3} rows={4} keyOf={(r) => r.id} render={(r, i) => (
        <Tile fid={`set:${r.id}`} first={i === 0} className="tv-set-tile" pressed={r.toggle} onPress={r.press}>
          <span className="tv-row-text"><strong className={r.title.length > 18 ? "tv-name-s" : ""}>{r.title}</strong><span>{r.text}</span></span>{r.toggle !== undefined ? <Toggle on={r.toggle} /> : <Small name="right" />}
        </Tile>
      )} />
    </div>
  );
}

interface Option { id: string; name: string; on: boolean; run: () => void }

export function ChoiceDialog({ id, onClose }: { id: string; onClose: () => void }) {
  const { prefs, setPrefs, openDialog, profile } = useTv();
  const logout = useLogout(tvPath(profile));
  const compass = useCompass(useOn()("compass")).data;
  const roomNames = useRooms();
  const user = useUser();
  const pick = <K extends keyof TvPrefs>(key: K, values: readonly TvPrefs[K][], name: (v: TvPrefs[K]) => string): Option[] =>
    values.map((v) => ({ id: String(v), name: name(v), on: prefs[key] === v, run: () => { setPrefs({ [key]: v } as Partial<TvPrefs>); onClose(); } }));
  const scenes = compass?.scenes ?? [];
  const current = quickActions(scenes, prefs.quick).map((q) => q.id);
  const slots = Array.from({ length: QUICK_SLOTS }, (_, i) => (prefs.quick ? prefs.quick[i] ?? "" : current[i] ?? ""));
  const quickName = (q: string) => (q === "" ? "Empty" : q === "all-off" ? "All Off" : scenes.find((s) => `scene:${s.key}` === q)?.name ?? "Deleted scene");
  let title = "", note: string | undefined, options: Option[] = [];
  const slot = /^quick:([0-3])$/.exec(id);
  if (id === "start") { title = "Start screen"; options = pick("startView", TABS, (t) => TAB_LABEL[t]); }
  else if (id === "idle") { title = "Ambient after"; note = "without pressing a button"; options = pick("idleMinutes", IDLE_CHOICES, minutes); }
  else if (id === "ambient") { title = "Ambient look"; options = pick("ambientStyle", ["photo", "dark"] as const, (v) => STYLE[v]); }
  else if (id === "rotate") { title = "Change pages by itself"; note = "stops while someone uses the TV, and for alerts"; options = pick("rotateSeconds", ROTATE_CHOICES, seconds); }
  else if (id === "margin") { title = "Edge margin"; note = "if the TV cuts off the edges"; options = pick("safeMargin", MARGIN_CHOICES, percent); }
  else if (id === "text") { title = "Text size"; options = pick("textScale", TEXT_CHOICES, size); }
  else if (id === "room") { title = "This TV's room"; note = "shown first on Lights and Climate"; options = pick("room", ["", ...roomNames], (r) => r || "Automatic"); }
  else if (id === "quick") { title = "Light buttons"; note = "under the rooms on Lights"; options = slots.map((q, i) => ({ id: String(i), name: `${i + 1}. ${quickName(q)}`, on: false, run: () => openDialog({ type: "choice", id: `quick:${i}` }) })); }
  else if (slot) {
    const i = Number(slot[1]);
    title = `Light button ${i + 1}`;
    options = ["all-off", ...scenes.map((s) => `scene:${s.key}`), ""].map((q) => ({ id: q || "empty", name: quickName(q), on: slots[i] === q, run: () => { setPrefs({ quick: slots.map((v, n) => (n === i ? q : q && v === q ? "" : v)) }); onClose(); } }));
  } else if (id === "account") {
    title = user?.display_name ?? "Account";
    note = "What you may switch is decided by this account's role in RVCC";
    options = [{ id: "stay", name: "Stay signed in", on: false, run: onClose }, { id: "out", name: "Sign out of this TV", on: false, run: () => void logout() }];
  }
  return (
    <DialogFrame title={title} note={note} onClose={onClose}>
      {options.length === 0 ? <Reading fid="none" first>Nothing to choose here.</Reading> : (
        <PagedGrid id={`choice-${id}`} items={options} cols={2} rows={Math.min(4, Math.ceil(options.length / 2))} keyOf={(o) => o.id} render={(o, i) => (
          <Tile fid={`opt:${o.id}`} first={o.on || (i === 0 && !options.some((x) => x.on))} pressed={o.on} className="tv-choice-tile" onPress={o.run}><strong className={o.name.length > 20 ? "tv-name-s" : ""}>{o.name}</strong>{o.on && <Small name="check" />}</Tile>
        )} />
      )}
    </DialogFrame>
  );
}
