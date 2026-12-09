import { useState } from "react";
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

export function sortCards(cards: CardEntry[], layout: Layout): CardEntry[] {
  const pos = (id: string) => {
    const i = layout.order.indexOf(id);
    return i === -1 ? Number.MAX_SAFE_INTEGER : i;
  };
  return [...cards].sort((a, b) => pos(a.id) - pos(b.id) || a.default_order - b.default_order);
}

export function CardGrid({ kiosk = false }: { kiosk?: boolean }) {
  const cards = useDashboardCards();
  const units = useCCSettings().data?.units ?? "imperial";
  if (cards.length === 0) return <p className="muted">No dashboard cards. Turn on Control Center modules under Modules.</p>;
  return (
    <div className={kiosk ? "cc-grid kiosk-grid" : "cc-grid"}>
      {cards.map((c) => {
        const C = CARDS[c.id];
        return <div key={c.id} className={`cc-slot slot-${c.id.replace(/\./g, "-")}`}><C units={units} kiosk={kiosk} /></div>;
      })}
    </div>
  );
}

export function DashboardPage() {
  const [customizing, setCustomizing] = useState(false);
  return (
    <>
      <div className="row cc-toolbar">
        <span className="grow" />
        <button onClick={() => setCustomizing((v) => !v)}>{customizing ? "Done" : "Customize"}</button>
      </div>
      {customizing ? <Customize onDone={() => setCustomizing(false)} /> : <CardGrid />}
    </>
  );
}

function Customize({ onDone }: { onDone: () => void }) {
  const all = useDashboardCards(true);
  const layout = useLayout().data ?? { order: [], hidden: [] };
  const qc = useQueryClient();
  const [order, setOrder] = useState(all.map((c) => c.id));
  const [hidden, setHidden] = useState(new Set(layout.hidden));
  const [error, setError] = useState<string | null>(null);
  const byId = Object.fromEntries(all.map((c) => [c.id, c]));

  const move = (i: number, d: number) => {
    const next = [...order];
    [next[i], next[i + d]] = [next[i + d], next[i]];
    setOrder(next);
  };
  const save = async () => {
    try {
      await put("/api/control-center/layout", { order, hidden: [...hidden] });
      qc.invalidateQueries({ queryKey: ["cc", "layout"] });
      onDone();
    } catch (err) {
      setError(errorMessage(err));
    }
  };
  const reset = async () => {
    await put("/api/control-center/layout", { order: [], hidden: [] });
    qc.invalidateQueries({ queryKey: ["cc", "layout"] });
    onDone();
  };

  return (
    <section className="tile list">
      <p className="muted">Your layout is saved to your account, so each person (and the wall display's account) can arrange it differently.</p>
      {order.filter((id) => byId[id]).map((id, i) => (
        <div key={id} className="list-item row">
          <label className="check grow"><input type="checkbox" checked={!hidden.has(id)} onChange={(e) => {
            const h = new Set(hidden);
            if (e.target.checked) h.delete(id); else h.add(id);
            setHidden(h);
          }} /> {byId[id].title}</label>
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
