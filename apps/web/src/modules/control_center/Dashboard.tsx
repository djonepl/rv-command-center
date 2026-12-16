import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { useSearchParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { errorMessage, put } from "../../core/api";
import { useModules } from "../../core/hooks";
import { CARDS } from "./cards";
import { useCCSettings, useLayout } from "./data";
import type { Layout } from "./types";


export interface CardEntry { id: string; title: string; default_order: number }

/** Cards offered by enabled modules, in the user's order, without hidden ones unless asked. */
export function useDashboardCards(includeHidden = false): CardEntry[] {
  const modules = useModules().data ?? [];
  const layout = useLayout().data ?? { order: [], hidden: [] };
  const offered = modules.filter((m) => m.enabled).flatMap((m) => m.cards).filter((c) => c.id in CARDS);
  return sortCards(offered, layout).filter((c) => includeHidden || !layout.hidden.includes(c.id));
}

/**
 * User order first. A card the user has not placed yet (a newly added module card) goes right after
 * the placed card that comes before it by default order, so it lands next to related cards
 * (an inverter card next to the solar card) instead of at the very end.
 */
export function sortCards(cards: CardEntry[], layout: Layout): CardEntry[] {
  const placed = cards.filter((c) => layout.order.includes(c.id));
  const pos = (c: CardEntry): number => {
    const i = layout.order.indexOf(c.id);
    if (i !== -1) return i;
    if (placed.length === 0) return Number.MAX_SAFE_INTEGER;
    const before = placed.filter((p) => p.default_order <= c.default_order).sort((x, y) => y.default_order - x.default_order)[0];
    return before ? layout.order.indexOf(before.id) + 0.5 : -0.5;
  };
  return [...cards].sort((a, b) => pos(a) - pos(b) || a.default_order - b.default_order);
}

/** Cards that span the whole row unless the user changes it: wide pictures read badly in a narrow column. */
export const DEFAULT_WIDE = ["compass.floorplan"];

export const wideCards = (layout: Layout | undefined): string[] => layout?.wide ?? DEFAULT_WIDE;
export const halfCards = (layout: Layout | undefined): string[] => (layout?.half ?? []).filter((id) => !wideCards(layout).includes(id));

export type CardSize = "normal" | "half" | "full";

/**
 * Cards in columns with no gaps (masonry). Cards keep the user's order across the rows: each card
 * goes to the column that is currently shortest, measured from the rendered heights. A full-width
 * card ends the columns above it and takes a row of its own; the cards after it start new columns.
 * Half-width cards next to each other in the order share rows two by two.
 */
export function CardGrid({ kiosk = false }: { kiosk?: boolean }) {
  const cards = useDashboardCards();
  const layout = useLayout().data;
  const wide = new Set(wideCards(layout));
  const half = new Set(halfCards(layout));
  const units = useCCSettings().data?.units ?? "imperial";
  const board = useRef<HTMLDivElement>(null);
  const minWidth = kiosk ? 280 : 320;
  const cols = useColumns(board, minWidth, kiosk);
  if (cards.length === 0) return <p className="muted">No dashboard cards. Turn on Control Center modules under Modules.</p>;
  const segments = splitRows(cards.map((c) => c.id), wide, cols, half).map((seg) => ({
    kind: seg.kind,
    items: seg.ids.map((id) => {
      const C = CARDS[id];
      return { id, node: <C units={units} kiosk={kiosk} /> };
    }),
  }));
  return (
    <div className="cc-board" ref={board}>
      {segments.map((seg) => seg.kind === "wide" ? (
        <div key={seg.items[0].id} className={`cc-wide slot-${seg.items[0].id.replace(/\./g, "-")}`}>{seg.items[0].node}</div>
      ) : seg.kind === "half" ? (
        <div key={seg.items[0].id} className={`cc-half${cols < 2 ? " one" : ""}`}>
          {seg.items.map((it) => <div key={it.id} className={`cc-slot slot-${it.id.replace(/\./g, "-")}`}>{it.node}</div>)}
        </div>
      ) : (
        <Masonry key={seg.items[0].id} kiosk={kiosk} minWidth={minWidth} items={seg.items} />
      ))}
    </div>
  );
}

const GAP = 14;

function columnsFor(width: number, minWidth: number, kiosk: boolean): number {
  return Math.max(1, Math.min(kiosk && window.innerWidth >= 1000 ? 4 : 6, Math.floor((width + GAP) / (minWidth + GAP))));
}

function useColumns(ref: React.RefObject<HTMLDivElement | null>, minWidth: number, kiosk: boolean): number {
  const [cols, setCols] = useState(3);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const fit = () => setCols(columnsFor(el.clientWidth, minWidth, kiosk));
    const ro = new ResizeObserver(fit);
    ro.observe(el);
    fit();
    return () => ro.disconnect();
  }, [ref, minWidth, kiosk]);
  return cols;
}

export type Segment = { kind: "cols" | "wide" | "half"; ids: string[] };

/**
 * Splits the card order into runs of column cards, full-width cards and half-width cards, exactly
 * in the user's order: a full-width card ends the run above it, so two full-width cards in a row
 * stay together. Half-width cards next to each other in the order form one run (two per row).
 */
export function splitRows(ids: string[], wide: Set<string>, _cols: number, half: Set<string> = new Set()): Segment[] {
  const out: Segment[] = [];
  for (const id of ids) {
    const kind: Segment["kind"] = wide.has(id) ? "wide" : half.has(id) ? "half" : "cols";
    const last = out[out.length - 1];
    if (kind !== "wide" && last?.kind === kind) last.ids.push(id);
    else out.push({ kind, ids: [id] });
  }
  return out;
}

function Masonry({ items, minWidth, kiosk }: { items: { id: string; node: ReactNode }[]; minWidth: number; kiosk: boolean }) {
  const box = useRef<HTMLDivElement>(null);
  const [cols, setCols] = useState(3);
  const [heights, setHeights] = useState<Record<string, number>>({});
  const slots = useRef(new Map<string, HTMLDivElement>());
  const observer = useRef<ResizeObserver | null>(null);

  useLayoutEffect(() => {
    const el = box.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const fit = () => setCols(columnsFor(el.clientWidth, minWidth, kiosk));
    const measure = () => {
      fit();
      const next: Record<string, number> = {};
      slots.current.forEach((n, id) => { next[id] = Math.round(n.getBoundingClientRect().height); });
      setHeights((prev) => (Object.keys(next).length !== Object.keys(prev).length || Object.keys(next).some((k) => prev[k] !== next[k]) ? next : prev));
    };
    const ro = new ResizeObserver(measure);
    observer.current = ro;
    ro.observe(el);
    slots.current.forEach((n) => ro.observe(n));
    measure();
    return () => { ro.disconnect(); observer.current = null; };
  }, [minWidth, kiosk]);

  const slotRef = (id: string) => (n: HTMLDivElement | null) => {
    const old = slots.current.get(id);
    if (old && old !== n) observer.current?.unobserve(old);
    if (n) {
      slots.current.set(id, n);
      observer.current?.observe(n);
    } else slots.current.delete(id);
  };

  // Shortest-column placement in order; unknown heights count as an average card.
  const columns: { id: string; node: ReactNode }[][] = Array.from({ length: cols }, () => []);
  const total = Array(cols).fill(0);
  for (const it of items) {
    const i = total.indexOf(Math.min(...total));
    columns[i].push(it);
    total[i] += (heights[it.id] ?? 300) + GAP;
  }
  return (
    <div ref={box} className={kiosk ? "cc-grid kiosk-grid" : "cc-grid"} style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))` }}>
      {columns.map((col, i) => (
        <div key={i} className="cc-col">
          {col.map((it) => (
            <div key={it.id} className={`cc-slot slot-${it.id.replace(/\./g, "-")}`}
              ref={slotRef(it.id)}>
              {it.node}
            </div>
          ))}
        </div>
      ))}
    </div>
  );
}

export function DashboardPage() {
  // The Customize button lives in the Control Center header and sets ?customize=1.
  const [params, setParams] = useSearchParams();
  const customizing = params.get("customize") === "1";
  // Customize copies the saved layout into its own state once, so wait until it has loaded.
  const layoutQ = useLayout();
  const modulesQ = useModules();
  const ready = layoutQ.isSuccess && modulesQ.isSuccess;
  if (customizing && !ready) return <p className="muted">Loading…</p>;
  return customizing ? <Customize onDone={() => setParams({})} /> : <CardGrid />;
}

function Customize({ onDone }: { onDone: () => void }) {
  const all = useDashboardCards(true);
  const layout = useLayout().data ?? { order: [], hidden: [] };
  const qc = useQueryClient();
  const [order, setOrder] = useState(all.map((c) => c.id));
  const [hidden, setHidden] = useState(new Set(layout.hidden));
  const [size, setSize] = useState<Record<string, CardSize>>(() => {
    const w = wideCards(layout);
    const h = halfCards(layout);
    return Object.fromEntries(all.map((c) => [c.id, w.includes(c.id) ? "full" : h.includes(c.id) ? "half" : "normal"]));
  });
  const [error, setError] = useState<string | null>(null);
  const byId = Object.fromEntries(all.map((c) => [c.id, c]));

  const move = (i: number, d: number) => {
    const next = [...order];
    [next[i], next[i + d]] = [next[i + d], next[i]];
    setOrder(next);
  };
  const save = async () => {
    try {
      const by = (k: CardSize) => order.filter((id) => (size[id] ?? "normal") === k);
      await put("/api/control-center/layout", { order, hidden: [...hidden], wide: by("full"), half: by("half") });
      qc.invalidateQueries({ queryKey: ["cc", "layout"] });
      onDone();
    } catch (err) {
      setError(errorMessage(err));
    }
  };
  const reset = async () => {
    await put("/api/control-center/layout", { order: [], hidden: [], wide: null, half: null });
    qc.invalidateQueries({ queryKey: ["cc", "layout"] });
    onDone();
  };

  return (
    <section className="tile list">
      <p className="muted">
        Untick a card to hide it from this dashboard (the module keeps running, and its page stays in the menu).
        Your layout is saved to your account, so each person, and the wall display's account, can arrange it differently.
        Width: Normal is one column, Half shares a row with the next Half card, Full takes the whole row. Cards follow this order exactly.
      </p>
      {order.filter((id) => byId[id]).map((id, i) => (
        <div key={id} className={`list-item row cz-row ${hidden.has(id) ? "cz-hidden" : ""}`}>
          <label className="check grow"><input type="checkbox" checked={!hidden.has(id)} onChange={(e) => {
            const h = new Set(hidden);
            if (e.target.checked) h.delete(id); else h.add(id);
            setHidden(h);
          }} /> {byId[id].title}{hidden.has(id) && <span className="muted small"> · hidden</span>}</label>
          <div className="cz-size" role="group" aria-label={`${byId[id].title} width`}>
            {(["normal", "half", "full"] as const).map((k) => (
              <button key={k} type="button" disabled={hidden.has(id)} aria-pressed={(size[id] ?? "normal") === k}
                className={(size[id] ?? "normal") === k ? "on" : ""}
                title={k === "normal" ? "One column, like most cards" : k === "half" ? "Half the row: two half-width cards in a row share it" : "Stretch across the whole row"}
                onClick={() => setSize({ ...size, [id]: k })}>{k === "normal" ? "Normal" : k === "half" ? "Half" : "Full"}</button>
            ))}
          </div>
          <button aria-label={`Move ${byId[id].title} up`} disabled={i === 0} onClick={() => move(i, -1)}>↑</button>
          <button aria-label={`Move ${byId[id].title} down`} disabled={i === order.length - 1} onClick={() => move(i, 1)}>↓</button>
        </div>
      ))}
      {error && <p className="error">{error}</p>}
      <div className="row list-item">
        <button className="primary" onClick={save}>Save layout</button>
        <button onClick={reset}>Reset to default</button>
      </div>
    </section>
  );
}
