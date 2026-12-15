export type ItemStatus = "needs_action" | "completed";

export interface ShopItem {
  uid: string;
  name: string;
  quantity: string;
  status: ItemStatus;
  group_id: number;
  color: string | null;
  /** Client-only: an optimistic change that Home Assistant has not confirmed yet. */
  pending?: boolean;
}

export interface Category { group_id: number; name: string; color: string | null }

export interface HAState { state: string; live: string }

export interface ListSummary {
  entity_id: string;
  name: string;
  outstanding: number | null;
  available: boolean;
  present: boolean;
  hidden: boolean;
  source: "discovered" | "configured";
  fetched_at?: string | null;
  stale?: boolean;
}

export interface ListsInfo {
  lists: ListSummary[];
  default_list: string | null;
  can_edit: boolean;
  card_items: number;
  ha: HAState;
}

export interface ShopList {
  entity_id: string;
  name: string;
  outstanding: number | null;
  items: ShopItem[];
  loaded: boolean;
  fetched_at: string | null;
  last_error: string | null;
  last_error_at: string | null;
  stale: boolean;
  syncing: boolean;
  categories: Category[];
  can_edit: boolean;
  ha: HAState;
}

export interface Product { name: string; group_id: number; color: string | null; use_count: number }
