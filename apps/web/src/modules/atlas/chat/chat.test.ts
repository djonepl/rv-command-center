import { afterEach, describe, expect, it, vi } from "vitest";
import { playbackFor, type ChatReady } from "./data";
import { Player, silentWav } from "./player";
import { listen, micHelp, micProblem, pickFormat, type EndReason, type Recording } from "./recorder";
import { SilenceDetector } from "./silence";

const IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 19_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/19.0 Mobile/15E148 Safari/604.1";
const CHROME = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36";

/** Feed loudness in steps of 50 ms and return the decision with its time. */
function run(d: SilenceDetector, parts: [level: number, ms: number][]) {
  let t = 1000;
  for (const [level, ms] of parts) {
    for (const end = t + ms; t < end; t += 50) {
      const r = d.feed(level, t);
      if (r) return [r, t - 1000];
    }
  }
  return null;
}

describe("silence", () => {
  it("stops after speech and a pause, sooner when more sensitive", () => {
    const talk: [number, number][] = [[0.002, 500], [0.1, 1500], [0.002, 5000]];
    expect(run(new SilenceDetector("high"), talk)).toEqual(["done", 3100]);
    expect(run(new SilenceDetector("medium"), talk)).toEqual(["done", 3700]);
    expect(run(new SilenceDetector("low"), talk)).toEqual(["done", 4600]);
    expect(run(new SilenceDetector("off"), talk)).toBeNull();
  });
  it("keeps listening through short pauses", () => {
    expect(run(new SilenceDetector("medium"), [[0.002, 300], [0.1, 600], [0.002, 900], [0.1, 600], [0.002, 900], [0.1, 400]])).toBeNull();
  });
  it("works above the noise of a furnace, also when talking starts at once", () => {
    expect(run(new SilenceDetector("medium"), [[0.03, 500], [0.2, 1500], [0.03, 4000]])).toEqual(["done", 3700]);
    expect(run(new SilenceDetector("medium"), [[0.2, 200], [0.05, 100], [0.2, 1000], [0.03, 4000]])?.[0]).toBe("done");
  });
  it("gives up when nobody speaks, and a tap on the phone is not speech", () => {
    expect(run(new SilenceDetector("medium"), [[0.002, 1000], [0.3, 100], [0.002, 9000]])).toEqual(["nothing", 8050]);
    expect(run(new SilenceDetector("medium"), [[0.05, 9000]])?.[0]).toBe("nothing"); // only noise
  });
});

describe("recording format", () => {
  it("prefers MP4 on Safari and WebM elsewhere", () => {
    expect(pickFormat(() => true, IPHONE)).toBe("audio/mp4");
    expect(pickFormat(() => true, CHROME)).toBe("audio/webm;codecs=opus");
    expect(pickFormat((t) => t === "audio/mp4", CHROME)).toBe("audio/mp4");
    expect(pickFormat(() => false, IPHONE)).toBeUndefined();
  });
});

describe("microphone problems", () => {
  it("are told apart and explained", () => {
    expect(micProblem(new DOMException("", "NotAllowedError"))).toBe("denied");
    expect(micProblem(new DOMException("", "NotFoundError"))).toBe("missing");
    expect(micProblem(new DOMException("", "NotReadableError"))).toBe("in_use");
    expect(micProblem("?")).toBe("failed");
    for (const p of ["denied", "insecure", "missing", "in_use", "unsupported", "failed"] as const) expect(micHelp(p).steps.length).toBeGreaterThan(0);
  });
});

class FakeRecorder {
  static last: FakeRecorder;
  static isTypeSupported = (t: string) => t === "audio/mp4";
  state = "inactive";
  mimeType: string;
  ondataavailable: ((e: { data: Blob }) => void) | null = null;
  onstop: (() => void) | null = null;
  onerror: (() => void) | null = null;
  constructor(_: unknown, o: { mimeType?: string }) { this.mimeType = o.mimeType ?? ""; FakeRecorder.last = this; }
  start() { this.state = "recording"; }
  stop() {
    this.state = "inactive";
    queueMicrotask(() => { this.ondataavailable?.({ data: new Blob(["sound"]) }); this.onstop?.(); });
  }
}

function microphone(getUserMedia?: () => Promise<unknown>) {
  const track = { stop: vi.fn() };
  const ask = vi.fn(getUserMedia ?? (async () => ({ getTracks: () => [track] })));
  vi.stubGlobal("isSecureContext", true);
  vi.stubGlobal("MediaRecorder", FakeRecorder);
  Object.defineProperty(navigator, "mediaDevices", { configurable: true, value: { getUserMedia: ask } });
  const ends: [EndReason, Recording | null][] = [];
  const work = new AbortController();
  const go = () => listen({ sensitivity: "medium", maxSeconds: 30, signal: work.signal, onLevel: () => undefined, onEnd: (why, r) => ends.push([why, r]) });
  return { track, ask, ends, work, go };
}

describe("listening", () => {
  afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

  it("hands over one recording and closes the microphone first", async () => {
    const m = microphone();
    const l = await m.go();
    l.stop();
    l.stop();
    await vi.waitFor(() => expect(m.ends).toHaveLength(1));
    expect(m.ends[0][0]).toBe("stopped");
    expect(m.ends[0][1]?.blob.type).toBe("audio/mp4");
    expect(m.track.stop).toHaveBeenCalled();
  });
  it("throws a cancelled recording away", async () => {
    const m = microphone();
    (await m.go()).cancel();
    await vi.waitFor(() => expect(m.ends).toEqual([["cancelled", null]]));
    expect(m.track.stop).toHaveBeenCalled();
  });
  it("stops when the page goes to the background", async () => {
    const m = microphone();
    await m.go();
    const hidden = vi.spyOn(document, "visibilityState", "get").mockReturnValue("hidden");
    document.dispatchEvent(new Event("visibilitychange"));
    hidden.mockRestore();
    await vi.waitFor(() => expect(m.ends).toEqual([["cancelled", null]]));
    expect(m.track.stop).toHaveBeenCalled();
  });
  it("closes the microphone when permission comes after the screen was closed", async () => {
    const m = microphone();
    const started = m.go();
    m.work.abort();
    await expect(started).rejects.toThrow("Closed");
    expect(m.track.stop).toHaveBeenCalled();
    expect(m.ends).toEqual([]);
  });
  it("never listens longer than the limit", async () => {
    vi.useFakeTimers({ toFake: ["setInterval", "clearInterval", "performance"] });
    const m = microphone();
    await m.go();
    vi.advanceTimersByTime(29_900);
    expect(FakeRecorder.last.state).toBe("recording");
    vi.advanceTimersByTime(300);
    expect(FakeRecorder.last.state).toBe("inactive");
    vi.useRealTimers();
    await vi.waitFor(() => expect(m.ends[0]?.[0]).toBe("time"));
  });
  it("explains a refusal and an insecure address without asking", async () => {
    const m = microphone(async () => { throw new DOMException("", "NotAllowedError"); });
    await expect(m.go()).rejects.toMatchObject({ problem: "denied" });
    vi.stubGlobal("isSecureContext", false);
    await expect(m.go()).rejects.toMatchObject({ problem: "insecure" });
    expect(m.ask).toHaveBeenCalledTimes(1);
  });
});

describe("playing", () => {
  afterEach(() => { vi.restoreAllMocks(); });

  it("says when the browser wants a tap first", async () => {
    URL.createObjectURL = () => "blob:x";
    URL.revokeObjectURL = () => undefined;
    vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => undefined);
    const play = vi.spyOn(HTMLMediaElement.prototype, "play").mockRejectedValueOnce(new DOMException("", "NotAllowedError")).mockResolvedValue();
    const p = new Player(), done = vi.fn();
    expect(await p.play(silentWav(), done)).toBe("blocked");
    expect(await p.play(silentWav(), done)).toBe("playing");
    expect(done).not.toHaveBeenCalled();
    p.stop();
    p.stop();
    expect(done).toHaveBeenCalledTimes(1);
    expect(play).toHaveBeenCalledTimes(2);
  });
});

describe("where answers play", () => {
  const c = { voice: true, playback: "speaker:kitchen", speakers: [{ key: "kitchen", name: "Kitchen Sonos" }] } as ChatReady;
  it("uses this device's choice while it is possible, then the default, then this device", () => {
    expect(playbackFor(c, null)).toBe("speaker:kitchen");
    expect(playbackFor(c, "text")).toBe("text");
    expect(playbackFor(c, "speaker:gone")).toBe("speaker:kitchen");
    expect(playbackFor({ ...c, speakers: [] }, "speaker:kitchen")).toBe("device");
    expect(playbackFor({ ...c, speakers: [], voice: false }, "device")).toBe("text");
  });
});
