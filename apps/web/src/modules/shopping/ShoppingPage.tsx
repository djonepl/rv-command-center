import { useState, type FormEvent } from "react";
import { useControlCenterLiveSync } from "../control_center/data";
import { ago } from "../control_center/format";
import { useNow } from "../tbb_power/cards";
import {
  categoryColor, newRequestId, parseShorthand, splitItems, syncState, useBrowserOnline, useChosenList, useDismiss,
  useProductSearch, useShoppingActions, useShoppingList, useShoppingLists, type SyncState,
} from "./data";
import type { Category, Product, ShopItem, ShopList } from "./types";
import { PageHeader } from "../../core/PageHeader";

const SYNC_LABEL: Record<SyncState, string> = { live: "Synced", syncing: "Syncing…", stale: "Stale", offline: "Offline", loading: "Loading…" };
const SYNC_CLASS: Record<SyncState, string> = { live: "ds-live", syncing: "", stale: "ds-stale", offline: "ds-offline", loading: "" };

export function SyncBadge({ list, busy }: { list: ShopList | undefined; busy: boolean }) {
  const online = useBrowserOnline();
  const now = useNow(15_000);
  const s = syncState(list, busy, online);
  const when = list?.fetched_at ? ` · ${ago(list.fetched_at, now)}` : "";
  const title = !online ? "This device is offline." : list?.last_error ? `Last error: ${list.last_error}` : list?.fetched_at
    ? `Read from Home Assistant ${new Date(list.fetched_at).toLocaleString()}` : undefined;
  return (
    <span className={`badge ds ${SYNC_CLASS[s]}`} title={title} role="status">
      {SYNC_LABEL[s]}{s === "stale" || s === "offline" ? when : ""}{s === "syncing" && <span className="spinner" aria-hidden="true" />}
    </span>
  );
}

function Swatch({ color, size = 14 }: { color: string | null; size?: number }) {
  return <span className="sh-swatch" style={{ width: size, height: size, background: color ?? "transparent", borderColor: color ? "transparent" : "var(--border)" }} aria-hidden="true" />;
}

/** Quick add with Buy Me a Pie autocomplete. "Milk:2" works too. */
function QuickAdd({ list, onAdd }: { list: ShopList; onAdd: (name: string, quantity: string) => void }) {
  const [text, setText] = useState("");
  const [qty, setQty] = useState("");
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(-1);
  const { products, loading } = useProductSearch(text, open);
  const box = useDismiss<HTMLFormElement>(() => setOpen(false));
  const submit = (e?: FormEvent, picked?: Product) => {
    e?.preventDefault();
    const parsed = parseShorthand(picked ? picked.name : text, qty);
    if (!parsed.name) return;
    onAdd(picked ? picked.name : parsed.name, parsed.quantity);
    setText(""); setQty(""); setOpen(false); setActive(-1);
  };
  const choose = (p: Product) => {
    // The suggestion's own spelling is used; a quantity typed after ":" is kept.
    const q = parseShorthand(text).quantity;
    setText(q ? `${p.name}:${q}` : p.name);
    setOpen(false);
    setActive(-1);
  };
  return (
    <form ref={box} className="sh-add" onSubmit={submit}>
      <div className="sh-add-name">
        <input value={text} placeholder="Add an item (Milk:2)" aria-label="Item" autoComplete="off" enterKeyHint="done"
          role="combobox" aria-expanded={open && products.length > 0} aria-controls="sh-suggest"
          onChange={(e) => { setText(e.target.value); setOpen(true); setActive(-1); }}
          onFocus={() => setOpen(true)}
          onKeyDown={(e) => {
            if (!open || !products.length) return;
            if (e.key === "ArrowDown") { e.preventDefault(); setActive((a) => Math.min(products.length - 1, a + 1)); }
            if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(-1, a - 1)); }
            if (e.key === "Enter" && active >= 0) { e.preventDefault(); choose(products[active]); }
          }} />
        {open && text.trim() && (products.length > 0 || loading) && (
          <ul id="sh-suggest" className="sh-suggest tile" role="listbox">
            {products.map((p, i) => (
              <li key={`${p.name}-${p.group_id}`} role="option" aria-selected={i === active}>
                <button type="button" className={i === active ? "active" : ""} onClick={() => choose(p)}>
                  <Swatch color={p.group_id === 0 ? null : p.color ?? categoryColor(list.categories, p.group_id)} />
                  <span className="grow">{p.name}</span>
                </button>
              </li>
            ))}
            {loading && products.length === 0 && <li className="muted small sh-suggest-note">Searching…</li>}
          </ul>
        )}
      </div>
      <input className="sh-add-qty" value={qty} placeholder="Qty" aria-label="Quantity" maxLength={40} onChange={(e) => setQty(e.target.value)} />
      <button className="primary" disabled={!parseShorthand(text).name}>Add</button>
    </form>
  );
}

/** Pick a category colour (Buy Me a Pie's palette and order) and whether to remember it for that product. */
export function CategoryPicker({ categories, value, onPick, onCancel }: {
  categories: Category[]; value: number; onPick: (gid: number, remember: boolean) => void; onCancel: () => void;
}) {
  const [remember, setRemember] = useState(true);
  return (
    <div className="sh-picker">
      <div className="sh-palette" role="radiogroup" aria-label="Category">
        {categories.map((c) => (
          <button key={c.group_id} type="button" role="radio" aria-checked={c.group_id === value}
            className={`sh-color ${c.group_id === value ? "active" : ""} ${c.group_id === 0 ? "sh-none" : ""}`}
            style={c.color && c.group_id !== 0 ? { background: c.color } : undefined}
            title={c.name || (c.group_id === 0 ? "No category" : `Group ${c.group_id}`)}
            aria-label={c.name || (c.group_id === 0 ? "No category" : `Group ${c.group_id}`)}
            onClick={() => onPick(c.group_id, remember)}>
            {c.group_id === 0 ? "∅" : c.group_id === value ? "✓" : ""}
          </button>
        ))}
        {categories.length === 0 && <p className="muted small">The category palette has not loaded from Home Assistant yet.</p>}
      </div>
      <label className="check small"><input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} /> Remember this category for future purchases</label>
      <button type="button" onClick={onCancel}>Cancel</button>
    </div>
  );
}

type Mode = "menu" | "edit" | "category" | "delete";

function ItemMenu({ item, list, actions, onClose }: {
  item: ShopItem; list: ShopList; actions: ReturnType<typeof useShoppingActions>; onClose: () => void;
}) {
  const [mode, setMode] = useState<Mode>("menu");
  const [name, setName] = useState(item.name);
  const [qty, setQty] = useState(item.quantity);
  const ref = useDismiss<HTMLDivElement>(onClose);
  return (
    <div ref={ref} className="sh-menu tile" role="dialog" aria-label={`${item.name} options`}>
      {mode === "menu" && (
        <div className="sh-menu-list">
          <button type="button" onClick={() => setMode("edit")}>Edit name or quantity</button>
          <button type="button" onClick={() => setMode("category")}>Change category</button>
          <button type="button" onClick={() => { actions.setStatus.mutate({ uid: item.uid, status: item.status === "completed" ? "needs_action" : "completed" }); onClose(); }}>
            {item.status === "completed" ? "Put back on the list" : "Mark purchased"}
          </button>
          <button type="button" className="sh-danger" onClick={() => setMode("delete")}>Delete</button>
        </div>
      )}
      {mode === "edit" && (
        <form onSubmit={(e) => {
          e.preventDefault();
          const body: { uid: string; name?: string; quantity?: string } = { uid: item.uid };
          if (name.trim() && name.trim() !== item.name) body.name = name.trim();
          if (qty.trim() !== item.quantity) body.quantity = qty.trim();
          if (body.name !== undefined || body.quantity !== undefined) actions.update.mutate(body);
          onClose();
        }}>
          <label className="field"><span>Name</span><input value={name} maxLength={200} onChange={(e) => setName(e.target.value)} autoFocus /></label>
          <label className="field"><span>Quantity</span><input value={qty} maxLength={40} placeholder="2, 2 lb, 1 gallon" onChange={(e) => setQty(e.target.value)} /></label>
          <div className="row"><button className="primary" disabled={!name.trim()}>Save</button><button type="button" onClick={onClose}>Cancel</button></div>
        </form>
      )}
      {mode === "category" && (
        <CategoryPicker categories={list.categories} value={item.group_id} onCancel={onClose}
          onPick={(gid, remember) => { actions.update.mutate({ uid: item.uid, group_id: gid, remember_category: remember }); onClose(); }} />
      )}
      {mode === "delete" && (
        <div>
          <p>Delete <strong>{item.name}</strong>? It is removed from Buy Me a Pie too. {item.status === "completed" && "Purchased items are kept as history unless you delete them."}</p>
          <div className="row"><button className="danger" onClick={() => { actions.remove.mutate(item.uid); onClose(); }}>Delete</button><button type="button" onClick={onClose}>Cancel</button></div>
        </div>
      )}
    </div>
  );
}

export function ItemRow({ item, list, actions, canEdit, compact = false }: {
  item: ShopItem; list: ShopList; actions: ReturnType<typeof useShoppingActions>; canEdit: boolean; compact?: boolean;
}) {
  const [menu, setMenu] = useState(false);
  const done = item.status === "completed";
  const color = item.group_id === 0 ? null : item.color ?? categoryColor(list.categories, item.group_id);
  const temp = item.uid.startsWith("pending-");
  return (
    <li className={`sh-item ${done ? "sh-done" : ""} ${item.pending ? "sh-pending" : ""} ${compact ? "sh-compact" : ""}`}
      style={{ borderLeftColor: color ?? "transparent" }}>
      <label className="sh-check">
        <input type="checkbox" checked={done} disabled={!canEdit || temp}
          aria-label={done ? `Put ${item.name} back on the list` : `Mark ${item.name} purchased`}
          onChange={() => actions.setStatus.mutate({ uid: item.uid, status: done ? "needs_action" : "completed" })} />
        <span className="sh-name">{item.name}</span>
      </label>
      {item.quantity && <span className="sh-qty">{item.quantity}</span>}
      {canEdit && !temp && !compact && (
        <button type="button" className="sh-more" aria-label={`${item.name} options`} aria-haspopup="dialog" onClick={() => setMenu(!menu)}>⋯</button>
      )}
      {menu && <ItemMenu item={item} list={list} actions={actions} onClose={() => setMenu(false)} />}
    </li>
  );
}

export function ShoppingPage() {
  useControlCenterLiveSync();
  const info = useShoppingLists();
  const [listId, setListId] = useChosenList(info.data);
  const q = useShoppingList(listId);
  const [msg, setMsg] = useState<string | null>(null);
  const actions = useShoppingActions(listId ?? "", (m) => setMsg(m));
  const [showDone, setShowDone] = useState(false);
  const list = q.data;
  const { open, done } = splitItems(list);
  const canEdit = !!list?.can_edit;

  return (
    <section className="sh-page">
      <PageHeader title="Shopping" className="sh-head">
        <SyncBadge list={list} busy={actions.busy || q.isFetching} />
        <button type="button" onClick={() => { setMsg(null); actions.refresh.mutate(); }} disabled={!listId || actions.refresh.isPending}>Refresh</button>
      </PageHeader>
      {info.isLoading ? <p className="muted">Loading…</p> : (info.data?.lists.length ?? 0) === 0 ? (
        <div className="tile"><p>No shopping lists found.</p><p className="muted small">Lists come from Home Assistant's Buy Me a Pie integration (todo entities with a source_list_id). Check that Home Assistant is connected, or add a list under Modules › Shopping lists.</p></div>
      ) : (
        <>
          <div className="sh-lists" role="tablist" aria-label="Lists">
            {info.data!.lists.map((l) => (
              <button key={l.entity_id} type="button" role="tab" aria-selected={l.entity_id === listId}
                className={l.entity_id === listId ? "active" : ""} onClick={() => { setListId(l.entity_id); setMsg(null); }}>
                <span>{l.name}</span>
                <span className="sh-count" aria-label={`${l.outstanding ?? "unknown"} to buy`}>{l.outstanding ?? "?"}</span>
              </button>
            ))}
          </div>
          {msg && <p className="error sh-msg" role="alert">{msg} <button type="button" className="sh-x" aria-label="Dismiss" onClick={() => setMsg(null)}>×</button></p>}
          {list && list.stale && list.loaded && (
            <p className="notice small">Showing the last list read from Home Assistant{list.fetched_at ? ` (${new Date(list.fetched_at).toLocaleString()})` : ""}. {list.last_error ?? "Home Assistant is not connected right now."}</p>
          )}
          {!list ? <p className="muted">{q.isError ? "This list could not be loaded." : "Loading…"}</p> : !list.loaded ? (
            <div className="tile"><p>This list has not been read from Home Assistant yet.</p>{list.last_error && <p className="error small">{list.last_error}</p>}</div>
          ) : (
            <div className="tile sh-tile">
              {canEdit && <QuickAdd list={list} onAdd={(name, quantity) => { setMsg(null); actions.add.mutate({ name, quantity, request_id: newRequestId() }); }} />}
              {open.length === 0 ? <p className="muted sh-empty">Nothing to buy. 🎉</p> : (
                <ul className="sh-items">{open.map((i) => <ItemRow key={i.uid} item={i} list={list} actions={actions} canEdit={canEdit} />)}</ul>
              )}
              {done.length > 0 && (
                <div className="sh-purchased">
                  <button type="button" className="sh-toggle" aria-expanded={showDone} onClick={() => setShowDone(!showDone)}>
                    {showDone ? "▾" : "▸"} Purchased ({done.length})
                  </button>
                  {showDone && <ul className="sh-items">{done.map((i) => <ItemRow key={i.uid} item={i} list={list} actions={actions} canEdit={canEdit} />)}</ul>}
                </div>
              )}
              {!canEdit && <p className="muted small">Your role can view this list but not change it.</p>}
            </div>
          )}
          <p className="muted small">Synced both ways with the Buy Me a Pie apps through Home Assistant. Purchased items stay as history.</p>
        </>
      )}
    </section>
  );
}
