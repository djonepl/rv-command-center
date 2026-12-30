/**
 * A finger on a button, told to the server again and again. The server stops the motor when it hears nothing for `lease_seconds`,
 * so everything here may fail: closing the page, losing the network or a crash all end the movement.
 */
export interface HoldCalls {
  start: (press: string) => Promise<unknown>;
  renew: (press: string, seq: number) => Promise<unknown>;
  release: (press: string) => Promise<unknown>;
  /** Not held any more. `error` when the server or the network ended it and not the finger. */
  ended: (error: unknown) => void;
}
export const RENEW_MS = 300;

export function createHold(c: HoldCalls, newId: () => string = randomId) {
  let press: string | null = null;
  const pause = () => new Promise((r) => setTimeout(r, RENEW_MS));
  /** At once, without waiting for a start that is still on its way: the server knows a press by its id, and never starts one that was released. */
  function up(error: unknown = null) {
    if (press === null) return;
    const id = press;
    press = null;
    c.release(id).catch(() => undefined); // the silence says the same
    c.ended(error);
  }
  async function down() {
    if (press !== null) return;
    const id = (press = newId());
    try {
      await c.start(id);
      for (let seq = 1; press === id; seq++) {
        await c.renew(id, seq);
        await pause();
      }
    } catch (e) {
      if (press === id) up(e);
    }
  }
  return { down, up, get held() { return press !== null; } };
}

/** crypto.randomUUID exists only on https and localhost, and RVCC is also opened by its address in the RV's network. */
export function randomId(): string {
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const h = [...b].map((x) => x.toString(16).padStart(2, "0")).join("");
  return `${h.slice(0, 8)}-${h.slice(8, 12)}-${h.slice(12, 16)}-${h.slice(16, 20)}-${h.slice(20)}`;
}
