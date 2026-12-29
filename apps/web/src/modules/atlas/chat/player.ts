import { audioSession } from "./recorder";

/** 0.05 seconds of silence. Playing it during a tap lets Safari play the answer a few seconds later. */
export function silentWav(): Blob {
  const samples = 400, b = new DataView(new ArrayBuffer(44 + samples * 2));
  const word = (at: number, s: string) => [...s].forEach((c, i) => b.setUint8(at + i, c.charCodeAt(0)));
  word(0, "RIFF"); b.setUint32(4, 36 + samples * 2, true); word(8, "WAVEfmt "); b.setUint32(16, 16, true); b.setUint16(20, 1, true);
  b.setUint16(22, 1, true); b.setUint32(24, 8000, true); b.setUint32(28, 16000, true); b.setUint16(32, 2, true); b.setUint16(34, 16, true);
  word(36, "data"); b.setUint32(40, samples * 2, true);
  return new Blob([b.buffer], { type: "audio/wav" });
}

/** Plays answers on this device, with one audio element for the whole visit, because Safari's permission belongs to it. */
export class Player {
  private el: HTMLAudioElement | null = null;
  private url: string | null = null;
  private onDone: (() => void) | null = null;
  private unlocked = false;

  private element(): HTMLAudioElement {
    if (!this.el) {
      this.el = new Audio();
      this.el.setAttribute("playsinline", "");
      this.el.addEventListener("ended", () => this.done());
      this.el.addEventListener("error", () => this.done());
      this.el.addEventListener("pause", () => { if (this.el?.paused && !this.el.ended) this.done(); }); // paused by the phone, a call for example
    }
    return this.el;
  }

  private done() {
    const f = this.onDone;
    this.onDone = null;
    if (f) { audioSession("auto"); f(); }
  }

  private load(blob: Blob) {
    const el = this.element();
    if (this.url) URL.revokeObjectURL(this.url);
    this.url = URL.createObjectURL(blob);
    el.src = this.url;
    return el;
  }

  /** Call during a tap. */
  unlock(): void {
    if (this.unlocked || this.onDone) return;
    this.load(silentWav()).play().then(() => { this.unlocked = true; }, () => undefined);
  }

  /** "blocked": the browser wants a tap first. onDone is called when it ends or is stopped. */
  async play(blob: Blob, onDone: () => void): Promise<"playing" | "blocked" | "failed"> {
    this.stop();
    audioSession("playback");
    const el = this.load(blob);
    this.onDone = onDone;
    try {
      await el.play();
      return "playing";
    } catch (err) {
      this.onDone = null;
      audioSession("auto");
      return err instanceof DOMException && err.name === "NotAllowedError" ? "blocked" : "failed";
    }
  }

  stop(): void {
    this.el?.pause();
    this.done();
  }
}

export const player = new Player();
