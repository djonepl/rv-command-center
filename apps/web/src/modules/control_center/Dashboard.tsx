import { LeakBanner } from "../smart_devices/cards";
import { useLayoutEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { errorMessage, put } from "../../core/api";
import { useModules } from "../../core/hooks";
import { useIsPhone } from "../../core/phone";
import { FavoriteLightsEditor } from "../compass/MobileLighting";
import { CARDS } from "./cards";
import { useCCSettings, useLayout } from "./data";
import type { Layout } from "./types";
import { columnsFor, pack, type Span } from "./pack";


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
/** "Wide" cards (two columns). Stored as `half` since 0.20, when they meant half the row. */
export const halfCards = (layout: Layout | undefined): string[] => (layout?.half ?? []).filter((id) => !wideCards(layout).includes(id));

export type CardSize = "normal" | "half" | "full";

const GAP = 14;
const KIOSK_GAP = 10;

/**
 * The dashboard: cards packed on a grid of equal columns in the user's order (see pack.ts). Normal
 * cards take one column, Wide cards two, Full cards the whole row. Cards stretch to meet their
 * neighbours, so the board has no ragged holes. On a phone (one column) cards simply stack.
 */
export function CardGrid({ kiosk = false }: { kiosk?: boolean }) {
  const cards = useDashboardCards();
  const layout = useLayout().data;
  const units = useCCSettings().data?.units ?? "imperial";
  const wide = new Set(wideCards(layout));
  const half = new Set(halfCards(layout));
  const gap = kiosk ? KIOSK_GAP : GAP;
  const board = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [heights, setHeights] = useState<Record<string, number>>({});
  const slots = useRef(new Map<string, HTMLDivElement>());

  const minWidth = kiosk ? 290 : 300;
  const cols = width ? columnsFor(width, minWidth, gap, 4) : 1;
  const ids = cards.map((c) => c.id).join(",");

  useLayoutEffect(() => {
    const el = board.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    let frame = 0;
    // Natural heights: drop the stretch for one synchronous reflow, read, put it back (nothing is painted between).
    const measure = () => {
      frame = 0;
      setWidth(el.clientWidth);
      el.classList.add("cc-measuring");
      const next: Record<string, number> = {};
      slots.current.forEach((n, id) => {
        const card = n.firstElementChild as HTMLElement | null;
        next[id] = card ? Math.ceil(card.getBoundingClientRect().height) : 0;
      });
      el.classList.remove("cc-measuring");
      setHeights((prev) => (Object.keys(next).length === Object.keys(prev).length && Object.keys(next).every((k) => prev[k] === next[k]) ? prev : next));
    };
    const soon = () => { if (!frame) frame = requestAnimationFrame(measure); };
    const ro = new ResizeObserver(soon);
    ro.observe(el);
    slots.current.forEach((n) => { ro.observe(n); if (n.firstElementChild) ro.observe(n.firstElementChild); });
    // Content that shrinks inside a stretched card does not resize it, so watch the content itself too.
    const mo = new MutationObserver(soon);
    mo.observe(el, { childList: true, subtree: true, characterData: true });
    el.addEventListener("load", soon, true); // images
    measure();
    return () => { ro.disconnect(); mo.disconnect(); el.removeEventListener("load", soon, true); cancelAnimationFrame(frame); };
  }, [ids, kiosk]);

  if (cards.length === 0) return <p className="muted">No dashboard cards. Turn on Control Center modules under Modules.</p>;

  const spanOf = (id: string): Span => (wide.has(id) ? "full" : half.has(id) ? 2 : 1);
  const packed = cols > 1 ? pack(cards.map((c) => ({ id: c.id, span: spanOf(c.id), height: heights[c.id] ?? 280 })), cols, gap) : null;
  const where = new Map(packed?.items.map((p) => [p.id, p]) ?? []);
  const unit = cols > 1 ? (width - gap * (cols - 1)) / cols : 0;

  return (
    <>
    <LeakBanner kiosk={kiosk} />
    <div ref={board} className={`cc-board ${kiosk ? "cc-board-kiosk" : ""} ${packed ? "cc-packed" : "cc-stack"}`}
      style={packed ? { height: packed.height } : { gap }}>
      {cards.map((c) => {
        const p = where.get(c.id);
        let style: React.CSSProperties | undefined;
        if (packed) {
          if (p) {
            // Columns of a spread band are wider than the board's: compute from the band's own column count.
            const u = p.cols === cols ? unit : (width - gap * (p.cols - 1)) / p.cols;
            style = { left: p.col * (u + gap), width: p.span * u + (p.span - 1) * gap, top: p.top, height: p.height };
          } else style = { left: 0, top: 0, width: unit, visibility: "hidden" }; // nothing to show, or not measured yet
        }
        const C = CARDS[c.id];
        return (
          <div key={c.id} style={style} className={`cc-slot slot-${c.id.replace(/\./g, "-")}`}
            ref={(n) => { if (n) slots.current.set(c.id, n); else slots.current.delete(c.id); }}>
            <C units={units} kiosk={kiosk} />
          </div>
        );
      })}
    </div>
    </>
  );
}

export function DashboardPage() {
  // The Customize button lives in the Control Center header and sets ?customize=1.
  const [params, setParams] = useSearchParams();
  const customizing = params.get("customize") === "1";
  // Customize copies the saved layout into its own state once, so wait until it has loaded.
  const layoutQ = useLayout();
  const modulesQ = useModules();
  const phone = useIsPhone();
  const hasLighting = !!modulesQ.data?.some((m) => m.enabled && m.cards.some((c) => c.id === "compass.lighting"));
  const ready = layoutQ.isSuccess && modulesQ.isSuccess;
  if (customizing && !ready) return <p className="muted">Loading…</p>;
  if (!customizing) return <CardGrid />;
  return <>{phone && hasLighting && <FavoriteLightsEditor />}<Customize onDone={() => setParams({})} /></>;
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
        Width: Normal is one column, Wide is two columns, Full takes the whole row. Cards are packed in this order and stretch to meet their neighbours, so there are no gaps.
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
                title={k === "normal" ? "One column, like most cards" : k === "half" ? "Two columns side by side" : "Stretch across the whole row"}
                onClick={() => setSize({ ...size, [id]: k })}>{k === "normal" ? "Normal" : k === "half" ? "Wide" : "Full"}</button>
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
