import { useCallback, useEffect, useRef, useState, useSyncExternalStore, type FormEvent } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Icon } from "../../../core/Icon";
import { ago } from "../../control_center/format";
import { isWallDisplay } from "../../control_center/Kiosk";
import { buttonHidden, forget, history, onButtonChange, useChatConfig, type ChatReady, type Turn } from "./data";
import { useChat, type Phase } from "./useChat";

/**
 * The microphone button on every page, and the conversation it opens. Not on TVs (a separate app), and on wall
 * displays only when an admin wants it there. The microphone is opened by a tap and by nothing else.
 */
export function AtlasChat({ wall = false }: { wall?: boolean }) {
  const config = useChatConfig().data;
  const hidden = useSyncExternalStore(onButtonChange, buttonHidden);
  if (!config?.allowed || !config.button || hidden) return null;
  if ((wall || isWallDisplay()) && !config.on_wall) return null;
  return <Chat config={config} />;
}

const BARS = 9;
type Chat = ReturnType<typeof useChat>;

function Chat({ config }: { config: ChatReady }) {
  const [open, setOpen] = useState(false);
  const wave = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const levels = useRef<number[]>(Array(BARS).fill(0));
  const onLevel = useCallback((v: number) => { // straight to the page: 20 times a second is too often for React
    const l = levels.current;
    l.push(Math.min(1, Math.sqrt(v * 4)));
    l.shift();
    wave.current?.querySelectorAll("i").forEach((bar, i) => bar.style.setProperty("--h", String(l[i])));
  }, []);
  const chat = useChat(config, onLevel);
  const { cancel } = chat;
  const close = useCallback(() => { cancel(); setOpen(false); requestAnimationFrame(() => button.current?.focus()); }, [cancel]);
  if (open) return <Conversation config={config} chat={chat} wave={wave} onClose={close} />;
  const ready = config.listening;
  return (
    <button ref={button} type="button" className={`ac-fab ${ready ? "" : "ac-off"}`} title={ready ? "Talk to Atlas" : `${config.listening_problem} You can type.`}
      aria-label={ready ? "Talk to Atlas" : "Ask Atlas by typing. Speech recognition is not available."}
      onClick={() => { setOpen(true); if (ready) void chat.start(); }}>
      <Icon name="mic" size={26} />
    </button>
  );
}

const STATUS: Record<Phase, string> = {
  ready: "Ready", starting: "Opening the microphone…", listening: "Listening…", recognizing: "Understanding your words…", thinking: "Checking the RV…",
  voicing: "Finding my voice…", speaking: "Speaking",
};
const EXAMPLES = ["Give me an RV status report", "How much propane do we have?", "What's the temperature in the bedroom?", "Are any doors open?"];

/** The part of the screen that is really visible: on an iPhone the keyboard covers the page without resizing it. */
function useVisibleArea(el: React.RefObject<HTMLElement | null>) {
  useEffect(() => {
    const v = window.visualViewport;
    if (!v) return;
    const fit = () => {
      el.current?.style.setProperty("--vh", `${v.height}px`);
      el.current?.style.setProperty("--vt", `${v.offsetTop}px`);
    };
    fit();
    v.addEventListener("resize", fit);
    v.addEventListener("scroll", fit);
    return () => { v.removeEventListener("resize", fit); v.removeEventListener("scroll", fit); };
  }, [el]);
}

function Conversation({ config, chat, wave, onClose }: { config: ChatReady; chat: Chat; wave: React.RefObject<HTMLDivElement | null>; onClose: () => void }) {
  const [text, setText] = useState("");
  const [earlier, setEarlier] = useState(false);
  const panel = useRef<HTMLElement>(null);
  const log = useRef<HTMLDivElement>(null);
  const input = useRef<HTMLInputElement>(null);
  const { phase, turns, asking, problem, note, blocked } = chat;
  useVisibleArea(panel);
  useEffect(() => {
    if (config.listening) panel.current?.focus(); else input.current?.focus();
    document.documentElement.classList.add("ac-open");
    return () => document.documentElement.classList.remove("ac-open");
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { // the newest question at the top, so a long answer is read from its beginning
    const l = log.current, newest = l?.querySelector<HTMLElement>(":scope > .ac-turn:last-of-type");
    if (!l || earlier) return;
    l.scrollTop = asking || problem || blocked || !newest ? l.scrollHeight : newest.offsetTop - l.offsetTop - 8;
  }, [turns.length, asking, problem, blocked, earlier]);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!text.trim()) return;
    setEarlier(false);
    chat.typed(text.trim());
    setText("");
    input.current?.blur(); // the keyboard would cover the answer
  };
  const edit = (question: string) => { chat.cancel(); setText(question); input.current?.focus(); };
  const last = turns[turns.length - 1];
  return (
    <section ref={panel} className="ac-panel" role="dialog" aria-label="Talk to Atlas" tabIndex={-1} onKeyDown={(e) => { if (e.key === "Escape") onClose(); }}>
      <header className="ac-head">
        <AtlasMark />
        <span className="grow"><strong>Atlas</strong><small className="muted" role="status">{phase === "ready" && !config.listening ? "Typing only" : STATUS[phase]}</small></span>
        <button type="button" className={`icon-button ${earlier ? "active" : ""}`} aria-pressed={earlier} aria-label="Earlier questions" onClick={() => setEarlier(!earlier)}><Icon name="history" size={20} /></button>
        <button type="button" className="icon-button" aria-label="Close" onClick={onClose}><Icon name="close" size={20} /></button>
      </header>
      <div ref={log} className="ac-log">
        {earlier ? <Earlier keeps={config.keeps_days} onRepeat={chat.repeat} onForgotten={() => { chat.reset(); setEarlier(false); }} /> : (
          <>
            {turns.length === 0 && !asking && !problem && ["ready", "starting", "listening"].includes(phase) && (
              <div className="ac-empty">
                <p className="muted">{phase !== "ready" ? "Ask about the RV," : config.listening ? "Tap the microphone and ask, or type," : "Type a question,"} for example:</p>
                {EXAMPLES.map((q) => <button key={q} type="button" onClick={() => chat.typed(q)}>{q}</button>)}
              </div>
            )}
            {turns.map((t) => <TurnView key={t.id} turn={t} onEdit={edit} onRepeat={chat.target === "text" ? undefined : () => chat.repeat(t)} />)}
            {asking && <p className="ac-you">{asking}</p>}
            {blocked && <button type="button" className="ac-play" onClick={chat.playBlocked}><Icon name="play" size={20} /> Play the answer</button>}
            {note && <p className="muted small" role="status">{note}</p>}
            {problem && (
              <div className="ac-problem" role="alert">
                <strong>{problem.title}</strong>
                {problem.steps && problem.steps.length > 1 ? <ol>{problem.steps.map((s) => <li key={s}>{s}</li>)}</ol> : problem.steps?.map((s) => <p key={s}>{s}</p>)}
              </div>
            )}
          </>
        )}
      </div>
      <div className="ac-stage">
        <span className="ac-side">{turns.length > 0 && phase === "ready" && <button type="button" className="ac-text" onClick={chat.reset}>New conversation</button>}</span>
        <Orb config={config} chat={chat} wave={wave} onStart={() => { setEarlier(false); void chat.start(); }} />
        <span className="ac-side">
          {(phase === "listening" || phase === "starting" || phase === "recognizing" || phase === "thinking" || phase === "voicing") &&
            <button type="button" className="ac-text" onClick={chat.cancel}>Cancel</button>}
          {phase === "ready" && last && chat.target !== "text" && <button type="button" className="ac-text" onClick={() => chat.repeat(last)}><Icon name="repeat" size={18} /> Repeat</button>}
        </span>
      </div>
      <p className="ac-hint muted small">{hint(phase, config)}</p>
      <form className="ac-type" onSubmit={submit}>
        <input ref={input} value={text} maxLength={300} placeholder="Or type a question" aria-label="Your question" enterKeyHint="send" autoComplete="off" onChange={(e) => setText(e.target.value)} />
        <button className="primary icon-button" aria-label="Ask" disabled={!text.trim()}><Icon name="send" size={20} /></button>
      </form>
      <label className="ac-where small"><span className="muted">Answers play on</span>
        <select value={chat.target} onChange={(e) => chat.choose(e.target.value)}>
          {config.voice && <option value="device">This device</option>}
          {config.speakers.map((s) => <option key={s.key} value={`speaker:${s.key}`}>{s.name}</option>)}
          <option value="text">Text only</option>
        </select>
      </label>
    </section>
  );
}

function hint(phase: Phase, c: ChatReady): string {
  if (phase === "listening") return c.silence === "off" ? "Tap when you are done." : "Tap when you are done, or just stop talking.";
  if (phase === "speaking") return "Tap to stop speaking.";
  if (phase === "starting") return "Allow the microphone if your device asks.";
  if (phase === "ready") return c.listening ? "Tap to talk." : c.listening_problem ?? "";
  return " ";
}

/** The big button: gold and ready, a blue wave while listening, a golden ring while working, sound bars while speaking. */
function Orb({ config, chat, wave, onStart }: { config: ChatReady; chat: Chat; wave: React.RefObject<HTMLDivElement | null>; onStart: () => void }) {
  const { phase } = chat;
  const look = phase === "listening" ? "listening" : phase === "speaking" ? "speaking" : phase === "ready" ? (config.listening ? "ready" : "off") : "busy";
  const label = { listening: "Stop listening and ask", speaking: "Stop speaking", ready: "Ask by voice", off: "Speech recognition is not available", busy: STATUS[phase] }[look];
  return (
    <button type="button" className={`ac-orb ac-${look}`} aria-label={label} disabled={look === "off" || look === "busy"}
      onClick={look === "listening" ? chat.finish : look === "speaking" ? chat.cancel : onStart}>
      {look === "listening" || look === "speaking" ? <div ref={wave} className="ac-wave">{Array.from({ length: BARS }, (_, i) => <i key={i} />)}</div> : <Icon name="mic" size={34} />}
    </button>
  );
}

function TurnView({ turn: t, onEdit, onRepeat }: { turn: Turn; onEdit?: (question: string) => void; onRepeat?: () => void }) {
  return (
    <article className="ac-turn">
      <p className="ac-you">{t.question}{onEdit && <button type="button" aria-label="Correct this question" onClick={() => onEdit(t.question)}><Icon name="edit" size={16} /></button>}</p>
      <div className="ac-atlas">
        <p>{t.answer}</p>
        {t.facts.length > 0 && <dl>{t.facts.map((f, i) => <div key={i}><dt>{f.label}</dt><dd>{f.value}</dd></div>)}</dl>}
        {onRepeat && <button type="button" className="ac-text" onClick={onRepeat}><Icon name="speaker" size={16} /> Hear it</button>}
      </div>
    </article>
  );
}

function Earlier({ keeps, onRepeat, onForgotten }: { keeps: number; onRepeat: (t: Turn) => void; onForgotten: () => void }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["atlas", "chat", "history"], queryFn: history, staleTime: 0, gcTime: 0 });
  const clear = useMutation({ mutationFn: forget, onSuccess: () => { qc.removeQueries({ queryKey: ["atlas", "chat", "history"] }); onForgotten(); } });
  const items = [...(q.data?.items ?? [])].reverse(); // newest first
  return (
    <>
      <p className="muted small">{keeps > 0 ? `Only you see these. They are kept for ${keeps} ${keeps === 1 ? "day" : "days"}.` : "Only you see these. They are forgotten half an hour after your last question."}</p>
      {q.isError ? <p className="muted">Not available.</p> : items.length === 0 && !q.isLoading && <p className="muted">No earlier questions.</p>}
      {items.map((t) => <div key={t.id}><small className="muted">{ago(t.at)}</small><TurnView turn={t} onRepeat={() => onRepeat(t)} /></div>)}
      {items.length > 0 && <button type="button" onClick={() => clear.mutate()} disabled={clear.isPending}>Forget all of these</button>}
      {clear.isError && <p className="notice small">That did not work. Please try again.</p>}
    </>
  );
}

/** Atlas's sign: five sides, like the engineer he takes after, around a voice. */
export function AtlasMark({ size = 38 }: { size?: number }) {
  return (
    <svg className="ac-mark" width={size} height={size} viewBox="0 0 40 40" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M20 3.5 36.5 15.5 30.2 35H9.8L3.5 15.5z" /><path d="M13 19v5m4.7-9v13m4.6-13v13M27 19v5" />
    </svg>
  );
}
