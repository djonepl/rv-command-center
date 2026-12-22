import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { Small } from "./icons";
import { focusEl } from "./remote";
import type { Tone } from "./model";

/** The gold stitching inside a focused leather tile. */
const Stitch = () => <svg className="tv-stitch" aria-hidden="true"><rect /></svg>;

export interface PressProps {
  fid: string;
  children: ReactNode;
  onPress?: () => void;
  className?: string;
  /** Shown dimmed. It keeps the focus and OK explains why, so the focus never disappears. */
  off?: boolean;
  label?: string;
  pressed?: boolean;
  first?: boolean;
  sub?: string;
  stitch?: boolean;
  current?: boolean;
  style?: CSSProperties;
  onFocus?: () => void;
}

/** Every focusable thing on the TV screens is one of these: a native button with a stable name. */
export function Press({ fid, children, onPress, className = "", off, label, pressed, first, sub, stitch, current, style, onFocus }: PressProps) {
  return (
    <button type="button" data-fid={fid} data-sub={sub} data-default={first ? "" : undefined} className={`tv-press ${off ? "tv-off" : ""} ${className}`}
      aria-disabled={off || undefined} aria-label={label} aria-pressed={pressed} aria-current={current ? "page" : undefined} style={style} onFocus={onFocus}
      onClick={onPress}>
      {stitch && <Stitch />}
      {children}
    </button>
  );
}

export function Tile(p: PressProps) {
  return <Press {...p} stitch className={`tv-tile ${p.className ?? ""}`} />;
}

/** A reading the focus can rest on, so pages without controls can be walked with the arrows. OK does nothing here. */
export function Reading({ fid, children, className = "", first, label }: { fid: string; children: ReactNode; className?: string; first?: boolean; label?: string }) {
  return (
    <div role="group" tabIndex={0} data-fid={fid} data-default={first ? "" : undefined} aria-label={label} className={`tv-press tv-tile tv-reading ${className}`}>
      <Stitch />{children}
    </div>
  );
}

/** The same surface for readings that never take the focus. */
export function Panel({ children, className = "", style }: { children: ReactNode; className?: string; style?: CSSProperties }) {
  return <section className={`tv-tile tv-panel ${className}`} style={style}>{children}</section>;
}

export function Toggle({ on, busy }: { on: boolean; busy?: boolean }) {
  return <span className={`tv-toggle ${on ? "on" : ""} ${busy ? "busy" : ""}`} aria-hidden="true"><i /></span>;
}

export const Bar = ({ value, tone = "" }: { value: number | null; tone?: string }) => (
  <span className={`tv-bar ${value === null ? "none" : ""} ${tone}`} aria-hidden="true"><i style={{ width: `${Math.max(0, Math.min(100, value ?? 0))}%` }} /></span>
);

export const Fact = ({ label, value, tone = "normal" }: { label: string; value: ReactNode; tone?: Tone }) => (
  <div className={`tv-fact tv-tone-${tone}`}><span>{label}</span><strong>{value}</strong></div>
);

export function Heading({ title, note, children }: { title: string; note?: ReactNode; children?: ReactNode }) {
  return <header className="tv-heading"><h1>{title}</h1>{note && <span className="tv-note">{note}</span>}<span className="tv-grow" />{children}</header>;
}

export const Empty = ({ children }: { children: ReactNode }) => <div className="tv-empty">{children}</div>;

// ---- pages of tiles ----------------------------------------------------------------------------
const pageOf = new Map<string, number>(); // the page each grid was on, so Back returns to it

/** Tiles in rows and columns. More than fit go on further pages: Right at the edge turns the page. */
export function PagedGrid<T>({ id, items, cols, rows, keyOf, render, className = "" }: {
  id: string; items: T[]; cols: number; rows: number; keyOf: (item: T) => string; render: (item: T, index: number) => ReactNode; className?: string;
}) {
  const per = cols * rows;
  const pages = Math.max(1, Math.ceil(items.length / per));
  const [wanted, setWanted] = useState(() => pageOf.get(id) ?? 0);
  const page = Math.min(wanted, pages - 1);
  const ref = useRef<HTMLDivElement>(null);
  const land = useRef<{ row: number; col: number } | null>(null);
  const turn = (to: number, at: { row: number; col: number } | null) => {
    if (to < 0 || to >= pages) return false;
    land.current = at;
    pageOf.set(id, to);
    setWanted(to);
    return true;
  };
  const turnRef = useRef(turn);
  turnRef.current = turn;
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const onPage = (e: Event) => {
      const { dir, from } = (e as CustomEvent<{ dir: "left" | "right"; from: Element }>).detail;
      const i = Number(from.closest<HTMLElement>("[data-cell]")?.dataset.cell ?? 0);
      const at = { row: Math.floor(i / cols), col: dir === "right" ? 0 : cols - 1 };
      if (turnRef.current(page + (dir === "right" ? 1 : -1), at)) e.preventDefault();
    };
    el.addEventListener("tv-page", onPage);
    return () => el.removeEventListener("tv-page", onPage);
  }, [cols, page]);
  useLayoutEffect(() => {
    const at = land.current;
    land.current = null;
    if (!at || !ref.current) return;
    const cells = [...ref.current.querySelectorAll<HTMLElement>("[data-cell]")];
    const cell = cells[Math.min(at.row * cols + at.col, cells.length - 1)];
    focusEl(cell?.querySelector<HTMLElement>("[data-fid]:not([data-sub])"));
  }, [page, cols]);
  const shown = items.slice(page * per, page * per + per);
  return (
    <div ref={ref} className={`tv-paged ${className}`} data-pager="" data-group={id}>
      <div className="tv-grid" style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))`, gridTemplateRows: `repeat(${rows}, minmax(0, 1fr))` }}>
        {shown.map((item, i) => <div key={keyOf(item)} className="tv-cell" data-cell={i}>{render(item, page * per + i)}</div>)}
      </div>
      {pages > 1 && (
        <div className="tv-pages" aria-label={`Page ${page + 1} of ${pages}`}>
          <button type="button" tabIndex={-1} aria-label="Previous page" disabled={page === 0} onClick={() => turn(page - 1, { row: 0, col: 0 })}><Small name="left" /></button>
          {Array.from({ length: pages }, (_, i) => <i key={i} className={i === page ? "on" : ""} />)}
          <button type="button" tabIndex={-1} aria-label="Next page" disabled={page === pages - 1} onClick={() => turn(page + 1, { row: 0, col: 0 })}><Small name="right" /></button>
        </div>
      )}
    </div>
  );
}

// ---- slider ------------------------------------------------------------------------------------
const SEND_AFTER_MS = 650;
const HOLD_MS = 4_000;

/** Left and Right change the value; it is sent once, after a short pause. `sendKey` resets it (another light). */
export function Slider({ fid, label, value, min, max, step, text, onCommit, off, onOff, wrap = false, track, first }: {
  fid: string; label: string; value: number | null; min: number; max: number; step: number; text: (v: number) => string;
  onCommit: (v: number) => void; off?: boolean; onOff?: () => void; wrap?: boolean; track?: string; first?: boolean;
}) {
  const ref = useRef<HTMLButtonElement>(null);
  const [local, setLocal] = useState<number | null>(null);
  const timers = useRef<{ send?: ReturnType<typeof setTimeout>; hold?: ReturnType<typeof setTimeout> }>({});
  const shown = local ?? value;
  const change = (v: number) => {
    if (off) return onOff?.();
    setLocal(v);
    clearTimeout(timers.current.send);
    clearTimeout(timers.current.hold);
    timers.current.send = setTimeout(() => {
      latest.current.onCommit(v);
      // Keep the chosen value until the server reports it.
      timers.current.hold = setTimeout(() => setLocal(null), HOLD_MS);
    }, SEND_AFTER_MS);
  };
  const adjust = (d: number) => {
    const from = shown ?? min;
    const snapped = d > 0 ? Math.floor(from / step + 1e-6) * step + step : Math.ceil(from / step - 1e-6) * step - step;
    const span = max - min;
    change(wrap ? ((snapped - min + span) % span) + min : Math.max(min, Math.min(max, snapped)));
  };
  const latest = useRef({ adjust, onCommit });
  latest.current = { adjust, onCommit };
  useEffect(() => { if (local !== null && value === local) { clearTimeout(timers.current.hold); setLocal(null); } }, [value, local]);
  useEffect(() => {
    const el = ref.current!;
    const on = (e: Event) => latest.current.adjust((e as CustomEvent<number>).detail);
    el.addEventListener("tv-adjust", on);
    const t = timers.current;
    return () => { el.removeEventListener("tv-adjust", on); clearTimeout(t.send); clearTimeout(t.hold); }; // leaving the screen never sends
  }, []);
  const at = shown === null ? 0 : ((shown - min) / (max - min)) * 100;
  return (
    <button ref={ref} type="button" role="slider" data-fid={fid} data-adjust="" data-default={first ? "" : undefined} className={`tv-press tv-slider ${off ? "tv-off" : ""}`} aria-disabled={off || undefined}
      aria-label={label} aria-valuemin={min} aria-valuemax={max} aria-valuenow={shown ?? undefined} aria-valuetext={shown === null ? "Unknown" : text(shown)}
      onClick={(e) => {
        const bar = ref.current!.querySelector(".tv-slider-track")!.getBoundingClientRect();
        if (e.detail === 0 || e.clientX < bar.left - 8 || e.clientX > bar.right + 8) return; // OK does nothing; a mouse click sets it
        const raw = min + Math.max(0, Math.min(1, (e.clientX - bar.left) / bar.width)) * (max - min);
        change(Math.max(min, Math.min(max, Math.round(raw / step) * step)));
      }}>
      <span className="tv-slider-label">{label}</span>
      <Small name="left" />
      <span className="tv-slider-track" style={track ? { background: track } : undefined}>{!track && <i style={{ width: `${at}%` }} />}{shown !== null && <b style={{ left: `${at}%` }} />}</span>
      <Small name="right" />
      <strong>{shown === null ? "—" : text(shown)}</strong>
    </button>
  );
}

// ---- dialogs -----------------------------------------------------------------------------------
export function DialogFrame({ title, note, children, className = "", onClose }: { title: string; note?: ReactNode; children: ReactNode; className?: string; onClose: () => void }) {
  return (
    <div className="tv-backdrop" onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className={`tv-dialog ${className}`} role="dialog" aria-modal="true" aria-label={title} data-scope="">
        <header className="tv-heading"><h1>{title}</h1>{note && <span className="tv-note">{note}</span>}</header>
        {children}
      </div>
    </div>
  );
}
