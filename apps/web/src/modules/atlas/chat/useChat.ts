import { useCallback, useEffect, useRef, useState } from "react";
import { errorMessage } from "../../../core/api";
import { answerSound, ask, playbackFor, say, setPlayback, transcribe, type ChatReady, type Turn } from "./data";
import { player } from "./player";
import { listen, MicError, micHelp, type EndReason, type Listening, type Recording } from "./recorder";

export type Phase = "ready" | "starting" | "listening" | "recognizing" | "thinking" | "voicing" | "speaking";
export interface Problem { title: string; steps?: string[] }

const NOT_HEARD = "I heard nothing. Tap the microphone and try again.";

/** One conversation: listening, recognizing, asking and playing, one step at a time. */
export function useChat(config: ChatReady, onLevel: (level: number) => void) {
  const [phase, setPhase] = useState<Phase>("ready");
  const [turns, setTurns] = useState<Turn[]>([]);
  const [asking, setAsking] = useState<string | null>(null); // the question that is being answered
  const [problem, setProblem] = useState<Problem | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [blocked, setBlocked] = useState<{ turn: string; blob: Blob } | null>(null); // needs a tap to be heard
  const [playback, choose] = useState(() => playbackFor(config));
  const target = playbackFor(config, playback); // a speaker can disappear while the screen is open
  const mic = useRef<Listening | null>(null);
  const work = useRef(new AbortController()); // everything that is running; a new action ends it
  const conversation = useRef<string | null>(null);
  const live = useRef({ target, config });
  live.current = { target, config };

  /** End whatever is running and start something new. */
  const begin = useCallback(() => {
    work.current.abort();
    work.current = new AbortController();
    mic.current = null;
    player.stop();
    setAsking(null);
    setProblem(null);
    setNote(null);
    setBlocked(null);
    return work.current.signal;
  }, []);

  const failed = useCallback((err: unknown, signal: AbortSignal) => {
    if (signal.aborted) return;
    setAsking(null);
    setPhase("ready");
    setProblem(err instanceof MicError ? micHelp(err.problem) : { title: errorMessage(err) });
  }, []);

  const play = useCallback(async (turn: string, blob: Blob, signal: AbortSignal) => {
    setBlocked(null);
    setPhase("speaking");
    const r = await player.play(blob, () => { if (!signal.aborted) setPhase("ready"); });
    if (signal.aborted) return;
    if (r !== "playing") setPhase("ready");
    if (r === "blocked") setBlocked({ turn, blob });
    if (r === "failed") setNote("This device could not play the answer.");
  }, []);

  /** Let an answer be heard where the person chose. The text is already on the screen, so a failure is only a note. */
  const voice = useCallback(async (turn: Turn, signal: AbortSignal) => {
    const to = live.current.target;
    if (to === "text") return setPhase("ready");
    setPhase("voicing");
    try {
      if (to === "device") {
        const blob = await answerSound(turn.id, signal);
        if (!signal.aborted) await play(turn.id, blob, signal);
      } else {
        const r = await say(turn.id, to.slice("speaker:".length));
        if (!signal.aborted) { setPhase("ready"); setNote(`Sent to ${r.destination}.`); }
      }
    } catch (err) {
      if (!signal.aborted) { setPhase("ready"); setNote(errorMessage(err)); }
    }
  }, [play]);

  const send = useCallback(async (text: string, source: Turn["source"], signal: AbortSignal) => {
    setAsking(text);
    setPhase("thinking");
    try {
      const r = await ask(text, conversation.current, source, signal);
      if (signal.aborted) return;
      conversation.current = r.conversation;
      setAsking(null);
      setTurns((t) => [...t, r.turn]);
      await voice(r.turn, signal);
    } catch (err) {
      failed(err, signal);
    }
  }, [failed, voice]);

  const heard = useCallback(async (why: EndReason, rec: Recording | null, signal: AbortSignal) => {
    mic.current = null;
    if (signal.aborted) return;
    if (!rec) {
      setPhase("ready");
      if (why === "nothing") setProblem({ title: NOT_HEARD });
      if (why === "failed") setProblem({ title: "The recording was interrupted. Please try again." });
      return;
    }
    setPhase("recognizing");
    try {
      const t = await transcribe(rec.blob, signal);
      if (signal.aborted) return;
      if (!t.text.trim()) { setPhase("ready"); setProblem({ title: NOT_HEARD }); return; }
      await send(t.text, "voice", signal);
    } catch (err) {
      failed(err, signal);
    }
  }, [failed, send]);

  /** Only ever called by a tap. */
  const start = useCallback(async () => {
    const signal = begin();
    if (live.current.target === "device") player.unlock();
    setPhase("starting");
    try {
      const l = await listen({
        sensitivity: live.current.config.silence, maxSeconds: live.current.config.max_seconds, onLevel, signal,
        onEnd: (why, rec) => { void heard(why, rec, signal); },
      });
      if (signal.aborted) return;
      mic.current = l;
      setPhase("listening");
    } catch (err) {
      failed(err, signal);
    }
  }, [begin, failed, heard, onLevel]);

  const typed = useCallback((text: string) => {
    const signal = begin();
    if (live.current.target === "device") player.unlock();
    void send(text, "typed", signal);
  }, [begin, send]);

  const repeat = useCallback((turn: Turn) => {
    const signal = begin();
    if (live.current.target === "device") player.unlock();
    void voice(turn, signal);
  }, [begin, voice]);

  const cancel = useCallback(() => { begin(); setPhase("ready"); }, [begin]);
  const reset = useCallback(() => { cancel(); conversation.current = null; setTurns([]); }, [cancel]);
  useEffect(() => () => { work.current.abort(); player.stop(); }, []);

  return {
    phase, turns, asking, problem, note, blocked, target, start, typed, repeat, cancel, reset,
    finish: () => mic.current?.stop(),
    playBlocked: () => { if (blocked) void play(blocked.turn, blocked.blob, work.current.signal); },
    choose: (p: string) => { setPlayback(p); choose(p); if (p !== "device") player.stop(); },
  };
}
