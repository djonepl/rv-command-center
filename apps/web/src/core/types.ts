export type Role = "admin" | "adult" | "member" | "viewer";

export interface User {
  id: string;
  username: string;
  display_name: string;
  role: Role;
  is_active: boolean;
  color: string | null;
  version: number;
}

export interface NavEntry {
  id: string;
  label: string;
  path: string;
  icon: string;
  min_role: Role;
}

export interface ModuleInfo {
  id: string;
  name: string;
  version: string;
  description: string;
  is_app: boolean;
  category: string;
  depends_on: string[];
  dependents: string[];
  nav: NavEntry[];
  cards: { id: string; title: string; default_order: number }[];
  has_settings: boolean;
  can_test_connection: boolean;
  enabled: boolean;
  health: string;
  health_detail: string | null;
  health_checked_at: string | null;
}

export const ROLE_RANK: Record<Role, number> = { viewer: 0, member: 1, adult: 2, admin: 3 };
export const atLeast = (role: Role, min: Role) => ROLE_RANK[role] >= ROLE_RANK[min];
