import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError, errorMessage, patch, post } from "../../core/api";
import type { Category, ItemStatus, ListsInfo, Product, ShopItem, ShopList } from "./types";

// Buy Me a Pie's own group order (group 0 = uncategorized, last). Used only when the palette has not loaded.
export const GROUP_ORDER = [7, 6, 5, 4, 3, 2, 1, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 0];

// Under ["shopping"] so the live sync refreshes them when Home Assistant reports a change.
export const useShoppingLists = (enabled = true) =>
  useQuery<ListsInfo>({ queryKey: ["shopping", "lists"], queryFn: () => api("/api/shopping/lists"), refetchInterval: 60_000, enabled });

export const useShoppingList = (entityId: string | null | undefined) =>
  useQuery<ShopList>({
    queryKey: ["shopping", "list", entityId],
    queryFn: () => api(`/api/shopping/lists/${encodeURIComponent(entityId!)}`),
    enabled: !!entityId, refetchInterval: 60_000, placeholderData: (p) => (p?.entity_id === entityId ? p : undefined),
  });

/** "Milk:2" -> {name: "Milk", quantity: "2"}. A quantity typed separately wins. */
export function parseShorthand(text: string, quantity = ""): { name: string; quantity: string } {
  const t = text.trim();
  const q = quantity.trim();
  if (q) return { name: t, quantity: q };
  const i = t.lastIndexOf(":");
  if (i > 0 && i < t.length - 1) return { name: t.slice(0, i).trim(), quantity: t.slice(i + 1).trim() };
  return { name: t.replace(/:$/, "").trim(), quantity: "" };
}

/** Category rank: the palette's order (Buy Me a Pie's), group 0 last. */
export function rankOf(categories: Category[]): (gid: number) => number {
  const order = categories.length ? categories.map((c) => c.group_id) : GROUP_ORDER;
  const rank = new Map(order.map((g, i) => [g, i]));
  return (gid) => (gid === 0 ? 10_000 : rank.get(gid) ?? 5_000 + gid);
}

/** Items to buy grouped by category in Buy Me a Pie's order, A–Z inside each group. */
export function sortItems(items: ShopItem[], categories: Category[]): ShopItem[] {
  const rank = rankOf(categories);
  return [...items].sort((a, b) => rank(a.group_id) - rank(b.group_id) || a.name.localeCompare(b.name, undefined, { sensitivity: "base" }) || a.uid.localeCompare(b.uid));
}

export function splitItems(list: ShopList | undefined): { open: ShopItem[]; done: ShopItem[] } {
  const items = sortItems(list?.items ?? [], list?.categories ?? []);
  return { open: items.filter((i) => i.status === "needs_action"), done: items.filter((i) => i.status === "completed") };
}

export function categoryColor(categories: Category[], gid: number): string | null {
  if (gid === 0) return null;
  return categories.find((c) => c.group_id === gid)?.color ?? null;
}

export type SyncState = "live" | "syncing" | "stale" | "offline" | "loading";

/** One word for the sync indicator. */
export function syncState(list: ShopList | undefined, busy: boolean, browserOnline: boolean): SyncState {
  if (!browserOnline) return "offline";
  if (!list) return "loading";
  if (busy || list.syncing) return "syncing";
  if (["error", "disabled", "not_set_up"].includes(list.ha.state)) return list.loaded ? "stale" : "offline";
  if (list.stale) return "stale";
  return "live";
}

type ListKey = ["shopping", "list", string];

/** Writes: the screen changes at once; Home Assistant's re-read list then replaces it (or the error explains). */
export function useShoppingActions(entityId: string, onError: (msg: string) => void) {
  const qc = useQueryClient();
  const key: ListKey = ["shopping", "list", entityId];
  const url = `/api/shopping/lists/${encodeURIComponent(entityId)}`;
  const edit = (fn: (items: ShopItem[]) => ShopItem[]) => {
    qc.setQueryData<ShopList>(key, (old) => old && { ...old, items: fn(old.items) });
  };
  const settle = (list?: ShopList) => {
    if (list) qc.setQueryData(key, list);
    qc.invalidateQueries({ queryKey: ["shopping", "lists"] });
  };
  const fail = (err: unknown) => {
    // The server sends the re-read list with its error: show what Home Assistant really has.
    const list = err instanceof ApiError ? (err.detail.list as ShopList | undefined) : undefined;
    if (list) qc.setQueryData(key, list);
    else qc.invalidateQueries({ queryKey: key });
    onError(errorMessage(err));
  };
  const start = async () => { await qc.cancelQueries({ queryKey: key }); };

  const add = useMutation({
    mutationFn: (v: { name: string; quantity: string; group_id?: number; remember_category?: boolean; request_id: string }) =>
      post<{ list: ShopList }>(`${url}/items`, v),
    onMutate: async (v) => {
      await start();
      edit((items) => [...items, { uid: `pending-${v.request_id}`, name: v.name, quantity: v.quantity, status: "needs_action", group_id: v.group_id ?? 0, color: null, pending: true }]);
    },
    onSuccess: (r) => settle(r.list),
    onError: fail,
  });
  const setStatus = useMutation({
    mutationFn: ({ uid, status }: { uid: string; status: ItemStatus }) => patch<{ list: ShopList }>(`${url}/items/${encodeURIComponent(uid)}`, { status }),
    onMutate: async ({ uid, status }) => {
      await start();
      edit((items) => items.map((i) => (i.uid === uid ? { ...i, status, pending: true } : i)));
    },
    onSuccess: (r) => settle(r.list),
    onError: fail,
  });
  const update = useMutation({
    mutationFn: ({ uid, ...body }: { uid: string; name?: string; quantity?: string; group_id?: number; remember_category?: boolean }) =>
      patch<{ list: ShopList }>(`${url}/items/${encodeURIComponent(uid)}`, body),
    onMutate: async ({ uid, name, quantity, group_id }) => {
      await start();
      const cats = qc.getQueryData<ShopList>(key)?.categories ?? [];
      edit((items) => items.map((i) => (i.uid !== uid ? i : {
        ...i, pending: true, name: name ?? i.name, quantity: quantity ?? i.quantity,
        ...(group_id !== undefined ? { group_id, color: categoryColor(cats, group_id) } : {}),
      })));
    },
    onSuccess: (r) => settle(r.list),
    onError: fail,
  });
  const remove = useMutation({
    mutationFn: (uid: string) => api<{ list: ShopList }>(`${url}/items/${encodeURIComponent(uid)}`, { method: "DELETE" }),
    onMutate: async (uid) => {
      await start();
      edit((items) => items.filter((i) => i.uid !== uid));
    },
    onSuccess: (r) => settle(r.list),
    onError: fail,
  });
  const refresh = useMutation({
    mutationFn: () => post<ShopList>(`${url}/refresh`),
    onSuccess: (list) => settle(list),
    onError: (err) => { qc.invalidateQueries({ queryKey: key }); onError(errorMessage(err)); },
  });
  const busy = add.isPending || setStatus.isPending || update.isPending || remove.isPending || refresh.isPending;
  return { add, setStatus, update, remove, refresh, busy };
}

/** Product suggestions for what is typed, 250 ms after typing stops. Never blocks adding a new product. */
export function useProductSearch(text: string, enabled = true): { products: Product[]; loading: boolean } {
  const [debounced, setDebounced] = useState("");
  useEffect(() => {
    const t = setTimeout(() => setDebounced(parseShorthand(text).name), 250);
    return () => clearTimeout(t);
  }, [text]);
  const q = useQuery<{ available: boolean; products: Product[] }>({
    queryKey: ["shopping-products", debounced.toLowerCase()],
    queryFn: ({ signal }) => api(`/api/shopping/products?q=${encodeURIComponent(debounced)}&limit=8`, { signal }),
    enabled: enabled && debounced.length >= 1, staleTime: 60_000,
  });
  return { products: debounced ? q.data?.products ?? [] : [], loading: q.isFetching };
}

/** Whether the browser itself is online (the tablet may lose Wi-Fi). */
export function useBrowserOnline(): boolean {
  const [online, setOnline] = useState(() => navigator.onLine);
  useEffect(() => {
    const on = () => setOnline(true);
    const off = () => setOnline(false);
    window.addEventListener("online", on);
    window.addEventListener("offline", off);
    return () => { window.removeEventListener("online", on); window.removeEventListener("offline", off); };
  }, []);
  return online;
}

/** The list chosen on this device, falling back to the configured default. */
export function useChosenList(info: ListsInfo | undefined): [string | null, (id: string) => void] {
  const [chosen, setChosen] = useState<string | null>(() => localStorage.getItem("rvcc.shopping.list"));
  const ids = info?.lists.map((l) => l.entity_id) ?? [];
  const current = chosen && ids.includes(chosen) ? chosen : info?.default_list ?? ids[0] ?? null;
  const set = (id: string) => { localStorage.setItem("rvcc.shopping.list", id); setChosen(id); };
  return [current, set];
}

export const newRequestId = () => (globalThis.crypto?.randomUUID?.() ?? `${Date.now()}-${Math.random().toString(36).slice(2)}`);

/** Close a popover when tapping elsewhere or pressing Escape. */
export function useDismiss<T extends HTMLElement>(onClose: () => void) {
  const ref = useRef<T>(null);
  useEffect(() => {
    const away = (e: PointerEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) onClose(); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("pointerdown", away); document.removeEventListener("keydown", esc); };
  }, [onClose]);
  return ref;
}
