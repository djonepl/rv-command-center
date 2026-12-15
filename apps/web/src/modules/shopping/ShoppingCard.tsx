import { useState } from "react";
import { Link } from "react-router-dom";
import type { CardProps } from "../control_center/cards";
import { splitItems, useShoppingActions, useShoppingList, useShoppingLists } from "./data";
import { ItemRow, SyncBadge } from "./ShoppingPage";

/** Dashboard: the default list's items still to buy, tap to check off. */
export function ShoppingCard({ kiosk }: CardProps) {
  const info = useShoppingLists();
  const id = info.data?.default_list ?? null;
  const q = useShoppingList(id);
  const [msg, setMsg] = useState<string | null>(null);
  const actions = useShoppingActions(id ?? "", setMsg);
  const list = q.data;
  const { open } = splitItems(list);
  const max = info.data?.card_items ?? 8;
  const name = list?.name ?? info.data?.lists.find((l) => l.entity_id === id)?.name ?? "Shopping";
  return (
    <section className="tile cc-card sh-card">
      <header className="cc-card-head">
        <h3><Link to="/shopping">{name.toUpperCase()}</Link></h3>
        {list && (list.stale || list.syncing) ? <SyncBadge list={list} busy={actions.busy} /> : <Link to="/shopping" className="cc-more" aria-label="Open shopping lists">›</Link>}
      </header>
      {info.isLoading || (id && !list) ? <p className="muted cc-empty">Loading…</p> : !id ? <p className="muted cc-empty">No shopping lists found.</p> : !list!.loaded ? (
        <p className="muted cc-empty">Not read from Home Assistant yet.</p>
      ) : (
        <>
          <div className="row"><span className="cc-big">{open.length}</span><span className="muted grow">to buy</span></div>
          {open.length > 0 && max > 0 && (
            <ul className="sh-items sh-card-items">
              {open.slice(0, max).map((i) => <ItemRow key={i.uid} item={i} list={list!} actions={actions} canEdit={list!.can_edit} compact />)}
            </ul>
          )}
          {open.length > max && <p className="muted small"><Link to="/shopping">+{open.length - max} more</Link></p>}
          {msg && <p className="small error">{msg}</p>}
          {!kiosk && <p className="small"><Link to="/shopping">Add items</Link></p>}
        </>
      )}
    </section>
  );
}
