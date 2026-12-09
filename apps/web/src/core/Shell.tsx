import { NavLink, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { post } from "./api";
import { useModules, useSystemInfo } from "./hooks";
import { Icon } from "./Icon";
import { useRealtime } from "./realtime";
import { atLeast, type ModuleInfo, type User } from "./types";
import { modulePages } from "../modules";
import { Kiosk, useKioskReturn } from "../modules/control_center/Kiosk";
import { ModulesPage } from "../pages/ModulesPage";
import { UsersPage } from "../pages/UsersPage";
import { AccountPage, AuditPage } from "../pages/AccountPages";
import type { Theme } from "./theme";

interface NavItem { id: string; label: string; path: string; icon: string }

function navFor(user: User, modules: ModuleInfo[]): NavItem[] {
  const fromModules = modules
    .filter((m) => m.enabled)
    .sort((a, b) => Number(b.is_app) - Number(a.is_app))
    .flatMap((m) => m.nav.filter((n) => atLeast(user.role, n.min_role)));
  const settings: NavItem[] = atLeast(user.role, "admin")
    ? [
        { id: "modules", label: "Modules", path: "/settings/modules", icon: "modules" },
        { id: "users", label: "Users", path: "/settings/users", icon: "users" },
        { id: "audit", label: "Audit", path: "/settings/audit", icon: "audit" },
      ]
    : [];
  return [...fromModules, ...settings, { id: "account", label: "Account", path: "/settings/account", icon: "account" }];
}

function ConnectionBadge() {
  const { connection, lastContact } = useRealtime();
  const label = connection === "online" ? "Connected" : connection === "connecting" ? "Connecting…" : "Disconnected";
  return (
    <span className={`badge conn-${connection}`} title={lastContact ? `Last contact ${lastContact.toLocaleTimeString()}` : undefined}>
      ● {label}
    </span>
  );
}

function DisabledNotice({ module }: { module: ModuleInfo | undefined }) {
  return (
    <section className="tile">
      <h1>{module?.name ?? "Module"} is turned off</h1>
      <p className="muted">An admin can turn it back on under Modules. Its data has been kept.</p>
    </section>
  );
}

export function Shell({ user, theme, setTheme }: { user: User; theme: Theme; setTheme: (t: Theme) => void }) {
  const modules = useModules();
  const info = useSystemInfo();
  const { connection } = useRealtime();
  const qc = useQueryClient();
  const location = useLocation();
  const list = modules.data ?? [];
  const nav = navFor(user, list);
  const home = nav[0]?.path ?? "/settings/account";
  useKioskReturn(location.pathname);

  const logout = async () => {
    await post("/api/auth/logout").catch(() => undefined);
    qc.clear();
    qc.invalidateQueries();
  };

  const ccEnabled = list.find((m) => m.id === "control_center")?.enabled;
  if (location.pathname.startsWith("/kiosk") && ccEnabled) return <Kiosk />;

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <small className="muted">LOCAL RV PLATFORM{info.data?.demo_mode ? " · DEMO" : ""}</small>
          <strong>RV Command Center</strong>
        </div>
        <nav>
          {nav.map((n) => (
            <NavLink key={n.id} to={n.path} className={({ isActive }) => (isActive ? "active" : "")}>
              <Icon name={n.icon} /> <span>{n.label}</span>
            </NavLink>
          ))}
        </nav>
        <div className="sidebar-foot">
          <span className="muted small">{user.display_name}</span>
          <button onClick={logout}>Sign out</button>
        </div>
      </aside>
      <div className="content">
        <header className="topbar">
          <strong className="mobile-only">RV Command Center</strong>
          <span className="grow" />
          {info.data?.demo_mode && <span className="badge demo">Demo</span>}
          <ConnectionBadge />
        </header>
        {connection === "offline" && (
          <div className="banner" role="status">
            The RV server is unreachable. You are seeing the last loaded data, and changes cannot be saved until the connection returns.
          </div>
        )}
        <main>
          {modules.isLoading ? (
            <p className="muted">Loading…</p>
          ) : (
            <Routes>
              <Route path="/" element={<Navigate to={home} replace />} />
              {Object.entries(modulePages).flatMap(([id, pages]) => {
                const mod = list.find((m) => m.id === id);
                return pages.map((p) => (
                  <Route key={p.path} path={`${p.path}/*`} element={mod?.enabled ? p.element : <DisabledNotice module={mod} />} />
                ));
              })}
              {atLeast(user.role, "admin") && (
                <>
                  <Route path="/settings/modules" element={<ModulesPage />} />
                  <Route path="/settings/users" element={<UsersPage />} />
                  <Route path="/settings/audit" element={<AuditPage />} />
                </>
              )}
              <Route path="/settings/account" element={<AccountPage theme={theme} setTheme={setTheme} />} />
              <Route path="*" element={<p className="muted">Nothing at {location.pathname}.</p>} />
            </Routes>
          )}
        </main>
      </div>
      <nav className="bottombar">
        {nav.slice(0, 5).map((n) => (
          <NavLink key={n.id} to={n.path} className={({ isActive }) => (isActive ? "active" : "")}>
            <Icon name={n.icon} />
            <span>{n.label}</span>
          </NavLink>
        ))}
      </nav>
    </div>
  );
}
