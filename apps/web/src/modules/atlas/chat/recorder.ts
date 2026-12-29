import { SilenceDetector, type Sensitivity } from "./silence";

/** Why the microphone can't be used, as a code the screen explains (see micHelp). */
export type MicProblem = "insecure" | "unsupported" | "denied" | "missing" | "in_use" | "failed";

export class MicError extends Error {
  constructor(public problem: MicProblem) { super(problem); }
}

export type EndReason = "stopped" | "silence" | "time" | "nothing" | "cancelled" | "failed";
export interface Recording { blob: Blob; seconds: number }
export interface Listening {
  /** Finish and hand over the recording. */
  stop: () => void;
  /** Throw the recording away. */
  cancel: () => void;
}
interface Options {
  sensitivity: Sensitivity;
  maxSeconds: number;
  /** Loudness from 0 to 1, about 20 times a second. */
  onLevel: (level: number) => void;
  /** Exactly once. A recording only for "stopped", "silence" and "time". */
  onEnd: (reason: EndReason, recording: Recording | null) => void;
  signal: AbortSignal;
}

/** Recording formats the server reads, the most dependable one for this browser first. */
export function pickFormat(supports: (type: string) => boolean, userAgent: string): string | undefined {
  const apple = /AppleWebKit/.test(userAgent) && !/Chrom(e|ium)|Android/.test(userAgent);
  const webm = ["audio/webm;codecs=opus", "audio/webm"], mp4 = ["audio/mp4"];
  return [...(apple ? [...mp4, ...webm] : [...webm, ...mp4]), "audio/ogg;codecs=opus"].find(supports);
}

export function micProblem(err: unknown): MicProblem {
  const name = err instanceof Error || err instanceof DOMException ? err.name : "";
  if (name === "NotAllowedError" || name === "SecurityError") return "denied";
  if (name === "NotFoundError" || name === "OverconstrainedError") return "missing";
  if (name === "NotReadableError" || name === "AbortError") return "in_use";
  return "failed";
}

/** Safari 16.4+: tells iOS what the page does with sound. Without it an answer can come out of the earpiece. */
export function audioSession(type: "auto" | "playback" | "play-and-record"): void {
  const s = (navigator as Navigator & { audioSession?: { type: string } }).audioSession;
  try { if (s) s.type = type; } catch { /* not allowed right now */ }
}

/**
 * Listen until told to stop, until it is quiet, or until the time is up. Call it from a tap: this is the only place
 * that opens the microphone, and it is closed again before onEnd. A page that goes to the background stops listening.
 */
export async function listen(o: Options): Promise<Listening> {
  if (!window.isSecureContext) throw new MicError("insecure");
  if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") throw new MicError("unsupported");
  const Ctx = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  const ctx = Ctx ? new Ctx() : null; // made during the tap, or Safari keeps it silent
  audioSession("play-and-record");
  let stream: MediaStream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } });
  } catch (err) {
    void ctx?.close();
    audioSession("auto");
    throw new MicError(micProblem(err));
  }
  const release = () => { stream.getTracks().forEach((t) => t.stop()); void ctx?.close().catch(() => undefined); audioSession("auto"); };
  if (o.signal.aborted) { release(); throw new DOMException("Closed", "AbortError"); }

  let recorder: MediaRecorder;
  try {
    const type = pickFormat((t) => MediaRecorder.isTypeSupported(t), navigator.userAgent);
    recorder = new MediaRecorder(stream, { ...(type ? { mimeType: type } : {}), audioBitsPerSecond: 48_000 });
  } catch {
    release();
    throw new MicError("unsupported");
  }
  const chunks: Blob[] = [];
  const started = performance.now();
  let reason: EndReason | null = null;
  let timer = 0;

  const end = (why: EndReason) => {
    if (reason) return;
    reason = why;
    clearInterval(timer);
    document.removeEventListener("visibilitychange", hidden);
    o.signal.removeEventListener("abort", cancel);
    if (recorder.state !== "inactive") recorder.stop(); else finish();
  };
  const cancel = () => end("cancelled");
  const hidden = () => { if (document.visibilityState === "hidden") cancel(); };
  let finished = false;
  const finish = () => {
    if (finished) return;
    finished = true;
    release();
    const why = reason ?? "failed";
    const blob = new Blob(chunks, { type: recorder.mimeType || "audio/mp4" });
    const keep = (why === "stopped" || why === "silence" || why === "time") && blob.size > 0;
    o.onEnd(keep || why === "cancelled" || why === "nothing" ? why : "failed", keep ? { blob, seconds: (performance.now() - started) / 1000 } : null);
  };
  recorder.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
  recorder.onstop = () => { end("failed"); finish(); }; // stopped by itself: a phone call, the microphone unplugged
  recorder.onerror = () => end("failed");
  document.addEventListener("visibilitychange", hidden);
  o.signal.addEventListener("abort", cancel);

  let analyser: AnalyserNode | null = null;
  if (ctx) {
    analyser = ctx.createAnalyser();
    analyser.fftSize = 1024;
    ctx.createMediaStreamSource(stream).connect(analyser);
    void ctx.resume().catch(() => undefined);
  }
  const data = new Uint8Array(1024);
  const detector = new SilenceDetector(o.sensitivity);
  timer = window.setInterval(() => {
    const now = performance.now();
    if (now - started > o.maxSeconds * 1000) return end("time");
    if (!analyser || ctx?.state !== "running") return; // loudness unknown: listen until the tap or the time limit
    analyser.getByteTimeDomainData(data);
    let sum = 0;
    for (const v of data) sum += ((v - 128) / 128) ** 2;
    const level = Math.sqrt(sum / data.length);
    o.onLevel(level);
    const d = detector.feed(level, now);
    if (d) end(d === "done" ? "silence" : "nothing");
  }, 50);
  recorder.start();
  return { stop: () => end("stopped"), cancel };
}

const APPLE = () => /iPhone|iPad/.test(navigator.userAgent) || (/Mac/.test(navigator.userAgent) && navigator.maxTouchPoints > 1);

/** What to do about it, for people. */
export function micHelp(p: MicProblem): { title: string; steps: string[] } {
  if (p === "denied") {
    return {
      title: "The microphone is blocked for this page.",
      steps: APPLE()
        ? ["Open the iPhone's Settings, then Apps, Safari, Microphone, and choose Ask or Allow.", "In Safari you can also tap the page menu left of the address, then Website Settings, Microphone, Allow.",
          "Come back here and tap the microphone again. If it was opened from the home screen, close the app first."]
        : ["Click the icon left of the address.", "Set Microphone to Allow.", "Reload the page and try again."],
    };
  }
  if (p === "insecure") {
    return { title: "Browsers only allow the microphone on a secure address.", steps: ["Open RV Command Center with its https:// address. Typing works here too."] };
  }
  if (p === "missing") return { title: "No microphone was found on this device.", steps: ["Connect one, or type your question."] };
  if (p === "in_use") return { title: "Another app is using the microphone.", steps: ["End the call or close the other app, then try again."] };
  if (p === "unsupported") return { title: "This browser can't record sound.", steps: ["Update it, or type your question."] };
  return { title: "The microphone could not be started.", steps: ["Try again, or type your question."] };
}
