import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation } from "@tanstack/react-query";
import { errorMessage } from "../../../core/api";
import { Choice, Switch } from "../AtlasPage";
import { useAtlasSettings } from "../data";
import type { AtlasSettings } from "../types";
import { sound, transcribe, useChatStatus, type ChatStatus, type Transcript } from "./data";
import { player } from "./player";
import { listen, micHelp, MicError, type Listening, type Recording } from "./recorder";

const LANGUAGE: Record<string, string> = { en: "English", pl: "Polish" };
const seconds = (v: number | null | undefined) => (v === null || v === undefined ? "–" : `${v.toFixed(1)} s`);

/** Settings › Atlas › Talk to Atlas: who may, how it listens, where answers play, and a test of each part by itself. */
export function TalkTab() {
  const [msg, setMsg] = useState<string | null>(null);
  const { settings: s, failed, save } = useAtlasSettings(setMsg);
  const status = useChatStatus();
  if (!s) return <p className="muted">{failed ? "Atlas's settings are not available." : "Loading…"}</p>;
  const speakers = status.data?.speakers ?? [];
  const gone = s.chat_playback.startsWith("speaker:") && status.data && !speakers.some((x) => `speaker:${x.key}` === s.chat_playback);
  return (
    <>
      {msg && <p className="notice small" role="status">{msg}</p>}
      <Recognition status={status.data} failed={status.isError} settings={s} save={save} />
      <div className="tile">
        <h3>THE MICROPHONE BUTTON</h3>
        <Switch label="Talk to Atlas" hint="Atlas answers questions about the RV. He can look at everything and operate nothing." checked={s.chat_enabled} onChange={(v) => save({ chat_enabled: v })} />
        <Switch label="Button on every page" hint="Each device can hide it under Account." checked={s.chat_button} disabled={!s.chat_enabled} onChange={(v) => save({ chat_button: v })} />
        <Switch label="Button on wall displays" hint="Off by default. TVs never show it." checked={s.chat_on_wall} disabled={!s.chat_enabled || !s.chat_button} onChange={(v) => save({ chat_on_wall: v })} />
        <Choice label="Who can use it" hint="Everybody only hears about what their role may see." value={s.chat_role}
          options={[["viewer", "Everybody who signs in"], ["member", "Members and up"], ["adult", "Adults and admins"], ["admin", "Admins only"]]} onChange={(v) => save({ chat_role: v })} />
        <Choice label="Stop when it gets quiet" hint="How soon after your last word listening stops by itself. Thirty seconds is always the limit." value={s.silence_sensitivity}
          options={[["high", "Quickly (1.1 s)"], ["medium", "Normal (1.7 s)"], ["low", "Patiently (2.6 s)"], ["off", "Never, I tap"]]} onChange={(v) => save({ silence_sensitivity: v })} />
      </div>
      <div className="tile">
        <h3>ANSWERS</h3>
        <Choice label="Play answers on" hint="The default. Each device can choose another place in the conversation." value={s.chat_playback}
          options={[["device", "The device that asks"], ...speakers.map((x): [string, string] => [`speaker:${x.key}`, x.name]), ...(gone ? [[s.chat_playback, "A speaker that is gone"] as [string, string]] : []), ["text", "Text only"]]}
          onChange={(v) => save({ chat_playback: v })} />
        <Choice label="Keep conversations" hint="Only the person who asked can read them. Recordings are never kept." value={String(s.chat_history_days)}
          options={[["0", "No, forget after half an hour"], ["1", "1 day"], ["7", "7 days"], ["30", "30 days"], ["90", "90 days"],
            ...([0, 1, 7, 30, 90].includes(s.chat_history_days) ? [] : [[String(s.chat_history_days), `${s.chat_history_days} days`] as [string, string]])]}
          onChange={(v) => save({ chat_history_days: Number(v) })} />
        <p className="muted small">Names come from <Link to="?tab=family">Family profiles</Link>, character from <Link to="?tab=general">General</Link>, and the phrases from the <Link to="?tab=library">library</Link>, under Conversation.</p>
      </div>
      <Tests />
      <div className="tile">
        <h3>WHO WORKS OUT WHAT YOU MEAN</h3>
        <dl className="at-behavior">{status.data?.providers.map((p) => <div key={p.id}><dt>{p.usable && <span className="good">● </span>}{p.label}</dt><dd className="muted">{p.detail}</dd></div>)}</dl>
        <p className="muted small">Whoever works out the question, the answer always comes from the RV's own readings.</p>
      </div>
    </>
  );
}

function Recognition({ status, failed, settings: s, save }: { status?: ChatStatus; failed: boolean; settings: AtlasSettings; save: (p: Partial<AtlasSettings>) => void }) {
  const t = status?.stt;
  return (
    <div className="tile">
      <h3>SPEECH RECOGNITION</h3>
      {!t ? <p className="muted">{failed ? "Not available." : "Loading…"}</p> : t.ready ? <p><span className="good">● Connected</span> and ready</p> : <p className="notice">{t.problem}</p>}
      {t?.model && (
        <dl className="an-facts small">
          <div><dt>Model</dt><dd>{t.model}</dd></div>
          <div><dt>Languages</dt><dd>{(t.languages ?? []).map((l) => LANGUAGE[l] ?? l).join(", ") || "–"}</dd></div>
          <div><dt>Last recording</dt><dd>{seconds(t.last_duration_seconds)}</dd></div>
          <div><dt>Last processing time</dt><dd>{seconds(t.last_processing_seconds)}</dd></div>
          <div><dt>Average processing time</dt><dd>{seconds(t.average_processing_seconds)}</dd></div>
          <div><dt>Version</dt><dd>{t.version ?? "–"}</dd></div>
        </dl>
      )}
      <Switch label="Speech recognition" hint="On the RV's own server. Recordings never leave it and are not stored. Off: questions can still be typed." checked={s.stt_enabled} onChange={(v) => save({ stt_enabled: v })} />
      <Choice label="Spoken language" hint="Automatic decides for each recording. Choose one language if it picks the wrong one. Atlas always answers in English." value={s.stt_language}
        options={[["auto", "Automatic"], ["en", "English"], ["pl", "Polish"]]} onChange={(v) => save({ stt_language: v })} />
    </div>
  );
}

type Kind = "mic" | "speech";

/** Each part by itself, so it is clear which one has a problem. Nothing here asks Atlas anything. */
function Tests() {
  const [running, setRunning] = useState<{ kind: Kind; state: "starting" | "listening" | "working" } | null>(null);
  const [recording, setRecording] = useState<Recording | null>(null);
  const [peak, setPeak] = useState(0);
  const [result, setResult] = useState<(Transcript & { total: number; size: number; type: string }) | null>(null);
  const [language, setLanguage] = useState("");
  const [problem, setProblem] = useState<{ title: string; steps?: string[] } | null>(null);
  const meter = useRef<HTMLElement>(null);
  const mic = useRef<Listening | null>(null);
  const work = useRef(new AbortController());
  useEffect(() => () => { work.current.abort(); player.stop(); }, []);

  const start = async (kind: Kind) => {
    work.current.abort();
    const { signal } = (work.current = new AbortController());
    player.stop();
    player.unlock();
    setProblem(null); setRecording(null); setResult(null); setPeak(0);
    setRunning({ kind, state: "starting" });
    let loudest = 0;
    try {
      mic.current = await listen({
        sensitivity: kind === "mic" ? "off" : "medium", maxSeconds: kind === "mic" ? 5 : 30, signal,
        onLevel: (v) => { loudest = Math.max(loudest, v); meter.current?.style.setProperty("--h", String(Math.min(1, Math.sqrt(v * 4)))); },
        onEnd: async (why, rec) => {
          if (signal.aborted) return;
          setPeak(loudest);
          if (!rec) { setRunning(null); setProblem({ title: why === "nothing" ? "No speech was heard." : "The recording was interrupted." }); return; }
          if (kind === "mic") { setRecording(rec); setRunning(null); return; }
          setRunning({ kind, state: "working" });
          const at = performance.now();
          try {
            const t = await transcribe(rec.blob, signal, language || undefined);
            setResult({ ...t, total: (performance.now() - at) / 1000, size: rec.blob.size, type: rec.blob.type });
          } catch (err) {
            if (!signal.aborted) setProblem({ title: errorMessage(err) });
          }
          if (!signal.aborted) setRunning(null);
        },
      });
      if (!signal.aborted) setRunning({ kind, state: "listening" });
    } catch (err) {
      if (signal.aborted) return;
      setRunning(null);
      setProblem(err instanceof MicError ? micHelp(err.problem) : { title: errorMessage(err) });
    }
  };
  const voice = useMutation({
    mutationFn: async () => {
      const blob = await sound("/api/atlas/chat/voice-test");
      const r = await player.play(blob, () => undefined);
      if (r !== "playing") throw new Error(r === "blocked" ? "This browser blocked the sound. Tap once more." : "This device could not play the sound.");
    },
  });
  const listening = running?.state === "listening";
  return (
    <div className="tile">
      <h3>TESTS ON THIS DEVICE</h3>
      <div className="ac-test">
        <div className="grow"><strong>Microphone</strong><p className="muted small">Records up to five seconds and plays them back. Nothing is sent anywhere.</p></div>
        {running?.kind === "mic" && listening ? <button type="button" onClick={() => mic.current?.stop()}>Stop</button>
          : <button type="button" disabled={running !== null} onClick={() => void start("mic")}>Test microphone</button>}
      </div>
      <div className="ac-test">
        <div className="grow"><strong>Speech recognition</strong><p className="muted small">Shows the words that were recognized, and nothing else happens with them.</p></div>
        <select aria-label="Language for this test" value={language} onChange={(e) => setLanguage(e.target.value)} disabled={running !== null}>
          <option value="">As set above</option><option value="auto">Automatic</option><option value="en">English</option><option value="pl">Polish</option>
        </select>
        {running?.kind === "speech" && listening ? <button type="button" onClick={() => mic.current?.stop()}>Stop</button>
          : <button type="button" disabled={running !== null} onClick={() => void start("speech")}>Test recognition</button>}
      </div>
      <div className="ac-test">
        <div className="grow"><strong>Voice</strong><p className="muted small">Atlas says one sentence on this device.</p></div>
        <button type="button" disabled={voice.isPending || running !== null} onClick={() => { player.unlock(); voice.mutate(); }}>{voice.isPending ? "Preparing…" : "Test voice"}</button>
      </div>
      {running && <p role="status">{running.state === "starting" ? "Opening the microphone…" : running.state === "working" ? "Recognizing…" : <>Listening. Say something. <span className="ac-meter"><i ref={meter} /></span></>}</p>}
      {recording && (
        <p role="status">{peak < 0.01 ? <span className="notice">Almost no sound was recorded. </span> : <span className="good">● Sound was recorded. </span>}
          {recording.seconds.toFixed(1)} s, {Math.round(recording.blob.size / 1024)} KB{" "}
          <button type="button" onClick={() => void player.play(recording.blob, () => undefined)}>Play it back</button></p>
      )}
      {result && (
        <div role="status">
          <p className="at-preview">{result.text ? `“${result.text}”` : "No words were recognized."}</p>
          <dl className="an-facts small">
            <div><dt>Language</dt><dd>{result.language ? LANGUAGE[result.language] : "–"}</dd></div>
            <div><dt>Recording</dt><dd>{seconds(result.duration_seconds)}, {Math.round(result.size / 1024)} KB</dd></div>
            <div><dt>Processing</dt><dd>{seconds(result.processing_seconds)}</dd></div>
            <div><dt>With sending</dt><dd>{seconds(result.total)}</dd></div>
            <div><dt>Format</dt><dd>{result.type}</dd></div>
          </dl>
        </div>
      )}
      {voice.isError && <p className="notice small">{errorMessage(voice.error)}</p>}
      {problem && <div className="ac-problem" role="alert"><strong>{problem.title}</strong>{problem.steps?.map((x) => <p key={x} className="small">{x}</p>)}</div>}
    </div>
  );
}
