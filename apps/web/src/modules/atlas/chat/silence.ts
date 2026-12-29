export type Sensitivity = "off" | "low" | "medium" | "high";

/** How long it must be quiet after speech before listening stops, in milliseconds. */
export const HOLD: Record<Exclude<Sensitivity, "off">, number> = { low: 2600, medium: 1700, high: 1100 };
const SPEECH_NEEDED = 200; // a cough or a tap on the phone is not speech
const NOTHING_AFTER = 8000;
const QUIET = 0.008; // loudness (root mean square, 0 to 1) that is never speech
const ABOVE_NOISE = 2.6;

/**
 * Decides from loudness alone when somebody has finished talking. It learns how noisy the room is (a furnace, the
 * road), so it works in a parked and in a moving RV. Feed it about every 50 ms.
 */
export class SilenceDetector {
  private noise = Infinity;
  private spoken = 0;
  private lastLoud = 0;
  private last: number | null = null;
  private start: number | null = null;

  constructor(private sensitivity: Sensitivity) {}

  /** "done": stop and send. "nothing": nobody said anything. null: keep listening. */
  feed(level: number, now: number): "done" | "nothing" | null {
    this.start ??= now;
    const step = this.last === null ? 0 : Math.min(200, now - this.last);
    this.last = now;
    // The noise level falls at once and rises slowly, so speech itself doesn't count as noise.
    this.noise = level < this.noise ? level : Math.min(level, this.noise * (1 + step / 4000));
    if (level > Math.max(QUIET, this.noise * ABOVE_NOISE)) {
      this.spoken += step;
      this.lastLoud = now;
    }
    if (this.sensitivity === "off") return null;
    if (this.spoken < SPEECH_NEEDED) return now - this.start > NOTHING_AFTER ? "nothing" : null;
    return now - this.lastLoud > HOLD[this.sensitivity] ? "done" : null;
  }
}
